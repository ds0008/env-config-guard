"""Load a flat environment schema and prepare masked diagnostics."""

import math
import os
import re
from dataclasses import dataclass, field
from typing import Collection, Optional, Union

_MISSING = object()
_SECRET_NAME = re.compile(r"token|secret|password|passwd|api_?key|private_?key", re.I)
_BOOLEANS = {word: True for word in ("1", "true", "yes", "on")}
_BOOLEANS.update(dict.fromkeys(("0", "false", "no", "off"), False))


@dataclass(frozen=True)
class Field:
    """A required field unless explicitly made optional. Defaults use env syntax."""

    type: type = str
    required: bool = True
    default: object = field(default=_MISSING, repr=False)
    secret: bool = False
    min_value: Optional[Union[int, float]] = field(default=None, repr=False)
    max_value: Optional[Union[int, float]] = field(default=None, repr=False)
    choices: Optional[Collection[str]] = field(default=None, repr=False)

    def __post_init__(self):
        if self.type not in (str, int, float, bool, list):
            raise TypeError("unsupported field type")
        if self.default is not _MISSING:
            if self.required:
                raise ValueError("only optional fields can have defaults")
            if not isinstance(self.default, str):
                raise TypeError("defaults must be strings")

        for bound in (self.min_value, self.max_value):
            if bound is None:
                continue
            if self.type not in (int, float) or type(bound) not in (int, float):
                raise TypeError("bounds require numeric fields and numeric limits")
            if isinstance(bound, float) and not math.isfinite(bound):
                raise ValueError("bounds must be finite")
        if (self.min_value is not None and self.max_value is not None
                and self.min_value > self.max_value):
            raise ValueError("min_value exceeds max_value")
        if self.choices is not None:
            if self.type is not str or isinstance(self.choices, str):
                raise TypeError("choices require a string field and a collection of strings")
            choices = tuple(self.choices)
            if not choices:
                raise ValueError("choices cannot be empty")
            if not all(isinstance(item, str) for item in choices):
                raise TypeError("choices must contain only strings")
            object.__setattr__(self, "choices", choices)

    def _constraint_error(self, value):
        if self.choices is not None and value not in self.choices:
            return "not an allowed choice"
        if self.min_value is not None or self.max_value is not None:
            if isinstance(value, float) and not math.isfinite(value):
                return "expected a finite number"
            if self.min_value is not None and value < self.min_value:
                return "below minimum"
            if self.max_value is not None and value > self.max_value:
                return "above maximum"
        return None


def _parse(kind, raw):
    if not isinstance(raw, str):
        raise TypeError
    if kind is bool:
        return _BOOLEANS[raw.strip().lower()]
    if kind is list:
        return [part.strip() for part in raw.split(",") if part.strip()]
    return kind(raw)


def load_config(schema, environ=None):
    """Collect all errors without including input values in diagnostics."""
    source = os.environ if environ is None else environ
    config = {}
    errors = []
    for name, spec in schema.items():
        raw = source.get(name, spec.default)
        if raw is _MISSING:
            if spec.required:
                errors.append(f"{name}: missing required variable")
            continue
        try:
            value = _parse(spec.type, raw)
        except (ValueError, TypeError, KeyError):
            errors.append(f"{name}: expected {spec.type.__name__}")
            continue
        error = spec._constraint_error(value)
        if error:
            errors.append(f"{name}: {error}")
        else:
            config[name] = value
    if errors:
        raise ValueError("; ".join(errors))
    return config


def redact(config, schema):
    """Mask explicit secrets, common credential names and undeclared keys."""
    masked = dict(config)
    for name in masked:
        if name not in schema or schema[name].secret or _SECRET_NAME.search(name):
            masked[name] = "***"
    return masked
