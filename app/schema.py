"""Tiny request validator written in plain Python.

It replaces pydantic so the app needs no compiled (.dll/.pyd) packages, which some locked-down
computers block. Supports the few things the API needs: str / int / float / bool / Optional /
List[...] fields, defaults, and the constraints min_length, max_length, pattern, ge, le, gt, lt.
"""
import math
import re
from typing import Any, List, Optional, Union, get_args, get_origin, get_type_hints

_MISSING = object()


class ValidationError(Exception):
    pass


class _FieldInfo:
    def __init__(self, default=_MISSING, **constraints):
        self.default = default
        self.constraints = constraints


def Field(default=_MISSING, **constraints):
    return _FieldInfo(default, **constraints)


def _check_number(v, c):
    if "ge" in c and not v >= c["ge"]:
        raise ValidationError("too small")
    if "gt" in c and not v > c["gt"]:
        raise ValidationError("too small")
    if "le" in c and not v <= c["le"]:
        raise ValidationError("too large")
    if "lt" in c and not v < c["lt"]:
        raise ValidationError("too large")
    return v


def _coerce(value: Any, tp: Any, c: dict):
    origin = get_origin(tp)
    if origin is Union:
        options = [a for a in get_args(tp) if a is not type(None)]
        if value is None:
            return None
        tp, origin = options[0], get_origin(options[0])
    if value is None:
        raise ValidationError("required")

    if origin in (list, List):
        if not isinstance(value, list):
            raise ValidationError("not a list")
        if "min_length" in c and len(value) < c["min_length"]:
            raise ValidationError("too short")
        if "max_length" in c and len(value) > c["max_length"]:
            raise ValidationError("too long")
        inner = get_args(tp)[0]
        return [_coerce(v, inner, {}) for v in value]

    if isinstance(tp, type) and issubclass(tp, BaseModel):
        if not isinstance(value, dict):
            raise ValidationError("not an object")
        return tp.from_dict(value)

    if tp is str:
        if not isinstance(value, str):
            raise ValidationError("not text")
        if "min_length" in c and len(value) < c["min_length"]:
            raise ValidationError("too short")
        if "max_length" in c and len(value) > c["max_length"]:
            raise ValidationError("too long")
        if "pattern" in c and not re.search(c["pattern"], value):
            raise ValidationError("bad format")
        return value

    if tp is bool:
        if not isinstance(value, bool):
            raise ValidationError("not true/false")
        return value

    if tp is int:
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ValidationError("not a whole number")
        if isinstance(value, float):
            if not math.isfinite(value) or not value.is_integer():
                raise ValidationError("not a whole number")
            value = int(value)
        return _check_number(value, c)

    if tp is float:
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ValidationError("not a number")
        value = float(value)
        if not math.isfinite(value):
            raise ValidationError("not a number")
        return _check_number(value, c)

    raise ValidationError("unsupported type")


class BaseModel:
    @classmethod
    def from_dict(cls, data: dict):
        obj = cls.__new__(cls)
        for name, tp in get_type_hints(cls).items():
            spec = getattr(cls, name, _MISSING)
            if isinstance(spec, _FieldInfo):
                default, constraints = spec.default, spec.constraints
            else:
                default, constraints = spec, {}
            if name in data:
                value = _coerce(data[name], tp, constraints)
            elif default is not _MISSING:
                value = default
            else:
                raise ValidationError(f"{name} is required")
            object.__setattr__(obj, name, value)
        return obj

    def model_dump(self, exclude_none: bool = False) -> dict:
        out = {}
        for name in get_type_hints(type(self)):
            value = getattr(self, name)
            if exclude_none and value is None:
                continue
            out[name] = value
        return out
