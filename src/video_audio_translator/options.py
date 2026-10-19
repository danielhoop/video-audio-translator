"""Typed KEY=VALUE options, validated against the selected backend's API."""

import collections.abc
import inspect
import json
import math
import types
import typing
from dataclasses import dataclass
from difflib import get_close_matches


@dataclass(frozen=True)
class BackendOption:
    target: str
    annotation: object
    default: object
    minimum: float | None = None
    maximum: float | None = None


def validate_option_range(name: str, value: object, spec: BackendOption) -> None:
    if spec.minimum is not None and value < spec.minimum:
        raise ValueError(f"Option {name!r} must be at least {spec.minimum:g}.")
    if spec.maximum is not None and value > spec.maximum:
        raise ValueError(f"Option {name!r} must be at most {spec.maximum:g}.")


def matches_type(value: object, annotation: object) -> bool:
    if annotation is typing.Any:
        return True
    if annotation is type(None):
        return value is None
    origin = typing.get_origin(annotation)
    arguments = typing.get_args(annotation)
    if origin in (typing.Union, types.UnionType):
        return any(matches_type(value, item) for item in arguments)
    if origin in (list, tuple, collections.abc.Iterable):
        return isinstance(value, list) and all(
            matches_type(item, arguments[0]) for item in value
        )
    if annotation is float:
        return type(value) in (int, float) and math.isfinite(value)
    if annotation is int:
        return type(value) is int
    if annotation in (str, bool, dict):
        return type(value) is annotation
    return False


def describe_type(annotation: object) -> str:
    return str(annotation).replace("typing.", "").replace("<class '", "").replace("'>", "")


def discover_options(function: object, target: str, excluded: set[str]) -> dict[str, BackendOption]:
    hints = typing.get_type_hints(function)
    options = {}
    for name, parameter in inspect.signature(function).parameters.items():
        if name in excluded or parameter.kind in (
            inspect.Parameter.VAR_KEYWORD, inspect.Parameter.VAR_POSITIONAL
        ):
            continue
        if name in hints:
            options[name] = BackendOption(target, hints[name], parameter.default)
    return options


def parse_options(raw_options: list[str], specs: dict[str, BackendOption]) -> dict[str, object]:
    values = {}
    for raw in raw_options:
        key, separator, text = raw.partition("=")
        key = key.strip()
        if not separator or not key:
            raise ValueError(f"Expected --backend-option KEY=VALUE, got {raw!r}.")
        if key not in specs:
            suggestions = get_close_matches(key, specs, n=1)
            hint = f" Did you mean {suggestions[0]!r}?" if suggestions else ""
            raise ValueError(
                f"Unknown or reserved backend option {key!r}.{hint} "
                "Use --list-backend-options to see supported options."
            )
        if key in values:
            raise ValueError(f"Backend option {key!r} was supplied more than once.")
        try:
            value = json.loads(text)
        except json.JSONDecodeError:
            value = text
        if not matches_type(value, specs[key].annotation):
            raise ValueError(
                f"Option {key!r} requires {describe_type(specs[key].annotation)}, "
                f"got {text!r}. Use JSON syntax for booleans, numbers, lists and objects."
            )
        validate_option_range(key, value, specs[key])
        values[key] = value
    return values
