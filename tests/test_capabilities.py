import inspect
import json
import pathlib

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
