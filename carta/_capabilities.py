"""Build the capability manifest: a list of the public methods and properties of carta-python, from their signatures, validators and docstrings.

See :obj:`carta.capabilities`.
"""

from __future__ import annotations

import enum
import importlib
import inspect
import re
from typing import Any

# The modules whose classes scripts use. The helper modules (validation, util, protocol, constants and so on) are left out.
_MODULES = (
    "session",
    "image",
    "generation",
    "view",
    "region",
    "fitting",
    "raster",
    "contours",
    "vector_overlay",
    "wcs_overlay",
    "channel_map",
    "color_blending",
    "catalog",
    "scale_bar",
    "spectral",
    "lines",
    "metadata",
    "profiles",
    "preferences",
    "workspace",
    "jobs",
    "results",
    "export",
    "alerts",
    "units",
    "browser",
    "backend",
    "auth",
    "token",
)


def _is_mixin(name: str) -> bool:
    """Whether a class only adds members to other classes, such as ``HasColor``. Its members are listed with those classes."""
    return name.endswith("Mixin") or re.match(r"Has[A-Z]", name) is not None


def _public_classes():
    """The public classes defined in the modules, in the order of the modules and then by name."""
    for module_name in _MODULES:
        module = importlib.import_module(f"carta.{module_name}")
        classes = [
            cls
            for name, cls in vars(module).items()
            if inspect.isclass(cls)
            and cls.__module__ == module.__name__
            and not name.startswith("_")
            and not _is_mixin(name)
            and not issubclass(cls, (BaseException, enum.Enum))
        ]
        yield from sorted(classes, key=lambda cls: cls.__name__)


def _summary(doc: str | None) -> str | None:
    """The first paragraph of a docstring, on one line."""
    if not doc:
        return None
    paragraph = inspect.cleandoc(doc).split("\n\n", 1)[0]
    return " ".join(paragraph.split())


def _plain(text: str) -> str:
    """A description without the reStructuredText roles, such as ``:obj:`carta.constants.Colormap```."""
    text = re.sub(r":\w+:`~?([^`]+)`", r"\1", text)
    return text.replace("``", "`")


def _json(value: Any) -> Any:
    """A default or a choice as a JSON value."""
    if isinstance(value, enum.Enum):
        return value.value if isinstance(value.value, (str, int, float, bool)) else value.name
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, (tuple, list)):
        return [_json(v) for v in value]
    return repr(value)


def _choices(param) -> list[Any] | None:
    """The permitted values of a validator, if it permits only some values."""
    from .validation import NoneParameter, OneOf, Union

    if isinstance(param, OneOf):
        return [_json(option) for option in param.options]
    if isinstance(param, Union):
        choices = []
        for option in param.options:
            if isinstance(option, NoneParameter):
                choices.append(None)
                continue
            option_choices = _choices(option)
            if option_choices is None:
                return None
            choices.extend(option_choices)
        return choices or None
    return None


def _parameters(func, signature: inspect.Signature) -> list[dict[str, Any]]:
    validators = dict(
        zip([name for name in signature.parameters if name not in ("self", "cls")], getattr(func, "VARGS", ()))
    )
    parameters = []
    for name, parameter in signature.parameters.items():
        if name in ("self", "cls"):
            continue
        entry: dict[str, Any] = {
            "name": name,
            "kind": {
                inspect.Parameter.KEYWORD_ONLY: "keyword",
                inspect.Parameter.VAR_POSITIONAL: "var_positional",
                inspect.Parameter.VAR_KEYWORD: "var_keyword",
                inspect.Parameter.POSITIONAL_ONLY: "positional",
            }.get(parameter.kind, "positional_or_keyword"),
            "type": None if parameter.annotation is inspect.Parameter.empty else str(parameter.annotation),
            "required": parameter.default is inspect.Parameter.empty
            and parameter.kind not in (inspect.Parameter.VAR_POSITIONAL, inspect.Parameter.VAR_KEYWORD),
        }
        if parameter.default is not inspect.Parameter.empty:
            entry["default"] = _json(parameter.default)
        validator = validators.get(name)
        if validator is not None:
            entry["description"] = _plain(validator.description)
            choices = _choices(validator)
            if choices is not None:
                entry["choices"] = choices
        parameters.append(entry)
    return parameters


def _member_entry(member: Any) -> dict[str, Any] | None:
    """The entry of one public member of a class, or ``None`` if it is not a method or a property."""
    if isinstance(member, property):
        getter = member.fget
        returns = inspect.signature(getter).return_annotation if getter is not None else inspect.Signature.empty
        return {
            "kind": "property",
            "summary": _summary(member.__doc__),
            "returns": None if returns is inspect.Signature.empty else str(returns),
        }
    if isinstance(member, (classmethod, staticmethod)):
        kind = "classmethod" if isinstance(member, classmethod) else "staticmethod"
        func = member.__func__
    elif inspect.isfunction(member):
        kind = "method"
        func = member
    else:
        return None
    try:
        signature = inspect.signature(func)
    except (TypeError, ValueError):
        return None
    return {
        "kind": kind,
        "summary": _summary(func.__doc__),
        "parameters": _parameters(func, signature),
        "returns": None if signature.return_annotation is inspect.Signature.empty else str(signature.return_annotation),
    }


def capabilities() -> list[dict[str, Any]]:
    """Return a manifest of what carta-python can do. See :obj:`carta.capabilities`."""
    entries = []
    for cls in _public_classes():
        seen = set()
        # The class first, then its bases, so that an overridden member is described by the class which defines it.
        for owner in cls.__mro__:
            if owner is object:
                continue
            for name, member in vars(owner).items():
                if name.startswith("_") or name in seen:
                    continue
                seen.add(name)
                entry = _member_entry(member)
                if entry is None:
                    continue
                entries.append(
                    {
                        "object": f"{cls.__module__}.{cls.__qualname__}",
                        "name": name,
                        **entry,
                        "defined_in": f"{owner.__module__}.{owner.__qualname__}",
                    }
                )
    return entries
