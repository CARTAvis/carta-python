import json
from enum import Enum, IntEnum

import pytest

from carta import constants
from tests.helpers import load_script


extract = load_script("extract_enum")


@pytest.fixture
def enum_registry():
    class TestRegistry(constants._RegisteredEnum):
        ENUMS = {}

    return TestRegistry


def test_python_name_can_match_another_external_name(enum_registry):
    class FirstPythonName(enum_registry, IntEnum, external_name="SharedName"):
        VALUE = 1

    class SharedName(enum_registry, IntEnum, external_name="SecondExternalName"):
        VALUE = 2

    assert enum_registry.ENUMS == {"SharedName": FirstPythonName, "SecondExternalName": SharedName}
    assert SharedName.EXTERNAL_NAME == "SecondExternalName"
    assert SharedName.VALUE.value == 2
    assert "EXTERNAL_NAME" not in SharedName.__members__


def test_duplicate_external_name_preserves_registry(enum_registry):
    class ExistingEnum(enum_registry, IntEnum, external_name="SharedName"):
        VALUE = 1

    with pytest.raises(ValueError, match="Duplicate enum external name 'SharedName' in TestRegistry"):

        class RejectedEnum(enum_registry, IntEnum, external_name="SharedName"):
            VALUE = 2

    assert enum_registry.ENUMS == {"SharedName": ExistingEnum}

    # The rejected external name is not used by the next enum.
    class LaterEnum(enum_registry, IntEnum):
        VALUE = 3

    assert LaterEnum.EXTERNAL_NAME == "LaterEnum"


@pytest.mark.parametrize("external_name", [None, "PythonName"])
def test_python_name_is_used_without_an_external_alias(enum_registry, external_name):
    class PythonName(enum_registry, IntEnum, external_name=external_name):
        VALUE = 1

    assert enum_registry.ENUMS == {"PythonName": PythonName}
    assert PythonName.EXTERNAL_NAME == "PythonName"


def test_registry_mixins_are_not_registered_as_enums(enum_registry):
    class DerivedRegistry(enum_registry):
        pass

    assert enum_registry.ENUMS == {}

    class Example(DerivedRegistry, IntEnum, external_name="ExternalExample"):
        VALUE = 1

    assert enum_registry.ENUMS == {"ExternalExample": Example}


def test_manifest_groups_enum_sources_and_keeps_protobuf_names_unqualified():
    data = extract.manifest()

    assert set(data) == {"enums"}
    assert set(data["enums"]) == {"carta-python", "frontend", "protobuf"}
    assert "FontStyle" in data["enums"]["carta-python"]
    assert "FontStyle" in data["enums"]["frontend"]
    assert "RegionType" in data["enums"]["protobuf"]
    assert "protobuf:RegionType" not in data["enums"]["protobuf"]
    assert {member["name"] for member in data["enums"]["protobuf"]["RegionType"]} == {
        "POINT",
        "LINE",
        "POLYLINE",
        "RECTANGLE",
        "ELLIPSE",
        "ANNULUS",
        "POLYGON",
        "ANNPOINT",
        "ANNLINE",
        "ANNPOLYLINE",
        "ANNRECTANGLE",
        "ANNELLIPSE",
        "ANNPOLYGON",
        "ANNVECTOR",
        "ANNRULER",
        "ANNTEXT",
        "ANNCOMPASS",
        "ANNANNULUS",
    }


def test_protobuf_registry_owns_source_identification():
    assert constants.SmoothingMode.EXTERNAL_NAME == "SmoothingMode"
    assert constants.ProtobufEnum.ENUMS["SmoothingMode"] is constants.SmoothingMode
    assert "protobuf:SmoothingMode" not in constants.ProtobufEnum.ENUMS
    assert "EXTERNAL_NAME" not in constants.SmoothingMode.__members__


def test_manifest_is_canonical():
    data = extract.manifest()
    dumped = extract.dump_manifest(data)

    assert dumped.endswith("\n")
    assert json.loads(dumped) == data


def test_registered_integer_enum_is_json_serializable():
    dumped = json.dumps(constants.VectorOverlaySource.CURRENT)

    assert json.loads(dumped) == constants.VectorOverlaySource.CURRENT.value


def test_enum_members_include_aliases():
    class AliasEnum(IntEnum):
        FIRST = 1
        ALSO_FIRST = 1

    assert extract.enum_members(AliasEnum) == [
        {"name": "ALSO_FIRST", "value": 1},
        {"name": "FIRST", "value": 1},
    ]


def test_enum_registry_rejects_duplicate_external_names():
    with pytest.raises(ValueError, match="Duplicate enum external name"):

        class DuplicateFrontendEnum(constants.FrontendEnum, IntEnum, external_name="ColorMap"):
            VALUE = 0


def test_every_constants_enum_is_registered_once():
    enums = [
        value
        for value in vars(constants).values()
        if isinstance(value, type) and issubclass(value, Enum) and value.__module__ == constants.__name__
    ]
    registries = (constants.FrontendEnum, constants.ProtobufEnum, constants.CartaPythonEnum)

    assert enums
    assert [e.__name__ for e in enums if sum(e in r.ENUMS.values() for r in registries) != 1] == []
