"""Typed record adapters for local transactions and distributed batches."""

from contextlib import contextmanager
from tempfile import TemporaryDirectory
from .database import Database
from .schema import Schema
from .query.models import Model


def key(model, pk):
    if not isinstance(model, type) or not issubclass(model, Model):
        raise TypeError("model")
    return "row/" + model.__tablename__ + "/" + str(pk)


def record(model, row):
    values = Schema(model.__columns__).validate(tuple(row))
    return key(model, values[0]), list(values)


def put(tx, model, row):
    tx.put(*record(model, row))


@contextmanager
def snapshot(source, *models):
    """Read own writes locally. Freeze the coordinator while copying remote rows."""
    if hasattr(source, "s"):
        with source.s.cv:
            source.check()
            keys = set(source.s.versions) | set(source.writes)
            data = {k: source.get(k) for k in keys if k.startswith("row/")}
    else:
        with source.lock:
            source.ready()
            data = {
                "row/" + k: v
                for g in range(source.shards)
                for k, v in source.call(source.leader(g), g, "scan", "row/").items()
            }
    with TemporaryDirectory() as d, Database(d) as db:
        for model in models:
            name = model.__tablename__
            table = db.create_table(name, list(model.__columns__))
            table.insert_many(
                v
                for k, v in data.items()
                if v is not None and k.startswith(key(model, ""))
            )
            db.create_index(name, model.__columns__[0][0], "btree")
        yield db
