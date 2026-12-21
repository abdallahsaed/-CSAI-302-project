"""Lightweight Python model mapping for MiniDB tables."""
from ..errors import QueryValidationError


class Model:
    """Base class mapping a Python object to a MiniDB table.

    Subclasses declare:
        __tablename__ = "products"
        __columns__ = [("product_id", "INT"), ("name", "TEXT"), ...]
    """

    __tablename__: str = ""
    __columns__: tuple = ()

    def __init__(self, **kwargs):
        col_names = [name for name, _ in self.__columns__]
        if col_names:
            unknown = set(kwargs) - set(col_names)
            if unknown:
                raise QueryValidationError(
                    f"unknown field(s) {sorted(unknown)} for model {type(self).__name__}"
                )
            for name in col_names:
                setattr(self, name, kwargs.get(name))
        else:
            for key, value in kwargs.items():
                setattr(self, key, value)

    @classmethod
    def column_names(cls) -> tuple:
        return tuple(name for name, _ in cls.__columns__)

    @classmethod
    def from_row(cls, columns, row) -> "Model":
        """Construct a model instance from aligned column names and values."""
        return cls(**dict(zip(columns, row)))

    @classmethod
    def from_dict(cls, data: dict) -> "Model":
        """Construct a model instance from a column->value dict."""
        return cls(**data)

    def to_dict(self) -> dict:
        return {name: getattr(self, name) for name, _ in self.__columns__}

    def to_tuple(self) -> tuple:
        return tuple(getattr(self, name) for name, _ in self.__columns__)

    def __repr__(self) -> str:
        fields = ", ".join(f"{name}={getattr(self, name)!r}" for name, _ in self.__columns__)
        return f"{type(self).__name__}({fields})"

    def __eq__(self, other) -> bool:
        if type(self) is not type(other):
            return False
        return self.to_tuple() == other.to_tuple()


def resolve_target(target):
    """Resolve a table name or Model subclass to (table_name, model_cls | None)."""
    if isinstance(target, str):
        if not target:
            raise QueryValidationError("table name must be a non-empty string")
        return target, None
    if isinstance(target, type) and issubclass(target, Model) and target is not Model:
        if not isinstance(target.__tablename__, str) or not target.__tablename__:
            raise QueryValidationError(
                f"model {target.__name__} must define a non-empty __tablename__"
            )
        return target.__tablename__, target
    raise QueryValidationError(
        f"query target must be a table name string or Model subclass, got {target!r}"
    )


def validate_model_against_schema(model_cls, schema):
    """Verify a Model subclass matches the target table's MiniDB schema."""
    if not model_cls.__columns__:
        return
    expected = [(name, typ.upper()) for name, typ in model_cls.__columns__]
    actual = list(schema.columns)
    if expected != actual:
        raise QueryValidationError(
            f"model {model_cls.__name__} schema {expected} does not match "
            f"table schema {actual}"
        )
