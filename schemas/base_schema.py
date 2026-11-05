from copy import copy
from typing import Self

from pydantic import BaseModel, ConfigDict, create_model
from pydantic.alias_generators import to_camel


class BaseSchema(BaseModel):
    """The API speaks camelCase, and python speaks snake_case, so the alias is where the two meet."""

    model_config = ConfigDict(alias_generator=to_camel, validate_by_name=True, validate_by_alias=True, from_attributes=True, extra="forbid", str_strip_whitespace=True)

    @classmethod
    def as_optional(cls, name: str) -> type[Self]:
        """The edit payload of a resource is its create payload with every field allowed to be left out, keeping the same validation rules."""
        fields = {}

        for field_name, info in cls.model_fields.items():
            clone = copy(info)
            clone.default = None
            clone.default_factory = None

            # The annotation is kept, so what may be left out is every field and what may be written as nothing is only what the column lets be nothing.
            # Widening it to Optional let a null through to a column the table declares a value for, and the database calls that a duplicated record.
            fields[field_name] = (info.annotation, clone)

        return create_model(name, __base__=cls, **fields)
