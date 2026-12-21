"""Managed version tables. Durable logical WAL, no-steal, full-log restart."""

import shutil
import json, os, threading, time, zlib, tempfile
from pathlib import Path
from .database import Database


class Conflict(RuntimeError):
    pass


class Deadlock(Conflict):
    pass


def encode(value):
    return json.dumps(value, allow_nan=False, separators=(",", ":"), sort_keys=True)


class Journal:
    def __init__(self, path):
        self.records = []
        self.file = open(path, "a+b")
        self.file.seek(0)
        while True:
            pos = self.file.tell()
            raw = self.file.readline()
            if not raw:
                break
            if not raw.endswith(b"\n"):
                self.file.truncate(pos)
                break
            checksum, data = raw[:-1].split(b" ", 1)
            if int(checksum) != zlib.crc32(data):
                raise ValueError("WAL checksum mismatch")
            event = json.loads(data)
            if event["lsn"] != len(self.records) + 1:
                raise ValueError("WAL gap")
            self.records.append(event)

    def append(self, tx, kind, **fields):
        event = dict(tx=tx, kind=kind, lsn=len(self.records) + 1, **fields)
        data = encode(event).encode()
        self.file.write(str(zlib.crc32(data)).encode() + b" " + data + b"\n")
        self.file.flush()
        os.fsync(self.file.fileno())
        self.records.append(event)
        return event["lsn"]


class Store:
    """One owner per directory. Concurrent clients share this instance."""

    def __init__(self, path):
        start = time.perf_counter()
        root = Path(path)
        root.mkdir(parents=True, exist_ok=True)
        self.root = root
        self.guard = open(root / "owner.lock", "a+b")
        try:
            if os.name == "nt":
                import msvcrt

                self.guard.seek(0)
                msvcrt.locking(self.guard.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(self.guard, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            self.guard.close()
            raise RuntimeError("Store already open") from exc
        self.running = set()
        self.log = Journal(root / "versions.wal")
        self.cv = threading.Condition()
        self.owners = {}
        self.waits = {}
        self.clock = 0
        self.versions = {}
        # Immutable WAL is authoritative. Never reopen partially written derived pages.
        self.tmp = tempfile.TemporaryDirectory(dir=root)
        self.base = 0
        marker = root / "checkpoint.json"
        if marker.exists():
            self.base = json.loads(marker.read_text())["lsn"]
            if type(self.base) != int or not 0 <= self.base <= len(self.log.records):
                raise ValueError("invalid checkpoint")
            shutil.copytree(
                root / f"base-{self.base}", self.tmp.name, dirs_exist_ok=True
            )
        self.db = Database(self.tmp.name)
        if marker.exists():
            self.table = self.db.table("versions")
            for rid, (k, _, stamp) in self.table.scan():
                self.versions.setdefault(k, []).append((stamp, rid))
                self.clock = max(self.clock, stamp)
        else:
            self.table = self.db.create_table(
                "versions",
                [("key", "TEXT"), ("payload", "TEXT"), ("commit_lsn", "INT")],
            )
            self.db.create_index("versions", "key", "btree")
        self.recover()
        self.recovery_ms = (time.perf_counter() - start) * 1000

    def install(self, writes, lsn):
        for k, v in writes.items():
            rid = self.table.insert((k, encode(v), lsn))
            self.versions.setdefault(k, []).append((lsn, rid))
        self.clock = lsn

    def checkpoint(self):
        """Flush an immutable MiniDB image at a transaction boundary."""
        with self.cv:
            if self.running:
                raise Conflict("checkpoint requires quiescence")
            lsn = len(self.log.records)
            if lsn == self.base:
                return
            self.db.checkpoint()
            target = self.root / f"base-{lsn}"
            if not target.exists():
                with tempfile.TemporaryDirectory(dir=self.root) as staging:
                    copy = Path(staging) / "image"
                    shutil.copytree(self.tmp.name, copy)
                    for file in copy.rglob("*"):
                        if file.is_file():
                            with file.open("rb+") as f:
                                os.fsync(f.fileno())
                    os.replace(copy, target)
            tmp = self.root / "checkpoint.tmp"
            with open(tmp, "w") as f:
                f.write(encode(dict(lsn=lsn)))
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, self.root / "checkpoint.json")
            self.base = lsn

    def recover(self):
        # Analysis identifies incomplete transactions and their last log records.
        active = {}
        for r in self.log.records[self.base :]:
            t = r["tx"]
            if r["kind"] in ("commit", "abort"):
                active.pop(t, None)
            else:
                active[t] = r["lsn"]
        # Redo history in transaction-local workspaces. Publish only at COMMIT.
        pending = {}
        for r in self.log.records[self.base :]:
            t = r["tx"]
            kind = r["kind"]
            if kind == "begin":
                pending[t] = {}
            elif kind in ("write", "clr"):
                pending[t][r["key"]] = r["value"]
            elif kind == "commit":
                self.install(pending.pop(t), r["lsn"])
            elif kind == "abort":
                pending.pop(t)
        # Restartable logical undo. CLRs skip already compensated updates.
        self.losers = len(active)
        for t, last in active.items():
            self.undo(t, last, pending[t])

    def undo(self, t, last, workspace):
        while last:
            r = self.log.records[last - 1]
            if r["kind"] == "write":
                self.log.append(
                    t, "clr", key=r["key"], value=r["before"], undo_next=r["prev"]
                )
                workspace[r["key"]] = r["before"]
            last = r.get("undo_next", r.get("prev", 0))
        self.log.append(t, "abort")

    def begin(self, isolation="snapshot"):
        if isolation not in ("snapshot", "read_committed"):
            raise ValueError(isolation)
        with self.cv:
            tid = len(self.log.records) + 1
            self.log.append(tid, "begin")
            self.running.add(tid)
            return Transaction(self, tid, isolation)

    def visible(self, k, snapshot):
        for stamp, rid in reversed(self.versions.get(k, ())):
            if stamp <= snapshot:
                return json.loads(self.table.get(rid)[1])
        return None

    def read(self, k):
        with self.cv:
            return self.visible(k, self.clock)

    def close(self):
        self.log.file.close()
        self.db.close()
        self.tmp.cleanup()
        self.guard.close()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()


class Transaction:
    def __init__(self, s, tid, level):
        self.s = s
        self.id = self.last = tid
        self.level = level
        self.snapshot = s.clock
        self.writes = {}
        self.reads = {}
        self.active = True

    def check(self):
        if not self.active:
            raise RuntimeError("Transaction finished")

    def get(self, k):
        with self.s.cv:
            self.check()
            if k in self.writes:
                return json.loads(encode(self.writes[k]))
            stamp = self.snapshot if self.level == "snapshot" else self.s.clock
            self.reads[k] = stamp
            return self.s.visible(k, stamp)

    def put(self, k, value, timeout=5):
        if not isinstance(k, str) or not k or len(k.encode()) > 256:
            raise ValueError("key")
        data = encode(value)
        if len(data) > 3000:
            raise ValueError("payload exceeds 3000 bytes")
        value = json.loads(data)
        s = self.s
        with s.cv:
            self.check()
            end = time.monotonic() + timeout
            while k in s.owners and s.owners[k] != self.id:
                s.waits[self.id] = k
                node = s.owners[k]
                while node in s.waits:
                    if node == self.id:
                        self.abort()
                        raise Deadlock("wait cycle")
                    node = s.owners.get(s.waits[node])
                remaining = end - time.monotonic()
                if remaining <= 0:
                    self.abort()
                    raise Conflict("timeout")
                s.cv.wait(remaining)
                self.check()
            s.waits.pop(self.id, None)
            horizon = (
                self.snapshot
                if self.level == "snapshot"
                else self.reads.get(k, s.clock)
            )
            if k in s.versions and s.versions[k][-1][0] > horizon:
                self.abort()
                raise Conflict("stale write")
            before = self.get(k)
            s.owners[k] = self.id
            self.last = s.log.append(
                self.id, "write", prev=self.last, key=k, before=before, value=value
            )
            self.writes[k] = value

    def release(self):
        self.s.running.discard(self.id)
        self.active = False
        self.s.waits.pop(self.id, None)
        for k in self.writes:
            self.s.owners.pop(k, None)
        self.s.cv.notify_all()

    def abort(self):
        with self.s.cv:
            if self.active:
                self.s.undo(self.id, self.last, self.writes)
                self.release()

    def commit(self, after_force=None):
        with self.s.cv:
            self.check()
            lsn = self.s.log.append(self.id, "commit", prev=self.last)
            if after_force:
                after_force()
            self.s.install(self.writes, lsn)
            self.release()

    def __enter__(self):
        return self

    def __exit__(self, typ, *_):
        if self.active:
            self.abort() if typ else self.commit()
