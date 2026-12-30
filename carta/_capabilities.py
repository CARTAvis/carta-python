"""Build the capability manifest: a list of the public classes, functions, methods, properties, attributes and fields of carta-python, from their signatures, validators and docstrings.

See :obj:`carta.capabilities`.
"""

from __future__ import annotations

import ast
import dataclasses
import enum
import importlib
import inspect
import re
import textwrap
from typing import Any, ForwardRef

# The modules whose classes scripts use. The helper modules (validation, util, protocol, constants and so on) are left out.
_MODULES = (
    "session",
    "image",
    "axes",
    "generation",
    "view",
    "region",
    "fitting",
    "raster",
    "contours",
    "vector_overlay",
    "wcs_overlay",
    "animator",
    "changes",
    "channel_map",
    "color_blending",
    "catalog",
    "scale_bar",
    "spectral",
    "lines",
    "local",
    "metadata",
    "profiles",
    "preferences",
    "widgets",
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

# Methods which pass their parameters on to another method which validates them, as "module.Class.method": "module.Class.method". Their parameters without a validator take the description and the choices of the parameter of the same name in the other method.
_FORWARDED: dict[str, str] = {
    "carta.results.SpectralProfile.smooth": "carta.session.Session.smooth_profile",
    "carta.results.SpectralProfile.fit": "carta.session.Session.fit_profile",
    "carta.region.Region.statistics": "carta.image.Image.statistics",
    "carta.region.Region.spectral_profile": "carta.image.Image.spectral_profile",
    "carta.region.Region.spatial_profile": "carta.image.Image.spatial_profile",
    "carta.region.Region.light_curve": "carta.image.Image.light_curve",
    "carta.region.Region.histogram": "carta.image.Image.histogram",
    "carta.region.Region.fit_gaussians": "carta.image.Image.fit_gaussians",
}


def _is_mixin(name: str) -> bool:
    """Whether a class only adds members to other classes, such as ``HasColor``. Its members are listed with those classes."""
    return name.endswith("Mixin") or re.match(r"Has[A-Z]", name) is not None


def _public_classes(module_name: str | None = None):
    """The public classes defined in a module such as ``"carta.image"``, by name, or in all the modules, in the order of the modules. A public class defined in a class, such as ``ImageWCSOverlay.ImageTitle``, follows that class."""
    for short_name in _MODULES if module_name is None else [module_name.removeprefix("carta.")]:
        module = importlib.import_module(f"carta.{short_name}")
        yield from _classes_in(module, module.__name__)


def _classes_in(namespace: Any, module_name: str):
    """The public classes defined in a module or a class, by name, each followed by the public classes defined in it. Validators of parameters are left out."""
    from .validation import Parameter

    classes = [
        cls
        for name, cls in vars(namespace).items()
        if inspect.isclass(cls)
        and cls.__module__ == module_name
        and cls.__qualname__ == (name if inspect.ismodule(namespace) else f"{namespace.__qualname__}.{name}")
        and not name.startswith("_")
        and not _is_mixin(name)
        and not issubclass(cls, (BaseException, enum.Enum, Parameter))
    ]
    for cls in sorted(classes, key=lambda cls: cls.__name__):
        yield cls
        yield from _classes_in(cls, module_name)


def _summary(doc: str | None) -> str | None:
    """The first paragraph of a docstring, on one line."""
    if not doc:
        return None
    paragraph = inspect.cleandoc(doc).split("\n\n", 1)[0]
    return _plain(" ".join(paragraph.split()))


def _doc_section(doc: str | None, title: str) -> dict[str, tuple[str, str]]:
    """The entries of a numpydoc section of a docstring, such as ``"Attributes"``, as ``{name: (type, description)}``."""
    if not doc:
        return {}
    lines = inspect.cleandoc(doc).splitlines()
    for start in range(len(lines) - 1):
        if lines[start].strip() == title and re.fullmatch(r"-{3,}", lines[start + 1].strip()):
            break
    else:
        return {}
    entries: dict[str, tuple[str, str]] = {}
    names: list[str] = []
    for i in range(start + 2, len(lines)):
        line = lines[i]
        if not line.strip():
            continue
        if line[0].isspace():
            for name in names:
                type_, description = entries[name]
                entries[name] = (type_, f"{description} {line.strip()}".strip())
            continue
        if i + 1 < len(lines) and re.fullmatch(r"-{3,}", lines[i + 1].strip()):
            break  # The next section
        name_text, separator, type_ = line.partition(" : ")
        if not separator:
            if not re.fullmatch(r"\*{1,2}\w+", line.strip()):
                raise ValueError(f"The {title} section has a line without a type: {line!r}")
        names = [name.strip().lstrip("*").replace("\\_", "_") for name in name_text.split(",")]
        for name in names:
            entries[name] = (type_.strip(), "")
    return entries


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
    from .validation import Constant, NoneParameter, OneOf, Union

    if isinstance(param, Constant):
        # The options of a Constant are a set, so they are listed in the order of the enum, which does not change between processes.
        return [_json(member) for member in param.clazz if member in param.options]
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


def _literal_choices(annotation: Any) -> list[Any] | None:
    """The values of a ``Literal`` annotation such as ``Literal["light", "dark"] | None``, if the annotation permits only those values."""
    text = _annotation(annotation)
    if text is None:
        return None
    try:
        node = ast.parse(text, mode="eval").body
    except SyntaxError:
        return None
    parts = []
    while isinstance(node, ast.BinOp) and isinstance(node.op, ast.BitOr):
        parts.insert(0, node.right)
        node = node.left
    parts.insert(0, node)
    choices: list[Any] = []
    for part in parts:
        if isinstance(part, ast.Constant) and part.value is None:
            choices.append(None)
        elif isinstance(part, ast.Subscript) and (
            getattr(part.value, "id", None) == "Literal" or getattr(part.value, "attr", None) == "Literal"
        ):
            values = part.slice.elts if isinstance(part.slice, ast.Tuple) else [part.slice]
            try:
                choices.extend(ast.literal_eval(value) for value in values)
            except ValueError:
                return None
        else:
            return None
    return [_json(choice) for choice in choices] if any(choice is not None for choice in choices) else None


def _validators(func) -> dict[str, Any]:
    """The validators of the parameters of a function decorated with :obj:`carta.validation.validate`, by name."""
    try:
        names = [name for name in inspect.signature(func).parameters if name not in ("self", "cls")]
    except (TypeError, ValueError):
        return {}
    return dict(zip(names, getattr(func, "VARGS", ())))


def _resolve(path: str) -> Any:
    """The object with a dotted path such as ``"carta.session.Session.smooth_profile"``."""
    parts = path.split(".")
    for split in range(len(parts) - 1, 0, -1):
        try:
            target = importlib.import_module(".".join(parts[:split]))
        except ImportError:
            continue
        for part in parts[split:]:
            target = getattr(target, part)
        return target
    raise ImportError(path)


def _parameters(
    func, signature: inspect.Signature, documented: dict[str, tuple[str, str]], path: str | None = None
) -> list[dict[str, Any]]:
    """The entries of the parameters of a function.

    A parameter whose name starts with ``_`` is private and is left out. A parameter without a validator takes its description from the type in *documented*, the parameters of the docstring, and its choices from a ``Literal`` annotation. If *path* is in ``_FORWARDED``, it first takes the validator of the parameter of the same name in the other method.
    """
    validators = _validators(func)
    if path in _FORWARDED:
        validators = {**_validators(_resolve(_FORWARDED[path])), **validators}
    parameters = []
    for name, parameter in signature.parameters.items():
        if name in ("self", "cls") or name.startswith("_"):
            continue
        entry: dict[str, Any] = {
            "name": name,
            "kind": {
                inspect.Parameter.KEYWORD_ONLY: "keyword",
                inspect.Parameter.VAR_POSITIONAL: "var_positional",
                inspect.Parameter.VAR_KEYWORD: "var_keyword",
                inspect.Parameter.POSITIONAL_ONLY: "positional",
            }.get(parameter.kind, "positional_or_keyword"),
            "type": _annotation(parameter.annotation),
            "required": parameter.default is inspect.Parameter.empty
            and parameter.kind not in (inspect.Parameter.VAR_POSITIONAL, inspect.Parameter.VAR_KEYWORD),
        }
        if parameter.default is not inspect.Parameter.empty:
            entry["default"] = _json(parameter.default)
        validator = validators.get(name)
        if validator is not None:
            entry["description"] = _plain(validator.description)
            choices = _choices(validator)
        else:
            type_text = documented.get(name, ("", ""))[0]
            # A placeholder such as "{0}" is filled in only by a validator.
            if type_text and not re.fullmatch(r"\{\d*\}", type_text):
                entry["description"] = _plain(type_text)
            choices = _literal_choices(parameter.annotation)
        if choices is not None:
            entry["choices"] = choices
        parameters.append(entry)
    return parameters


def _member_entry(member: Any, path: str) -> dict[str, Any] | None:
    """The entry of one public member of a class, or ``None`` if it is not a method or a property. *path* is the dotted path of the member."""
    if isinstance(member, property):
        getter = member.fget
        returns = inspect.signature(getter).return_annotation if getter is not None else inspect.Signature.empty
        return {
            "kind": "property",
            "summary": _summary(member.__doc__),
            "returns": _annotation(returns),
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
    entry = {
        "kind": kind,
        "summary": _summary(func.__doc__),
        "parameters": _parameters(func, signature, _doc_section(func.__doc__, "Parameters"), path),
        "returns": _annotation(signature.return_annotation),
    }
    if hasattr(func, "__deprecated__"):
        entry["deprecated"] = func.__deprecated__
    return entry


def _annotation(annotation: Any) -> str | None:
    """A type annotation as a string, or ``None`` if there is none. An annotation ``None`` is ``"None"``."""
    if annotation is inspect.Signature.empty:
        return None
    if annotation is None:
        return "None"
    if isinstance(annotation, str):
        return annotation
    if isinstance(annotation, ForwardRef):
        return annotation.__forward_arg__
    if isinstance(annotation, type):
        return annotation.__qualname__
    return str(annotation)


def _function_entry(module_name: str, name: str, func) -> dict[str, Any] | None:
    """The entry of a public function of a module."""
    try:
        signature = inspect.signature(func)
    except (TypeError, ValueError):
        return None
    return {
        "object": module_name,
        "name": name,
        "kind": "function",
        "summary": _summary(func.__doc__),
        "parameters": _parameters(
            func, signature, _doc_section(func.__doc__, "Parameters"), f"{func.__module__}.{func.__qualname__}"
        ),
        "returns": _annotation(signature.return_annotation),
        "defined_in": func.__module__,
    }


def _is_internal(func) -> bool:
    """Whether the docstring of a function says that it should not be used directly, as the internal helpers say."""
    return "should not be used directly" in " ".join((func.__doc__ or "").split())


def _public_functions(module_name: str):
    """The public functions of a module, as ``(name, function)``. For the package ``carta`` these are the functions in its ``__all__``, which can be defined in its modules. Internal helpers are left out."""
    module = importlib.import_module(module_name)
    if module_name == "carta":
        for name in module.__all__:
            if inspect.isfunction(getattr(module, name)):
                yield name, getattr(module, name)
        return
    for name, func in vars(module).items():
        if (
            inspect.isfunction(func)
            and func.__module__ == module_name
            and not name.startswith("_")
            and not _is_internal(func)
        ):
            yield name, func


def _path(cls: type) -> str:
    return f"{cls.__module__}.{cls.__qualname__}"


def _attribute_docstrings(cls: type) -> dict[str, str]:
    """The docstrings which follow the fields or the class attributes in the body of a class, such as ``x_min: float`` followed by ``\"\"\"The left edge.\"\"\"``, by name."""
    try:
        tree = ast.parse(textwrap.dedent(inspect.getsource(cls)))
    except (OSError, TypeError, SyntaxError):
        return {}
    body = tree.body[0].body if tree.body and isinstance(tree.body[0], ast.ClassDef) else []
    docstrings = {}
    for statement, following in zip(body, body[1:]):
        if isinstance(statement, ast.AnnAssign):
            targets = [statement.target]
        elif isinstance(statement, ast.Assign):
            targets = statement.targets
        else:
            continue
        if (
            isinstance(following, ast.Expr)
            and isinstance(following.value, ast.Constant)
            and isinstance(following.value.value, str)
        ):
            for target in targets:
                if isinstance(target, ast.Name):
                    docstrings[target.id] = following.value.value
    return docstrings


def _class_entries(cls: type) -> list[dict[str, Any]]:
    """The entries of a class: the class with the parameters of its constructor, its fields, its documented attributes, and its methods and properties."""
    entries = []
    try:
        signature = inspect.signature(cls)
    except (TypeError, ValueError):
        signature = None
    owners = [owner for owner in cls.__mro__ if owner is not object]
    # The summaries of the fields, in order of preference: the "Attributes" sections, the "Parameters" sections, and the docstrings after the fields.
    field_docs: dict[str, str] = {}
    for owner in reversed(owners):
        field_docs.update({name: _summary(doc) or "" for name, doc in _attribute_docstrings(owner).items()})
    for section in ("Parameters", "Attributes"):
        for owner in reversed(owners):
            field_docs.update(
                {name: entry[1] for name, entry in _doc_section(owner.__doc__, section).items() if entry[1]}
            )

    # The parameters of the constructor are documented by the class which defines it. A dataclass documents them as its attributes, and a NamedTuple can document them with docstrings after its fields.
    constructor_owner = next((owner for owner in cls.__mro__ if "__init__" in vars(owner)), cls)
    constructor_docs = {
        **{name: (summary, "") for name, summary in field_docs.items()},
        **_doc_section(constructor_owner.__doc__, "Attributes"),
        **_doc_section(constructor_owner.__doc__, "Parameters"),
        **_doc_section(cls.__doc__, "Attributes"),
        **_doc_section(cls.__doc__, "Parameters"),
    }
    entries.append(
        {
            "object": _path(cls),
            "name": cls.__qualname__,
            "kind": "class",
            "summary": _summary(cls.__doc__),
            "parameters": [] if signature is None else _parameters(cls.__init__, signature, constructor_docs),
            "defined_in": _path(cls),
        }
    )

    members = {
        name
        for owner in owners
        for name, member in vars(owner).items()
        if isinstance(member, (property, classmethod, staticmethod)) or inspect.isfunction(member)
    }
    documented = {}
    for owner in reversed(owners):
        documented.update({name: (owner, *entry) for name, entry in _doc_section(owner.__doc__, "Attributes").items()})
    seen = set()

    # Fields of a dataclass or a NamedTuple
    if dataclasses.is_dataclass(cls):
        fields = [
            (f.name, f.type, f.default if f.default is not dataclasses.MISSING else inspect.Parameter.empty)
            for f in dataclasses.fields(cls)
        ]
    elif issubclass(cls, tuple) and hasattr(cls, "_fields"):
        fields = [
            (
                name,
                inspect.get_annotations(cls).get(name, inspect.Parameter.empty),
                cls._field_defaults.get(name, inspect.Parameter.empty),
            )
            for name in cls._fields
        ]
    else:
        fields = []
    for name, type_, default in fields:
        if name.startswith("_"):
            continue
        seen.add(name)
        owner = next((o for o in owners if name in inspect.get_annotations(o)), cls)
        entry: dict[str, Any] = {
            "object": _path(cls),
            "name": name,
            "kind": "field",
            "summary": _plain(field_docs[name]) if field_docs.get(name) else None,
            "type": _annotation(type_),
        }
        if default is not inspect.Parameter.empty:
            entry["default"] = _json(default)
        entry["defined_in"] = _path(owner)
        entries.append(entry)

    # Attributes set on the instances, from the "Attributes" sections of the docstrings. A property or a method is listed as such.
    for name, (owner, type_, description) in documented.items():
        if name in seen or name in members or name.startswith("_"):
            continue
        seen.add(name)
        entries.append(
            {
                "object": _path(cls),
                "name": name,
                "kind": "attribute",
                "summary": _plain(description) or None,
                "type": re.sub(r"\s+object$", "", _plain(type_)) or None,
                "defined_in": _path(owner),
            }
        )

    # The class first, then its bases, so that an overridden member is described by the class which defines it.
    for owner in owners:
        for name, member in vars(owner).items():
            if name.startswith("_") or name in seen:
                continue
            seen.add(name)
            entry = _member_entry(member, f"{_path(owner)}.{name}")
            if entry is None:
                continue
            entries.append({"object": _path(cls), "name": name, **entry, "defined_in": _path(owner)})
    return entries


def capabilities(search: str | None = None) -> list[dict[str, Any]]:
    """Return a manifest of what carta-python can do. See :obj:`carta.capabilities`."""
    entries = []
    for module_name in ("carta", *(f"carta.{name}" for name in _MODULES)):
        for name, func in _public_functions(module_name):
            entry = _function_entry(module_name, name, func)
            if entry is not None:
                entries.append(entry)
        if module_name != "carta":
            for cls in _public_classes(module_name):
                entries.extend(_class_entries(cls))
    return entries if search is None else _matching(entries, search)


def _matching(entries: list[dict[str, Any]], search: str) -> list[dict[str, Any]]:
    """The entries which have every word of *search*, those with the most words in their name first, and the deprecated ones last."""
    words = search.lower().replace("_", " ").split()

    def text(*parts):
        return " ".join(str(part) for part in parts if part).lower().replace("_", " ")

    matching = [
        entry
        for entry in entries
        if all(
            word
            in text(
                entry["object"], entry["name"], entry.get("summary"), *(p["name"] for p in entry.get("parameters", ()))
            )
            for word in words
        )
    ]
    return sorted(
        matching, key=lambda entry: ("deprecated" in entry, -sum(word in text(entry["name"]) for word in words))
    )
