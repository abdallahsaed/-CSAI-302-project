"""Local multi-process MiniDB. Static Raft groups with a synchronous driver."""

import json, math, multiprocessing, threading, uuid, zlib, os
from pathlib import Path
from .transactions import Store, encode


class Unavailable(RuntimeError):
    pass


class Replica:
    def __init__(self, path):
        self.store = Store(path)
        self.file = Path(path) / "raft.json"
        self.state = json.loads(self.file.read_text()) if self.file.exists() else {}

    def save(self):
        tmp = self.file.with_suffix(".tmp")
        with open(tmp, "w") as f:
            f.write(encode(self.state))
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, self.file)

    def apply(self, g, s):
        st = self.store
        prefix = f"{g}:"
        progress = prefix + "applied"
        for i in range(st.read(progress) or 0, s["commit"]):
            term, (kind, tid, body) = s["log"][i]
            pending = prefix + "p:" + tid
            with st.begin() as t:
                if kind == "prepare":
                    t.put(pending, body)
                elif kind == "decision":
                    t.put(prefix + "d:" + tid, body)
                elif kind in ("commit", "abort"):
                    updates = t.get(pending)
                    if kind == "commit":
                        if updates is None:
                            raise RuntimeError("missing prepare")
                        for k, v in updates.items():
                            t.put(prefix + "v:" + k, v)
                    t.put(pending, None)
                elif kind == "write":
                    for k, v in body.items():
                        t.put(prefix + "v:" + k, v)
                t.put(progress, i + 1)

    def rpc(self, g, method, *args):
        s = self.state.setdefault(str(g), dict(term=0, vote=None, log=[], commit=0))
        self.apply(g, s)
        log = s["log"]
        last = (log[-1][0] if log else 0, len(log))
        if method == "status":
            return s
        if method == "get":
            return self.store.read(f"{g}:" + args[0])
        if method == "scan":
            prefix = f"{g}:v:" + args[0]
            return {
                k[len(prefix) :]: self.store.read(k)
                for k in self.store.versions
                if k.startswith(prefix)
            }
        term, candidate, *rest = args
        if term < s["term"]:
            return False
        if term > s["term"]:
            s.update(term=term, vote=None)
            self.save()
        if method == "vote":
            if s["vote"] not in (None, candidate) or rest[0] < last:
                return False
            s["vote"] = candidate
        elif method == "append":
            prev, prevterm, entries, commit = rest
            if prev > len(log) or (prev and log[prev - 1][0] != prevterm):
                return False
            for i, item in enumerate(entries, prev):
                if i < len(log) and log[i] != item:
                    if i < s["commit"]:
                        return False
                    del log[i:]
                if i == len(log):
                    log.append(item)
            s["commit"] = max(s["commit"], min(commit, prev + len(entries)))
        else:
            raise ValueError(method)
        self.save()
        self.apply(g, s)
        return True


def worker(conn, path):
    replica = Replica(path)
    try:
        while True:
            req = conn.recv()
            if req is None:
                break
            try:
                conn.send((True, replica.rpc(*req)))
            except Exception as e:
                conn.send((False, repr(e)))
    except EOFError:
        pass
    finally:
        replica.store.close()
        conn.close()


class Cluster:
    """One coordinator at a time. Fail-stop local nodes and reliable pipes."""

    def __init__(self, path, nodes=3, shards=2, dim=3):
        if min(nodes, shards, dim) < 1:
            raise ValueError("configuration")
        self.root = Path(path)
        self.root.mkdir(exist_ok=True, parents=True)
        config = self.root / "config.json"
        settings = encode([nodes, shards, dim])
        if config.exists() and config.read_text() != settings:
            raise ValueError("configuration changed")
        config.write_text(settings)
        self.n = nodes
        self.shards = shards
        self.dim = dim
        self.majority = nodes // 2 + 1
        self.live = {}
        self.leaders = {}
        self.lock = threading.RLock()
        try:
            for i in range(nodes):
                self.start(i)
            self.recover()
        except Exception:
            self.close()
            raise

    def start(self, i):
        if i in self.live or i not in range(self.n):
            raise ValueError(i)
        ctx = multiprocessing.get_context("spawn")
        parent, child = ctx.Pipe()
        proc = ctx.Process(target=worker, args=(child, self.root / str(i)))
        proc.start()
        child.close()
        self.live[i] = (proc, parent)
        self.leaders.clear()

    def stop(self, i, hard=True):
        proc, c = self.live.pop(i)
        if proc.is_alive():
            if hard:
                proc.terminate()
            else:
                c.send(None)
        proc.join(5)
        if proc.is_alive():
            proc.kill()
            proc.join()
        c.close()
        self.leaders.clear()

    def close(self):
        for i in list(self.live):
            self.stop(i, False)

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    def call(self, i, g, method, *args):
        p, c = self.live[i]
        try:
            c.send((g, method, *args))
            if not c.poll(20):
                raise TimeoutError()
            good, value = c.recv()
        except (OSError, EOFError, TimeoutError):
            self.stop(i)
            raise Unavailable("lost node")
        if not good:
            raise RuntimeError(value)
        return value

    def leader(self, g):
        if len(self.live) < self.majority:
            raise Unavailable("no majority")
        if g in self.leaders:
            return self.leaders[g]
        states = {i: self.call(i, g, "status") for i in self.live}

        def rank(i):
            log = states[i]["log"]
            return (log[-1][0] if log else 0, len(log), -((i - g) % self.n))

        who = max(states, key=rank)
        term = max(s["term"] for s in states.values()) + 1
        votes = sum(self.call(i, g, "vote", term, who, rank(who)[:2]) for i in states)
        if votes < self.majority:
            raise Unavailable("election")
        self.leaders[g] = who
        self.replicate(g, ["noop", "", None])
        return who

    def replicate(self, g, command):
        who = self.leader(g)
        s = self.call(who, g, "status")
        log = s["log"]
        term = s["term"]
        entry = [term, command]
        log.append(entry)
        matched = []
        # Send the missing suffix, backing up over any divergent prefix.
        for i in [who] + [i for i in self.live if i != who]:
            prev = len(log) - 1
            while prev >= 0:
                if self.call(
                    i,
                    g,
                    "append",
                    term,
                    who,
                    prev,
                    log[prev - 1][0] if prev else 0,
                    log[prev:],
                    s["commit"],
                ):
                    matched.append(i)
                    break
                prev -= 1
        if who not in matched or len(matched) < self.majority:
            self.leaders.clear()
            raise Unavailable("replication")
        for i in matched:
            if not self.call(i, g, "append", term, who, len(log), term, [], len(log)):
                raise Unavailable("commit")

    def shard(self, k):
        if not isinstance(k, str) or not k or len(k.encode()) > 190:
            raise ValueError("key")
        return zlib.crc32(k.encode()) % self.shards

    def recover(self):
        with self.lock:
            # A committed prepare with no decision is presumed aborted.
            pending = {}
            for g in range(self.shards):
                for _, (op, t, body) in self.call(self.leader(g), g, "status")["log"]:
                    if op == "prepare":
                        pending[g, t] = True
                    if op in ("commit", "abort"):
                        pending.pop((g, t), None)
            for g, t in pending:
                decision = self.call(self.leader(0), 0, "get", "d:" + t)
                self.replicate(
                    g, ["commit" if decision == "commit" else "abort", t, None]
                )
            self.dirty = False

    def ready(self):
        if self.dirty:
            self.recover()

    def compare_and_write(self, expected, changes):
        """Validate conditional updates under the single coordinator lock."""
        with self.lock:
            if any(self.get(k) != v for k, v in expected.items()):
                return False
            self.atomic(changes)
            return True

    def get(self, k):
        with self.lock:
            self.ready()
            g = self.shard(k)
            return self.call(self.leader(g), g, "get", "v:" + k)

    def atomic(self, values, fail=None):
        with self.lock:
            self.ready()
            parts = {}
            for k, v in values.items():
                parts.setdefault(self.shard(k), {})[k] = v
            if not parts or any(len(encode(v)) > 2900 for v in parts.values()):
                raise ValueError("transaction size")
            parts = json.loads(encode(parts))
            tid = uuid.uuid4().hex
            self.dirty = True
            if len(parts) == 1 and not fail:
                g, body = next(iter(parts.items()))
                self.replicate(int(g), ["write", tid, body])
            else:
                for g, body in parts.items():
                    self.replicate(int(g), ["prepare", tid, body])
                if fail == "prepared":
                    raise Unavailable("interrupted before decision")
                self.replicate(0, ["decision", tid, "commit"])
                if fail == "decided":
                    raise Unavailable("interrupted after decision")
                for g in parts:
                    self.replicate(int(g), ["commit", tid, None])
                    if fail == "partial":
                        raise Unavailable("interrupted between participants")
            self.dirty = False
            return tid

    def vector(self, v):
        if len(v) != self.dim or any(
            type(x) not in (float, int) or not math.isfinite(x) for x in v
        ):
            raise ValueError("vector")
        return list(v)

    def put_vector(self, key, v):
        self.atomic({"vec/" + key: self.vector(v)})

    def nearest(self, v, k):
        self.vector(v)
        if type(k) != int or k < 1:
            raise ValueError("k")
        with self.lock:
            self.ready()
            found = []
            for g in range(self.shards):
                rows = self.call(self.leader(g), g, "scan", "vec/")
                found.extend(
                    sorted(
                        (math.dist(v, self.vector(x)), name) for name, x in rows.items()
                    )[:k]
                )
            return sorted(found)[:k]
