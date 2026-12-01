import json
import sys
import types

import pytest

from carta.color_blending import Layer
from carta.region import TextAnnotation
from carta.wcs_overlay import ColorbarComponent, Global
from tests.helpers import SCRIPTS, load_script


extract = load_script("extract_api")


def scan_source(source, module="example.py"):
    scanner = extract.Scanner(module, source)
    scanner.visit(extract.ast.parse(source))
    return scanner


def make_site(line=1, method="get", path="items", return_path=""):
    return extract.Site(
        module="example.py",
        line=line,
        clazz="Example",
        method=method,
        wrapper="get_value",
        receiver="self",
        path=path,
        exact=True,
        return_path=return_path,
    )


@pytest.fixture(scope="module")
def package():
    """The call sites of the carta package, and the frontend APIs replayed from them."""
    sites, unresolved = extract.scan()
    return types.SimpleNamespace(sites=sites, unresolved=unresolved, apis=extract.replay(extract.Registry(), sites))


def test_manifest_contains_expected_api_entries(package):
    sites, apis = package.sites, package.apis
    assert package.unresolved == []

    data = extract.manifest(sorted(apis.values(), key=lambda api: (api.kind, api.path)))
    represented_sites = {id(site) for api in apis.values() for site in api.sites}

    assert [site.qualname for site in sites if id(site) not in represented_sites] == []
    assert set(data) == {"apis"}
    assert data["apis"]
    assert [(api["kind"], api["path"]) for api in data["apis"]] == sorted(
        (api["kind"], api["path"]) for api in data["apis"]
    )
    assert all("return_paths" not in api for api in data["apis"])
    assert any(api["path"] == "getImageDataUrl" for api in data["apis"])
    assert next(api for api in data["apis"] if api["path"] == "activeImage")["return_path"] == {
        "type": "type",
        "id": "store.id",
    }
    region_list_apis = [api for api in data["apis"] if api["path"] == "frameMap[*].regionSet.regionList"]
    assert [(api["return_path"], api["wrappers"]) for api in region_list_apis] == [
        ("", ["RegionSet.list"]),
        ("id", ["RegionSet.export_to"]),
    ]
    assert all("MINIMUM_CARTA_VERSION" not in api for api in data["apis"])


def test_scanner_preserves_composite_return_paths():
    source = """\
class Example:
    def get(self):
        self.get_value("items", return_path=["id", "name"])
        self.get_value("active", return_path={"type": "type", "id": "store.id"})
"""
    scanner = scan_source(source)

    assert scanner.unresolved == []
    assert [site.return_path for site in scanner.sites] == [
        ["id", "name"],
        {"type": "type", "id": "store.id"},
    ]


@pytest.mark.parametrize("assignment", ["", 'path = "items"\n'])
def test_scanner_reports_unresolved_module_level_path(assignment):
    source = assignment + "session.get_value(path)\n"
    scanner = scan_source(source)

    line = 2 if assignment else 1
    assert scanner.sites == []
    assert scanner.unresolved == [(f"carta/example.py:{line}", "", "", "session.get_value(path)")]


def test_scanner_handles_module_level_action_arguments():
    source = 'session.call_action("appendFile", directory, file_name)\n'
    scanner = scan_source(source)

    assert scanner.unresolved == []
    assert len(scanner.sites) == 1
    assert scanner.sites[0].path == "appendFile"
    assert scanner.sites[0].receiver == "session"


def test_check_reports_unresolved_sites_when_writing_manifest(monkeypatch, tmp_path, capsys):
    output = tmp_path / "api.json"
    unresolved = [("carta/example.py:4", "Example", "get", "self.get_value(path)")]
    monkeypatch.setattr(extract, "scan", lambda: ([], unresolved))
    monkeypatch.setattr(
        sys, "argv", [str(SCRIPTS / "extract_api.py"), "--check", "--write-manifest", "--output", str(output)]
    )

    assert extract.main() == 1

    captured = capsys.readouterr()
    assert "UNRESOLVED CALL SITES (1)" in captured.err
    assert "carta/example.py:4 Example.get" in captured.err
    assert "self.get_value(path)" in captured.err
    assert json.loads(output.read_text()) == {"apis": []}


def test_legacy_annotation_marks_an_api_as_compatibility_only():
    source = """\
class Example:
    def update(self):
        # carta-api:legacy until=6.1
        self.call_action("oldStore.setFoo")
"""
    scanner = scan_source(source)

    assert scanner.unresolved == []
    assert len(scanner.sites) == 1
    assert scanner.sites[0].legacy is True
    assert scanner.sites[0].legacy_until == "6.1"

    api = extract.Api("action", "oldStore.setFoo")
    api.add(scanner.sites[0])
    entry = extract.manifest([api])["apis"][0]
    assert entry["compatibility"] == "legacy"
    assert entry["until"] == "6.1"


def test_dynamic_annotation_declares_a_wildcard_api():
    source = """\
class Example:
    def get(self, name):
        # carta-api:dynamic path=*
        return self.get_value(name)
"""
    scanner = scan_source(source)

    assert scanner.unresolved == []
    assert len(scanner.sites) == 1
    assert scanner.sites[0].path == "*"
    assert scanner.sites[0].exact is False
    assert scanner.sites[0].dynamic is True


@pytest.mark.parametrize(
    "source",
    [
        # Only one of the candidates is a constant.
        """\
class Example:
    def get(self, flag):
        path = "isValidWcs" if flag else self._compute()
        return self.get_value(path)
""",
        # A loop over a tuple with a computed element.
        """\
class Example:
    def get(self):
        for path in ("isValidWcs", self.name()):
            self.get_value(path)
""",
        # A loop over a computed iterable.
        """\
class Example:
    def get(self):
        for path in self.paths():
            self.get_value(path)
""",
        # A parameter with a default assigned in the body can still be passed by the caller.
        """\
class Example:
    def get(self, path=None):
        if path is None:
            path = "isValidWcs"
        return self.get_value(path)
""",
        # A projection which is not a literal.
        """\
class Example:
    def get(self, field):
        return self.get_value("frameInfo", field)
""",
        # A macro with a computed variable name.
        """\
class Example:
    def get(self, name):
        self.call_action("setFoo", Macro("", name))
""",
        # A macro built with keyword arguments.
        """\
class Example:
    def get(self):
        self.call_action("setFoo", Macro(target="", variable="bar"))
""",
        # A starred argument list which does not start with a constant path.
        """\
class Example:
    def get(self, action):
        args = [action]
        return self.call_action(*args)
""",
        # Keyword arguments unpacked with ** may hide a projection.
        """\
class Example:
    def get(self, options):
        return self.get_value("frameInfo", **options)
""",
        """\
class Example:
    def set(self, options):
        self.call_action("setFoo", **options)
""",
        # A list which contains itself.
        """\
class Example:
    def set(self):
        args = ["setFoo"]
        args = [*args, self.macro("", "bar")]
        self.call_action(*args)
""",
        """\
class Example:
    def set(self, value):
        extra = [value]
        extra = [extra, 1]
        self.call_action("setFoo", extra)
""",
        # A macro on an object which replay cannot find.
        # image is only known to be an Image when it is a parameter which is not reassigned.
        """\
class Example:
    def set(self):
        image = self.session.color_blending()
        self.call_action("setFoo", image._frame)
""",
        """\
class Example:
    def set(self, image):
        image = self.other
        self.call_action("setFoo", image._frame)
""",
        """\
class Example:
    def set(self, other):
        self.call_action("setFoo", other.macro("", "bar"))
""",
        """\
class Example:
    def set(self, other):
        self.call_action("setFoo", other._frame)
""",
    ],
)
def test_scanner_reports_partially_resolved_call_sites(source):
    scanner = scan_source(source)

    assert scanner.sites == []
    assert len(scanner.unresolved) == 1


REFERENCED = "referenced without being called"
NAMED = "wrapper named by a string"


@pytest.mark.parametrize(
    "source,description",
    [
        # An alias called later
        (
            """\
class Example:
    def get(self):
        f = self.get_value
        return f("isVisible")
""",
            REFERENCED,
        ),
        # A partial application
        (
            """\
class Example:
    def set(self):
        return functools.partial(self.call_action, "setFoo")
""",
            REFERENCED,
        ),
        # An alias defined in the class body
        (
            """\
class Example:
    fetch = BasePathMixin.get_value
""",
            REFERENCED,
        ),
        # An alias inside a plumbing method, whose direct calls are exempt
        (
            """\
class BasePathMixin:
    def call_action(self, path):
        send = self.session.call_action
        return send(path)
""",
            REFERENCED,
        ),
        # getattr with a constant name, with or without a default
        (
            """\
class Example:
    def get(self):
        return getattr(self, "get_value")("isVisible")
""",
            NAMED,
        ),
        (
            """\
class Example:
    def get(self):
        return getattr(self, "get_value", None)("isVisible")
""",
            NAMED,
        ),
        # A nested getattr is reported once
        (
            """\
class Example:
    def set(self):
        return getattr(self.session, "call_action")("setFoo")
""",
            NAMED,
        ),
        # A name stored in a variable
        (
            """\
class Example:
    def get(self):
        name = "get_value"
        return getattr(self, name)("isVisible")
""",
            NAMED,
        ),
        # operator helpers
        (
            """\
class Example:
    def get(self):
        return operator.methodcaller("get_value", "isVisible")(self)
""",
            NAMED,
        ),
        (
            """\
class Example:
    def set(self):
        return attrgetter("call_action")(self)("setFoo")
""",
            NAMED,
        ),
        # Annotations do not apply to indirect use
        (
            """\
class Example:
    def get(self):
        f = self.get_value  # carta-api:dynamic
        return f("isVisible")
""",
            REFERENCED,
        ),
    ],
)
def test_scanner_reports_wrappers_used_indirectly(source, description):
    # Scan as util.py so that BasePathMixin.call_action is a plumbing method.
    scanner = scan_source(source, "util.py")

    assert scanner.sites == []
    assert len(scanner.unresolved) == 1
    location, _, _, text = scanner.unresolved[0]
    assert location.startswith("carta/util.py:")
    assert description in text


def test_scanner_accepts_direct_calls_and_other_lookups():
    scanner = scan_source("""\
class Example:
    def get(self):
        self.call_action("setFoo", 1)
        value = self.get_value("isVisible")
        return getattr(self, "width"), value
""")

    assert scanner.unresolved == []
    assert [site.path for site in scanner.sites] == ["setFoo", "isVisible"]


def test_scanner_ignores_assigning_or_deleting_wrapper_attributes():
    scanner = scan_source("""\
class Example:
    def patch(self, recorder):
        self.get_value = recorder
        del self.call_action
""")

    assert scanner.unresolved == []
    assert scanner.sites == []


def test_scanner_exempts_direct_calls_in_plumbing_methods():
    source = """\
class BasePathMixin:
    def call_action(self, path, *args):
        return self.session.call_action(f"{self._base_path}.{path}", *args)
"""
    scanner = scan_source(source, "util.py")

    assert scanner.unresolved == []
    assert scanner.sites == []


def test_scanner_reads_positional_get_value_projection():
    scanner = scan_source("""\
class Example:
    def get(self):
        return self.get_value("frameInfo", "fileInfo")
""")

    assert scanner.unresolved == []
    assert [(site.path, site.return_path, site.args) for site in scanner.sites] == [("frameInfo", "fileInfo", ())]


def test_scanner_resolves_starred_path_with_appended_arguments():
    scanner = scan_source("""\
class Example:
    def get(self, color=None):
        args = ["getImageDataUrl"]
        if color:
            args.append(color)
        return self.call_action(*args)
""")

    assert scanner.unresolved == []
    assert [site.path for site in scanner.sites] == ["getImageDataUrl"]


@pytest.mark.parametrize(
    "source",
    [
        # A macro appended to the list which holds the path.
        """\
class Example:
    def set(self):
        args = ["setFoo"]
        args.append(self.macro("", "bar"))
        self.call_action(*args)
""",
        # A macro in a list unpacked into the arguments.
        """\
class Example:
    def set(self):
        args = [self.macro("", "bar")]
        self.call_action("setFoo", *args)
""",
    ],
)
def test_scanner_records_macros_in_unpacked_arguments(source):
    scanner = scan_source(source)

    assert scanner.unresolved == []
    assert [(site.path, site.args) for site in scanner.sites] == [("setFoo", (("macro", "self", "", "bar"),))]


def test_scanner_records_a_macro_on_an_image_parameter():
    scanner = scan_source("""\
class Example:
    def set(self, image):
        self.call_action("setFoo", image._frame)
""")

    assert scanner.unresolved == []
    assert [site.args for site in scanner.sites] == [(("attr", "image._frame"),)]


@pytest.mark.parametrize(
    "source, match",
    [
        # Image has no _region attribute.
        (
            """\
class Image:
    def set(self):
        self.call_action("setFoo", self._region)
""",
            "Could not resolve macro",
        ),
        # No object of this class is registered.
        (
            """\
class Unregistered:
    def set(self):
        self.session.call_action("setFoo", self._frame)
""",
            "No registered object to resolve macro",
        ),
    ],
)
def test_replay_rejects_a_macro_it_cannot_resolve(source, match):
    scanner = scan_source(source)
    assert scanner.unresolved == []

    with pytest.raises(ValueError, match=match):
        extract.replay(extract.Registry(), scanner.sites)


def test_macro_on_an_image_parameter_is_resolved_on_an_image(package):
    def wrappers(path):
        return {site.qualname for site in package.apis[("reference", path)].sites}

    # ColorBlending.add_layer passes image._frame, which is the frame of the image, not of the color blending.
    assert {"ColorBlending.add_layer", "ColorBlending.set_layer_image"} <= wrappers("frameMap[*]")
    assert wrappers("imageViewConfigStore.colorBlendingImageMap[*]") == {"ColorBlending.close"}


@pytest.mark.parametrize("annotation", ["legacy", "dynamic"])
def test_trailing_annotation_does_not_apply_to_the_next_call(annotation):
    scanner = scan_source(f"""\
class Example:
    def update(self):
        self.call_action("oldStore.setFoo")  # carta-api:{annotation}
        self.call_action("newStore.setBar")
""")

    assert scanner.unresolved == []
    first, second = scanner.sites
    assert (first.legacy or first.dynamic) is True
    assert (second.path, second.legacy, second.dynamic) == ("newStore.setBar", False, False)


def test_manifest_serialisation_is_canonical():
    data = {"apis": [{"kind": "action", "path": "setFoo"}]}
    dumped = extract.dump_manifest(data)

    assert dumped.endswith("\n")
    assert json.loads(dumped) == data


@pytest.mark.parametrize("projection", ["id", ["id", "name"], {"region_id": "id"}])
def test_manifest_preserves_multiple_return_paths_for_one_api(projection):
    sites = [
        make_site(),
        make_site(line=2, method="get_ids", return_path=projection),
    ]
    api = extract.Api("parameter", "items")
    for site in sites:
        api.add(site)

    entries = extract.manifest([api])["apis"]

    assert [(entry["return_path"], entry["wrappers"]) for entry in entries] == [
        ("", ["Example.get"]),
        (projection, ["Example.get_ids"]),
    ]
    assert all("return_paths" not in entry for entry in entries)


def test_manifest_keeps_single_return_path_compatible():
    site = make_site(method="get_ids", return_path="id")
    api = extract.Api("parameter", "items", return_path="id")
    api.add(site)
    # Repeated use of the same projection must retain the single-field format.
    api.add(site)

    entries = extract.manifest([api])["apis"]

    assert len(entries) == 1
    assert entries[0]["return_path"] == "id"


def test_manifest_projection_serialisation_is_independent_of_scan_order():
    projection_orders = [
        ["", "id", ["id", "name"], {"name": "name", "region_id": "id"}],
        [{"region_id": "id", "name": "name"}, ["id", "name"], "id", ""],
    ]
    manifests = []
    for projections in projection_orders:
        api = extract.Api("parameter", "items", return_path=projections[0])
        for line, projection in enumerate(projections, start=1):
            api.add(make_site(line=line, return_path=projection))
        manifests.append(extract.dump_manifest(extract.manifest([api])))

    assert manifests[0] == manifests[1]
    assert [entry["return_path"] for entry in json.loads(manifests[0])["apis"]] == [
        "",
        "id",
        ["id", "name"],
        {"name": "name", "region_id": "id"},
    ]


def test_registry_contains_expected_python_wrapper_types():
    registry = extract.Registry()

    assert registry.by_class["Session"]
    assert registry.by_class["Image"]
    assert registry.by_class[Layer.__name__]


def test_every_call_site_has_a_registered_receiver(package):
    registry = extract.Registry()

    missing = [site.qualname for site in package.sites if not registry.instances(site)]

    assert missing == []


def test_registry_rejects_call_site_without_a_receiver():
    site = make_site(path="value")

    with pytest.raises(ValueError, match="No registered Example receiver"):
        extract.Registry().instances(site)


def test_frontend_runtime_types_are_declared_on_wrapper_classes():
    assert TextAnnotation.FRONTEND_RUNTIME_TYPE == "TextAnnotationStore"
    assert Global.FRONTEND_RUNTIME_TYPE == "OverlayGlobalSettings"
    assert ColorbarComponent.FRONTEND_RUNTIME_TYPE == "OverlayColorbarSettings"

    assert extract.frontend_runtime_types(
        "frameMap[*].regionSet.regionMap[*].setText", object.__new__(TextAnnotation)
    ) == ["TextAnnotationStore"]
    assert extract.frontend_runtime_types("overlaySettings.global.setColor", object.__new__(Global)) == [
        "OverlayGlobalSettings"
    ]
