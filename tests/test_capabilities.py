import ast
import dataclasses
import inspect
import json
import pathlib
import textwrap

import pytest

import carta
from carta import _capabilities
from carta.constants import Colormap


@pytest.fixture(scope="module")
def entries():
    return carta.capabilities()


@pytest.fixture(scope="module")
def by_name(entries):
    return {(entry["object"], entry["name"]): entry for entry in entries}


def test_entries_are_json_and_unique(entries, by_name):
    assert json.loads(json.dumps(entries)) == entries
    assert len(by_name) == len(entries)


def test_every_kind_is_listed(entries):
    assert {entry["kind"] for entry in entries} == {
        "class",
        "function",
        "method",
        "classmethod",
        "staticmethod",
        "property",
        "attribute",
        "field",
    }


def test_every_public_class_has_an_entry(by_name):
    for cls in _capabilities._public_classes():
        entry = by_name[(f"{cls.__module__}.{cls.__qualname__}", cls.__qualname__)]
        assert entry["kind"] == "class"
        assert "returns" not in entry


def test_every_public_function_has_an_entry(by_name):
    for module_name in ("carta", *(f"carta.{name}" for name in _capabilities._MODULES)):
        for name, _ in _capabilities._public_functions(module_name):
            assert by_name[(module_name, name)]["kind"] == "function"
    assert by_name[("carta", "set_strict_units")]["defined_in"] == "carta.units"
    assert by_name[("carta.auth", "login")]["parameters"][0]["name"] == "url"
    assert ("carta", "capabilities") in by_name


def test_every_field_has_an_entry(by_name):
    for cls in _capabilities._public_classes():
        if dataclasses.is_dataclass(cls):
            names = [f.name for f in dataclasses.fields(cls)]
        elif issubclass(cls, tuple) and hasattr(cls, "_fields"):
            names = list(cls._fields)
        else:
            continue
        for name in names:
            if name.startswith("_"):
                continue
            assert by_name[(f"{cls.__module__}.{cls.__qualname__}", name)]["kind"] == "field", (cls, name)


def _assigned_attributes(cls):
    """The public attributes which the methods of a class set on ``self``."""
    names = set()
    for member in vars(cls).values():
        try:
            source = inspect.getsource(member) if inspect.isfunction(member) else None
        except OSError:  # A generated function, such as the __init__ of a dataclass
            source = None
        if source is None:
            continue
        for node in ast.walk(ast.parse(textwrap.dedent(source))):
            targets = (
                node.targets
                if isinstance(node, ast.Assign)
                else [node.target]
                if isinstance(node, ast.AnnAssign)
                else []
            )
            for target in targets:
                if (
                    isinstance(target, ast.Attribute)
                    and isinstance(target.value, ast.Name)
                    and target.value.id == "self"
                    and not target.attr.startswith("_")
                ):
                    names.add(target.attr)
    return names


def test_every_attribute_which_is_set_has_an_entry(by_name):
    # An attribute which a method sets on the object must be documented in the "Attributes" section of the class, which is where the manifest finds it.
    for cls in _capabilities._public_classes():
        for owner in cls.__mro__:
            if owner is object or not owner.__module__.startswith("carta."):
                continue
            for name in _assigned_attributes(owner):
                assert (f"{cls.__module__}.{cls.__qualname__}", name) in by_name, (cls, name)


def test_every_documented_attribute_exists(entries):
    for entry in entries:
        if entry["kind"] != "attribute":
            continue
        cls = _capabilities._resolve(entry["object"])
        assert any(
            entry["name"] in _assigned_attributes(owner) or entry["name"] in vars(owner)
            for owner in cls.__mro__
            if owner is not object
        ), entry


def test_attribute_entry(by_name):
    entry = by_name[("carta.image.Image", "raster")]
    assert entry["kind"] == "attribute"
    assert entry["type"] == "carta.raster.Raster"
    assert entry["summary"]
    assert by_name[("carta.session.Session", "channel_map")]["type"] == "carta.channel_map.ChannelMap"
    assert by_name[("carta.wcs_overlay.SessionWCSOverlay", "global_")]["type"] == "carta.wcs_overlay.Global"
    # An attribute which is documented by a base class is listed with the subclass too.
    assert by_name[("carta.region.RectangularRegion", "region_id")]["defined_in"] == "carta.region.Region"
    # A property which is also documented as an attribute is listed as a property.
    assert by_name[("carta.session.Session", "carta_version")]["kind"] == "property"


def test_field_entry(by_name):
    entry = by_name[("carta.export.ExportResult", "dpi")]
    assert entry["kind"] == "field"
    assert entry["type"] == "float | None"
    assert entry["default"] is None
    assert entry["summary"]
    assert by_name[("carta.image.RestoringBeam", "major")]["type"] == "float"


def test_class_entry(by_name):
    entry = by_name[("carta.browser.Chrome", "Chrome")]
    color_scheme = [p for p in entry["parameters"] if p["name"] == "color_scheme"][0]
    assert color_scheme["choices"] == ["light", "dark", None]
    entry = by_name[("carta.export.ExportResult", "ExportResult")]
    assert [p["name"] for p in entry["parameters"]][:2] == ["path", "width"]
    # A dataclass documents the parameters of its constructor as its attributes.
    assert entry["parameters"][0]["description"] == "string"


def test_summaries_are_plain_text(entries):
    for entry in entries:
        assert ":obj:" not in (entry["summary"] or "") and "``" not in (entry["summary"] or ""), entry


def test_parameter_without_validator_uses_the_docstring_and_literal(by_name):
    path = by_name[("carta.token.ControllerToken", "save")]["parameters"][0]
    assert path["description"]
    corner = [p for p in by_name[("carta.image.Image", "add_scale_bar")]["parameters"] if p["name"] == "corner"][0]
    assert corner["choices"] == ["bottom-left", "bottom-right", "top-left", "top-right"]


@pytest.mark.parametrize(
    "annotation,expected",
    [
        ("Literal['a', 'b']", ["a", "b"]),
        ("Literal['a'] | None", ["a", None]),
        ("typing.Literal[1, 2]", [1, 2]),
        ("str | None", None),
        ("int", None),
        (None, None),
    ],
)
def test_literal_choices(annotation, expected):
    assert _capabilities._literal_choices(annotation) == expected


def test_forwarded_parameters(monkeypatch):
    # A method which passes its parameters on takes the validators of the parameters of the same name.
    monkeypatch.setitem(_capabilities._FORWARDED, "tests.forwarding", "carta.raster.Raster.set_colormap")

    def forwarding(colormap, other):
        pass

    colormap, other = _capabilities._parameters(forwarding, inspect.signature(forwarding), {}, "tests.forwarding")
    assert set(colormap["choices"]) == {c.value for c in Colormap}
    assert "description" not in other


def test_doc_section():
    doc = """Summary.

    Parameters
    ----------
    a, b : string
        The first
        and second.
    c\\_ : {0}
        Third.

    Returns
    -------
    int
        A number.
    """
    assert _capabilities._doc_section(doc, "Parameters") == {
        "a": ("string", "The first and second."),
        "b": ("string", "The first and second."),
        "c_": ("{0}", "Third."),
    }
    assert _capabilities._doc_section(doc, "Attributes") == {}


def test_every_public_method_and_property_has_an_entry(by_name):
    for cls in _capabilities._public_classes():
        for name in dir(cls):
            if name.startswith("_"):
                continue
            member = inspect.getattr_static(cls, name)
            if isinstance(member, (property, classmethod, staticmethod)) or inspect.isfunction(member):
                assert (f"{cls.__module__}.{cls.__qualname__}", name) in by_name, (cls, name)


def test_main_classes_are_listed(entries):
    objects = {entry["object"] for entry in entries}
    assert {"carta.session.Session", "carta.image.Image", "carta.region.RegionSet", "carta.raster.Raster"} <= objects
    # Mixins are listed only through the classes which use them, and exceptions and enums are not listed.
    assert not any(".Has" in name or name.endswith("Mixin") for name in objects)
    assert not any(name.startswith(("carta.util.", "carta.constants.", "carta.validation.")) for name in objects)


def test_method_entry(by_name):
    entry = by_name[("carta.raster.Raster", "set_colormap")]
    assert entry["kind"] == "method"
    assert entry["summary"]
    colormap = entry["parameters"][0]
    assert colormap["name"] == "colormap" and colormap["required"] is True
    assert colormap["type"] == "Colormap"
    assert set(colormap["choices"]) == {c.value for c in Colormap}
    assert ":obj:" not in colormap["description"]
    assert all("default" in p for p in entry["parameters"] if not p["required"])


def test_optional_parameter_with_choices_includes_none(by_name):
    entry = by_name[("carta.image.Image", "set_channel")]
    channel = entry["parameters"][0]
    assert channel["default"] is None and channel["required"] is False
    keyword = [p for p in entry["parameters"] if p["name"] == "velocity"][0]
    assert keyword["kind"] == "keyword"


def test_property_entry(by_name):
    entry = by_name[("carta.image.Image", "width")]
    assert entry["kind"] == "property"
    assert entry["returns"] == "int"
    assert "parameters" not in entry


def test_inherited_member_names_its_base(by_name):
    entry = by_name[("carta.region.RectangularRegion", "set_center")]
    assert entry["object"] == "carta.region.RectangularRegion"
    assert entry["defined_in"].startswith("carta.region.")


def test_classmethod_entry(by_name):
    assert by_name[("carta.session.Session", "interact")]["kind"] == "classmethod"


@pytest.mark.parametrize(
    "text,expected",
    [(":obj:`carta.constants.Colormap`", "carta.constants.Colormap"), ("``None``", "`None`"), (":obj:`~a.b`", "a.b")],
)
def test_plain_descriptions(text, expected):
    assert _capabilities._plain(text) == expected


# The modules which define no classes that scripts use: helpers, enums and internals.
NOT_LISTED = {
    "__init__",
    "__main__",
    "_capabilities",
    "_cli",
    "_launch",
    "_typing",
    "compatibility",
    "constants",
    "error_messages",
    "protocol",
    "util",
    "validation",
    "version",
}


def test_every_module_is_listed_or_left_out_on_purpose():
    modules = {path.stem for path in pathlib.Path(carta.__file__).parent.glob("*.py")}
    assert modules - NOT_LISTED == set(_capabilities._MODULES)
