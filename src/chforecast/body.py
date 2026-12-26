"""The base of every request body the API reads. Pydantic would take true as the number 1 (a latitude of 1, an
offset of an hour) and false as 0: here a number field needs a number, so a mixed-up field is a plain 422, never a
silent wrong value."""
from __future__ import annotations

import types
import typing

from pydantic import BaseModel, model_validator


def _numeric(ann) -> bool:
    args = typing.get_args(ann) if isinstance(ann, types.UnionType) or typing.get_origin(ann) is typing.Union \
        else (ann,)
    return any(a in (int, float) for a in args) and bool not in args


class Body(BaseModel):
    @model_validator(mode="before")
    @classmethod
    def _no_bool_numbers(cls, data):
        if isinstance(data, dict):
            for name, f in cls.model_fields.items():
                key = f.alias or name
                if isinstance(data.get(key), bool) and _numeric(f.annotation):
                    raise ValueError(f"{key} must be a number, not {str(data[key]).lower()}")
        return data
