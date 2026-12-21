"""B+ tree and LSM secondary indexes used by MiniDB milestone 2."""
from bisect import bisect_left, bisect_right
from collections import defaultdict


_BTREE_SERIAL_FORMAT = "btree-flat-v2"


class BPlusTree:
    """B+ tree with duplicate keys, linked leaves, range scans and deletion.

    Deletion rebuilds the compact tree from its remaining leaf entries. This
    guarantees correct occupancy and separator keys, while keeping this
    educational implementation small and deterministic.

    Serialization uses a versioned flat node table with integer node IDs
    (`btree-flat-v2`) constructed and restored iteratively so that large
    linked-leaf trees never hit Python's recursion limit during pickling.
    Legacy nested-dict snapshots remain readable for backward compatibility.
    """
    def __init__(self, order=32):
        if order < 4:
            raise ValueError("B+ tree order must be >= 4")
        self.order = order
        self.root = {"leaf": True, "keys": [], "values": [], "children": [], "next": None}

    def __getstate__(self):
        """Serialize iteratively as a flat list of node records with integer IDs."""
        node_ids = {}
        ordered_nodes = []
        stack = [self.root]
        while stack:
            node = stack.pop()
            key = id(node)
            if key in node_ids:
                continue
            node_ids[key] = len(ordered_nodes)
            ordered_nodes.append(node)
            if node["leaf"]:
                nxt = node["next"]
                if nxt is not None and id(nxt) not in node_ids:
                    stack.append(nxt)
            else:
                for child in reversed(node["children"]):
                    if id(child) not in node_ids:
                        stack.append(child)

        records = []
        for node_id, node in enumerate(ordered_nodes):
            if node["leaf"]:
                nxt = node["next"]
                records.append({
                    "id": node_id,
                    "leaf": True,
                    "keys": list(node["keys"]),
                    "values": [list(rids) for rids in node["values"]],
                    "children": [],
                    "next": node_ids[id(nxt)] if nxt is not None else None,
                })
            else:
                records.append({
                    "id": node_id,
                    "leaf": False,
                    "keys": list(node["keys"]),
                    "values": [],
                    "children": [node_ids[id(child)] for child in node["children"]],
                    "next": None,
                })

        return {
            "format": _BTREE_SERIAL_FORMAT,
            "order": self.order,
            "root_id": node_ids[id(self.root)],
            "nodes": records,
        }

    def __setstate__(self, state):
        """Restore iteratively from `btree-flat-v2` or a legacy nested-dict snapshot."""
        if not isinstance(state, dict):
            raise ValueError("invalid B+ tree serialized state: expected dict")

        fmt = state.get("format")
        if fmt == _BTREE_SERIAL_FORMAT:
            order = state.get("order")
            root_id = state.get("root_id")
            raw_nodes = state.get("nodes")
            if type(order) is not int or order < 4:
                raise ValueError(f"invalid B+ tree order: {order!r}")
            if type(root_id) is not int:
                raise ValueError(f"invalid B+ tree root_id: {root_id!r}")
            if not isinstance(raw_nodes, list) or not raw_nodes:
                raise ValueError("invalid B+ tree nodes table: expected non-empty list")

            nodes = {}
            required_keys = {"id", "leaf", "keys", "values", "children", "next"}
            for rec in raw_nodes:
                if not isinstance(rec, dict) or not required_keys.issubset(rec):
                    raise ValueError("invalid B+ tree node record")
                nid = rec["id"]
                if type(nid) is not int or nid in nodes:
                    raise ValueError(f"invalid or duplicate B+ tree node id: {nid!r}")
                is_leaf = rec["leaf"]
                if type(is_leaf) is not bool:
                    raise ValueError(f"invalid leaf flag for node {nid}: {is_leaf!r}")
                keys = rec["keys"]
                values = rec["values"]
                children = rec["children"]
                if not (isinstance(keys, list) and isinstance(values, list) and isinstance(children, list)):
                    raise ValueError(f"invalid lists in B+ tree node {nid}")
                if is_leaf:
                    if len(keys) != len(values):
                        raise ValueError(f"leaf node {nid} keys/values length mismatch")
                    if children:
                        raise ValueError(f"leaf node {nid} must not have children")
                    nodes[nid] = {
                        "leaf": True,
                        "keys": list(keys),
                        "values": [list(rids) for rids in values],
                        "children": [],
                        "next": None,
                    }
                else:
                    if len(children) != len(keys) + 1:
                        raise ValueError(
                            f"internal node {nid} expected {len(keys) + 1} children, got {len(children)}"
                        )
                    if rec["next"] is not None:
                        raise ValueError(f"internal node {nid} must not have a next link")
                    nodes[nid] = {
                        "leaf": False,
                        "keys": list(keys),
                        "values": [],
                        "children": [],
                        "next": None,
                    }

            if root_id not in nodes:
                raise ValueError(f"root_id {root_id!r} not found in B+ tree nodes table")

            # Second pass: resolve child and leaf-next integer references.
            for rec in raw_nodes:
                nid = rec["id"]
                node = nodes[nid]
                if node["leaf"]:
                    nxt_id = rec["next"]
                    if nxt_id is not None:
                        if type(nxt_id) is not int or nxt_id not in nodes:
                            raise ValueError(f"leaf node {nid} references invalid next id {nxt_id!r}")
                        nxt_node = nodes[nxt_id]
                        if not nxt_node["leaf"]:
                            raise ValueError(f"leaf node {nid} next id {nxt_id!r} is not a leaf")
                        node["next"] = nxt_node
                else:
                    resolved = []
                    for cid in rec["children"]:
                        if type(cid) is not int or cid not in nodes:
                            raise ValueError(f"internal node {nid} references invalid child id {cid!r}")
                        resolved.append(nodes[cid])
                    node["children"] = resolved

            root = nodes[root_id]
            self._validate_structure(order, root, expected_node_count=len(nodes))
            self.order = order
            self.root = root
            return

        # Backward compatibility with legacy nested-dict snapshots (no "format" field).
        if fmt is None and "order" in state and "root" in state:
            order = state["order"]
            root = state["root"]
            if type(order) is not int or order < 4:
                raise ValueError(f"invalid legacy B+ tree order: {order!r}")
            self._validate_structure(order, root, expected_node_count=None)
            self.order = order
            self.root = root
            return

        raise ValueError(f"unsupported B+ tree serialization format: {fmt!r}")

    @staticmethod
    def _validate_structure(order, root, expected_node_count=None):
        """Iteratively validate tree acyclicity, leaf depth, ordering, and leaf chain."""
        if not isinstance(root, dict):
            raise ValueError("invalid B+ tree root node")
        required = {"leaf", "keys", "values", "children", "next"}
        visited = set()
        leaf_ids = set()
        expected_chain = []
        leaf_depth = None
        stack = [(root, 0)]

        while stack:
            node, depth = stack.pop()
            if not isinstance(node, dict) or not required.issubset(node):
                raise ValueError("invalid B+ tree node structure")
            obj_id = id(node)
            if obj_id in visited:
                raise ValueError("cycle or shared node detected in B+ tree hierarchy")
            visited.add(obj_id)

            keys = node["keys"]
            if not isinstance(keys, list):
                raise ValueError("invalid keys list in B+ tree node")
            for i in range(1, len(keys)):
                if not (keys[i - 1] < keys[i]):
                    raise ValueError("B+ tree node keys are not strictly sorted")

            if node["leaf"]:
                if not isinstance(node["values"], list) or len(node["values"]) != len(keys):
                    raise ValueError("invalid leaf values in B+ tree")
                if node["children"]:
                    raise ValueError("leaf node must not contain children")
                if leaf_depth is None:
                    leaf_depth = depth
                elif depth != leaf_depth:
                    raise ValueError("inconsistent leaf depths in B+ tree")
                leaf_ids.add(obj_id)
                expected_chain.append(node)
            else:
                children = node["children"]
                if not isinstance(children, list) or len(children) != len(keys) + 1:
                    raise ValueError("internal node children count does not match keys")
                if node["next"] is not None:
                    raise ValueError("internal node must not have a next link")
                # Push reversed so leftmost leaf is popped first.
                for child in reversed(children):
                    stack.append((child, depth + 1))

        if expected_node_count is not None and len(visited) != expected_node_count:
            raise ValueError("B+ tree snapshot contains unreachable or orphan nodes")

        # Validate the linked leaf chain iteratively for cycles and leaf order.
        seen_chain = set()
        curr = expected_chain[0] if expected_chain else None
        chain_nodes = []
        prev_max_key = None
        while curr is not None:
            cid = id(curr)
            if cid in seen_chain:
                raise ValueError("cycle detected in B+ tree leaf next chain")
            if cid not in leaf_ids:
                raise ValueError("leaf next chain points outside tree leaves")
            seen_chain.add(cid)
            chain_nodes.append(curr)
            if curr["keys"]:
                if prev_max_key is not None and not (prev_max_key < curr["keys"][0]):
                    raise ValueError("B+ tree leaf chain keys are out of order")
                prev_max_key = curr["keys"][-1]
            curr = curr["next"]

        if len(seen_chain) != len(leaf_ids):
            raise ValueError("B+ tree leaf next chain is broken or missing leaves")
        for actual, expected in zip(chain_nodes, expected_chain):
            if actual is not expected:
                raise ValueError("B+ tree leaf next order does not match tree leaf order")

    def insert(self, key, rid):
        split = self._insert(self.root, key, rid)
        if split:
            sep, right = split
            self.root = {"leaf": False, "keys": [sep], "children": [self.root, right], "values": [], "next": None}

    def _insert(self, node, key, rid):
        if node["leaf"]:
            i = bisect_left(node["keys"], key)
            if i < len(node["keys"]) and node["keys"][i] == key:
                if rid not in node["values"][i]:
                    node["values"][i].append(rid)
                return None
            node["keys"].insert(i, key); node["values"].insert(i, [rid])
            if len(node["keys"]) <= self.order: return None
            mid = len(node["keys"]) // 2
            right = {"leaf": True, "keys": node["keys"][mid:], "values": node["values"][mid:], "children": [], "next": node["next"]}
            node["keys"], node["values"] = node["keys"][:mid], node["values"][:mid]
            node["next"] = right
            return right["keys"][0], right
        i = bisect_right(node["keys"], key)
        split = self._insert(node["children"][i], key, rid)
        if split:
            sep, right = split; node["keys"].insert(i, sep); node["children"].insert(i + 1, right)
        if len(node["keys"]) <= self.order: return None
        mid = len(node["keys"]) // 2; sep = node["keys"][mid]
        right = {"leaf": False, "keys": node["keys"][mid + 1:], "children": node["children"][mid + 1:], "values": [], "next": None}
        node["keys"], node["children"] = node["keys"][:mid], node["children"][:mid + 1]
        return sep, right

    def search(self, key):
        leaf = self._find_leaf(key); i = bisect_left(leaf["keys"], key)
        return list(leaf["values"][i]) if i < len(leaf["keys"]) and leaf["keys"][i] == key else []

    def delete(self, key, rid):
        """Remove exactly one (key, RID) entry; return whether it existed."""
        entries = self.range_search()
        if not any(k == key and r == rid for k, r in entries): return False
        self.root = {"leaf": True, "keys": [], "values": [], "children": [], "next": None}
        for k, r in entries:
            if k != key or r != rid: self.insert(k, r)
        return True

    def range_search(self, low=None, high=None, include_low=True, include_high=True):
        leaf = self._leftmost() if low is None else self._find_leaf(low); out = []
        while leaf is not None:
            for key, rids in zip(leaf["keys"], leaf["values"]):
                if low is not None and (key < low or (key == low and not include_low)): continue
                if high is not None and (key > high or (key == high and not include_high)): return out
                out.extend((key, rid) for rid in rids)
            leaf = leaf["next"]
        return out

    def _find_leaf(self, key):
        node = self.root
        while not node["leaf"]: node = node["children"][bisect_right(node["keys"], key)]
        return node

    def _leftmost(self):
        node = self.root
        while not node["leaf"]: node = node["children"][0]
        return node


class LSMTree:
    """LSM index with memtable, immutable sorted runs, tombstones and compaction."""
    def __init__(self, flush_threshold=128):
        if flush_threshold < 1: raise ValueError("flush_threshold must be >= 1")
        self.flush_threshold = flush_threshold; self.memtable = defaultdict(list); self.runs = []; self._pending = 0

    def insert(self, key, rid):
        self.memtable[key].append(("put", rid)); self._pending += 1; self._maybe_flush()

    def delete(self, key, rid):
        self.memtable[key].append(("del", rid)); self._pending += 1; self._maybe_flush()

    def _maybe_flush(self):
        if self._pending >= self.flush_threshold: self.flush()

    def flush(self):
        if not self.memtable: return
        latest = {}
        for key, ops in self.memtable.items():
            for op, rid in ops: latest[(key, rid)] = op
        run = [(key, op, rid) for (key, rid), op in latest.items()]
        run.sort(key=lambda x: (x[0], repr(x[2]))); self.runs.insert(0, run)
        self.memtable = defaultdict(list); self._pending = 0

    def search(self, key):
        latest = {}
        for op, rid in reversed(self.memtable.get(key, [])): latest.setdefault(rid, op)
        for run in self.runs:
            for k, op, rid in run:
                if k == key: latest.setdefault(rid, op)
        return [rid for rid, op in latest.items() if op == "put"]

    def range_search(self, low=None, high=None):
        keys = set(self.memtable)
        for run in self.runs: keys.update(k for k, _, _ in run)
        out = []
        for key in sorted(keys):
            if low is not None and key < low: continue
            if high is not None and key > high: break
            out.extend((key, rid) for rid in self.search(key))
        return out

    def compact(self):
        """Merge all levels into one sorted run, discarding obsolete ops."""
        self.flush(); runs_before = len(self.runs); latest = {}
        # Older runs first; newer runs overwrite older operations.
        for run in reversed(self.runs):
            for key, op, rid in run: latest[(key, rid)] = op
        compacted = [(key, "put", rid) for (key, rid), op in latest.items() if op == "put"]
        compacted.sort(key=lambda x: (x[0], repr(x[2])))
        self.runs = [compacted] if compacted else []
        return {"runs_before": runs_before, "runs_after": len(self.runs), "entries_after": len(compacted)}

class IndexManager:
    """Owns per-column indexes and filters stale record identifiers."""
    def __init__(self, table):
        self.table = table; self.indexes = {}; self.definitions = {}; self.reads = 0; self.writes = 0

    def create(self, column, kind="auto", workload=None):
        self.table.schema.col_index(column)
        if kind not in ("auto", "btree", "lsm"): raise ValueError("kind must be auto, btree, or lsm")
        selected = ("lsm" if workload == "write" else "btree") if kind == "auto" else kind
        idx = BPlusTree() if selected == "btree" else LSMTree()
        self.indexes[column] = idx
        self.definitions[column] = {"kind": selected, "requested": kind, "workload": workload or "read"}
        ci = self.table.schema.col_index(column)
        for rid, row in self.table.scan(): idx.insert(row[ci], rid)
        return selected

    def rebuild(self, definitions):
        for col, definition in definitions.items():
            self.create(col, definition.get("requested", definition.get("kind", "auto")), definition.get("workload"))

    def on_insert(self, rid, row):
        for col, idx in self.indexes.items(): idx.insert(row[self.table.schema.col_index(col)], rid)
        self.writes += 1

    def on_delete(self, rid, old_row):
        for col, idx in self.indexes.items():
            key = old_row[self.table.schema.col_index(col)]
            if isinstance(idx, LSMTree): idx.delete(key, rid)
            else: idx.delete(key, rid)
        self.writes += 1

    def on_update(self, old_rid, new_rid, old_row, new_row):
        for col, idx in self.indexes.items():
            ci = self.table.schema.col_index(col); old_key, new_key = old_row[ci], new_row[ci]
            if old_key == new_key and old_rid == new_rid: continue
            if isinstance(idx, LSMTree): idx.delete(old_key, old_rid)
            else: idx.delete(old_key, old_rid)
            idx.insert(new_key, new_rid)
        self.writes += 1

    def _visible(self, column, key, rids):
        ci = self.table.schema.col_index(column); out = []; seen = set()
        for rid in rids:
            if rid in seen: continue
            seen.add(rid); row = self.table.get(rid)
            if row is not None and row[ci] == key: out.append((rid, row))
        return out

    def lookup(self, column, key):
        if column not in self.indexes: raise KeyError(f"no index on {column!r}")
        self.reads += 1
        return self._visible(column, key, self.indexes[column].search(key))

    def range_lookup(self, column, low=None, high=None):
        if column not in self.indexes: raise KeyError(f"no index on {column!r}")
        self.reads += 1; pairs = self.indexes[column].range_search(low, high); out = []; seen = set(); ci = self.table.schema.col_index(column)
        for key, rid in pairs:
            if rid in seen: continue
            seen.add(rid); row = self.table.get(rid)
            if row is not None and row[ci] == key: out.append((rid, row))
        return out

    def stats(self):
        return {"indexed_columns": len(self.indexes), "reads": self.reads, "writes": self.writes,
                "indexes": {c: d["kind"] for c, d in self.definitions.items()}}
