"""Tests of the MCP server, with the MCP client of the SDK and without a CARTA."""

import asyncio
import datetime
import json
import pathlib
import subprocess
import sys
import threading
import time

import pytest

import carta
from carta import _mcp_methods as methods
from carta import _program as program
from carta import local
from carta.changes import AddedObject
from carta.constants import Colormap, JobStatus, PanelMode, Polarization
from carta.export import ExportResult
from carta.image import Image
from carta.jobs import Job
from carta.region import RectangularRegion, Region
from carta.results import SpectralProfile
from carta.session import Session
from carta.token import BackendToken, ControllerToken
from carta.util import (
    CartaActionFailed,
    CartaBadSession,
    CartaBadToken,
    CartaConnectionError,
    CartaRequestFailed,
    CartaStoppedByUser,
    CartaValidationFailed,
    logger,
)

TOKEN = "secret-token-77"


# The list of the methods


def test_every_public_method_is_allowed_or_refused():
    """A new method is refused until it is in one of the lists, so that somebody decides about it."""
    unknown, listed = [], set()
    for entry in carta.capabilities():
        if entry["kind"] not in ("method", "property", "classmethod", "staticmethod") or "deprecated" in entry:
            continue
        path = entry["defined_in"]
        module, _, class_name = path.removeprefix("carta.").partition(".")
        if path in methods.NOT_REACHABLE or module in methods.NOT_REACHABLE_MODULES:
            continue
        key = (class_name, entry["name"])
        listed.add(key)
        if (entry["name"] in methods.ALLOWED.get(class_name, ())) == (key in methods.REFUSED):
            unknown.append(key)
    assert unknown == [], "add these to _ALLOWED_TEXT or _REFUSED_TEXT of carta/_mcp_methods.py, and to only one"
    ours = {(cls, name) for cls, names in methods.ALLOWED.items() for name in names} | set(methods.REFUSED)
    assert ours - listed == set(), "these do not exist any more"
    assert methods.SENDS_ONLINE <= listed


@pytest.mark.parametrize(
    "name",
    [
        "execute_js", "call_action", "get_value", "share_workspace", "set_theme", "close", "attach", "interact",
        "_protocol", "__class__", "__init__", "nothing", "session_id", "rendered_view_data", "load_workspace",
        # deprecated
        "image_list",
    ],
)  # fmt: skip
def test_refused_methods_of_the_session(session, name):
    with pytest.raises(methods.MethodRefused):
        methods.check_method(session, name)


def test_refused_methods_of_other_objects(session, image):
    for target, name in [
        (image, "call_action"),
        (image.raster, "get_value"),
        (session.preferences, "set"),
        (session.wcs.beam, "call_action"),
        (image.contours, "macro"),
    ]:
        with pytest.raises(methods.MethodRefused):
            methods.check_method(target, name)
    assert methods.check_method(image.raster, "set_colormap") == ("Raster", "set_colormap")
    assert methods.check_method(session.wcs.beam, "set_color") == ("Beam", "set_color")


@pytest.mark.parametrize("part", ["session", "_frame", "raster.image", "raster.__class__", "raster..x", "wcs.session"])
def test_parts_which_are_not_listed(image, part):
    with pytest.raises(methods.MethodRefused):
        methods.part_of(image, part)


def test_parts(session, image):
    assert methods.part_of(image, None) is image
    assert methods.part_of(image, "raster") is image.raster
    assert methods.part_of(session, "wcs.colorbar.label") is session.wcs.colorbar.label


def test_every_search_result_can_be_called(session, image):
    targets = {"session": session, "image": image}
    found = [entry for word in ("set", "color", "the") for entry in methods.search(word)]
    assert len(found) > 100
    for entry in found:
        if entry["object"] in targets and entry.get("part") != "scale_bar":
            methods.check_method(methods.part_of(targets[entry["object"]], entry.get("part")), entry["method"])
    json.dumps(found)


def test_search():
    [entry] = [e for e in methods.search("set_colormap") if (e.get("part"), e["method"]) == ("raster", "set_colormap")]
    assert "colormap" in [p["name"] for p in entry["parameters"]]
    assert methods.search("execute_js") == methods.search("share_workspace") == []
    assert all(e["sends_online"] for e in methods.search("search_vizier_tables"))
    assert not any(
        p["name"] in ("wait", "timeout") for e in methods.search("statistics") for p in e.get("parameters", ())
    )


# The conversion of values


@pytest.mark.parametrize("text", ["viridis", "VIRIDIS", "Colormap.VIRIDIS", " Viridis "])
def test_member(text):
    assert methods.member(Colormap, text) is Colormap.VIRIDIS


def test_member_leaves_other_values():
    assert methods.member(Colormap, "nope") == "nope"
    assert methods.member(Polarization, None) is None


def test_arguments(image):
    def objects(image_id=None, region_id=None, catalog_id=None):
        return ("object", image_id, region_id, catalog_id)

    converted = methods.arguments_for(
        Image.save,
        "carta.image.Image.save",
        {"path": "a.fits", "polarizations": ["i", "Q"], "region": {"region_id": 3}},
        objects,
    )
    assert converted["polarizations"] == [Polarization.I, Polarization.Q]
    assert converted["region"] == ("object", None, 3, None)
    assert converted["path"] == "a.fits"


def test_local_paths_must_be_complete():
    with pytest.raises(CartaValidationFailed, match="full path"):
        methods.check_local_path("figure.png")
    assert pathlib.Path(methods.check_local_path("~/a.png")) == pathlib.Path.home() / "a.png"
    with pytest.raises(CartaValidationFailed, match="path as a full path"):
        methods.arguments_for(Session.export_png, "carta.session.Session.export_png", {"path": "a.png"}, None)


def test_plain_values(image):
    plain = methods.Plain(max_numbers=5, max_items=2)
    value = {
        Colormap.VIRIDIS: Colormap.INFERNO,
        "numbers": range(9),
        "texts": ("a", "b", "c"),
        "floats": [0.1 + 0.2, float("nan"), None],
        "image": image,
    }
    assert plain(value) == {
        "VIRIDIS": "INFERNO",
        "numbers": [0, 1, 2, 3, 4],
        "texts": ["a", "b"],
        "floats": [0.3, None, None],
        "image": {"image_id": image.image_id},
    }
    assert plain.cut == [
        "result.numbers has 9 items; only the first 5 are here",
        "result.texts has 3 items; only the first 2 are here",
    ]


# The server

pytest.importorskip("mcp")

from mcp.client import Client  # noqa: E402

from carta import _mcp  # noqa: E402


class FakeJob(Job):
    """A job which runs until it is cancelled or until *steps* requests were made."""

    def __init__(self, steps=None):
        self.requests = 0
        self.was_cancelled = threading.Event()

        def state():
            self.requests += 1
            if self.was_cancelled.is_set():
                return {"status": JobStatus.CANCELLED}
            if steps is not None and self.requests > steps:
                return {"status": JobStatus.DONE, "result": 42}
            return {"status": JobStatus.RUNNING, "progress": min(self.requests / 10, 0.9)}

        super().__init__(1, state, self.was_cancelled.set)


@pytest.fixture
def server(monkeypatch, mocker):
    """A server, whose tools are connected to a session without a CARTA."""
    server = _mcp.create_server()
    tools = server._tool_manager.get_tool("connect").fn.__self__
    protocol = mocker.Mock(backend_token=BackendToken(TOKEN), frontend_url="http://127.0.0.1:3002/")
    tools._session = Session(5, protocol)
    server.tools = tools
    return server


def call(server, name, /, **arguments):
    async def main():
        async with Client(server) as client:
            return await client.call_tool(name, arguments)

    result = asyncio.run(main())
    return result, "".join(content.text for content in result.content if content.type == "text")


def test_the_tools_and_their_hints(server):
    tools = {tool.name: tool for tool in asyncio.run(server.list_tools())}
    assert set(tools) == set(_mcp.TOOLS) and len(tools) == 24
    reads = {name for name, tool in tools.items() if tool.annotations.read_only_hint}
    destructive = {name for name, tool in tools.items() if tool.annotations.destructive_hint}
    assert reads == {
        "get_state", "take_screenshot", "get_changes", "list_files", "get_statistics", "get_spectrum",
        "fit_gaussians", "measure_photometry", "search_capabilities",
    }  # fmt: skip
    asks_first = {"close_carta", "open_workspace", "call_method", "change_preferences"}
    assert destructive == {"export_figure", "save_image", "save_workspace"} | asks_first
    for tool in tools.values():
        assert tool.description and "context" not in tool.input_schema["properties"]
        assert ("overwrite" in tool.input_schema["properties"]) == (tool.name in destructive - asks_first)


def test_the_documentation_lists_every_tool():
    path = pathlib.Path(carta.__file__).parents[1] / "docs" / "source" / "mcp.rst"
    if not path.exists():
        pytest.skip("the documentation is not here")
    text = path.read_text(encoding="utf-8")
    assert [name for name in _mcp.TOOLS if f"``{name}``" not in text] == []


def test_not_connected(server):
    server.tools._session = None
    result, text = call(server, "get_state")
    assert result.is_error and "Call connect first" in text


def test_a_result_has_the_warnings_and_a_note_but_no_token(server, mocker):
    def describe(self):
        logger.warning("CARTA changed something")
        return {"name": f"a file with {TOKEN}"}

    mocker.patch.object(Session, "describe", describe)
    result, text = call(server, "get_state")
    assert not result.is_error
    assert json.loads(text) == {
        "name": "a file with <redacted>",
        "warnings": ["CARTA changed something"],
        "note": _mcp.DATA_NOTE,
    }


@pytest.mark.parametrize(
    "error, expected, stays",
    [
        (CartaValidationFailed(f"wrong {TOKEN}"), "wrong <redacted>", True),
        (CartaStoppedByUser("stopped"), "Do not try again until the user asks", True),
        (CartaRequestFailed("gone", status_code=404, backend_message=""), "Call connect to connect again", False),
        (CartaConnectionError("refused"), "Call connect to connect again", False),
        (CartaRequestFailed("bad", status_code=500, backend_message=""), "bad", True),
    ],
)
def test_errors(server, mocker, error, expected, stays):
    mocker.patch.object(Session, "describe", side_effect=error)
    result, text = call(server, "get_state")
    assert result.is_error and expected in text and TOKEN not in text
    assert (server.tools._session is not None) == stays


def test_an_unexpected_error_does_not_show_its_text(server, mocker, caplog):
    mocker.patch.object(Session, "describe", side_effect=RuntimeError("internal"))
    result, text = call(server, "get_state")
    assert result.is_error and "internal" not in text


@pytest.fixture
def one_image(mocker):
    image = mocker.patch.object(_mcp.CartaTools, "_image").return_value
    image.image_id = 0
    return image


def test_a_job_reports_its_progress(server, one_image):
    one_image.statistics.return_value = FakeJob(steps=4)
    progress = []

    async def report(value, total, message):
        progress.append(value)

    async def main():
        async with Client(server) as client:
            return await client.call_tool("get_statistics", {}, progress_callback=report)

    result = asyncio.run(main())
    assert json.loads(result.content[0].text) == {"result": 42}
    assert progress == sorted(progress) and len(progress) >= 3
    assert one_image.statistics.call_args.kwargs["wait"] is False


def test_a_cancelled_call_cancels_the_job_and_the_next_call_runs(server, one_image, mocker):
    job = one_image.statistics.return_value = FakeJob()
    mocker.patch.object(Session, "describe", return_value={"images": []})

    async def main():
        async with Client(server) as client:
            task = asyncio.create_task(client.call_tool("get_statistics", {}))
            while job.requests < 2:
                await asyncio.sleep(0.01)
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
            return await asyncio.wait_for(client.call_tool("get_state", {}), 10)

    assert not asyncio.run(main()).is_error
    assert job.was_cancelled.is_set()


def test_one_call_runs_at_a_time(server, mocker):
    running, most = 0, 0

    def describe(self):
        nonlocal running, most
        running += 1
        most = max(most, running)
        time.sleep(0.05)
        running -= 1
        return {}

    mocker.patch.object(Session, "describe", describe)

    async def main():
        async with Client(server) as client:
            await asyncio.gather(*(client.call_tool("get_state", {}) for _ in range(4)))

    asyncio.run(main())
    assert most == 1


def test_set_view_says_what_it_has_changed_before_an_error(server, one_image):
    one_image.raster.set_scaling.side_effect = CartaValidationFailed("No such scaling.")
    result, text = call(server, "set_view", channel=3, colormap="inferno", scaling="lin")
    assert result.is_error
    assert "scaling: No such scaling. Already changed before this error: channel, colormap." in text
    one_image.raster.set_colormap.assert_called_once_with(Colormap.INFERNO, False)
    one_image.make_active.assert_not_called()


@pytest.fixture
def preferences(mocker):
    mocker.patch.object(_mcp, "_place_of_channel", return_value={})
    session = mocker.patch.object(_mcp.CartaTools, "session", new_callable=mocker.PropertyMock).return_value
    return session.preferences


@pytest.mark.parametrize("color", ["gray", "#80808080"])
def test_the_color_of_pixels_without_a_value_is_not_stored(server, one_image, preferences, color):
    preferences.get.return_value = "#808080"
    result = json.loads(call(server, "set_view", nan_color=color)[1])
    preferences.set.assert_called_once_with("nanColorHex", color, session_only=True)
    assert (result["changed"], result["nan_color"]) == (["nan_color"], "#808080")


@pytest.mark.parametrize("count, grid", [(1, (1, 1)), (3, (1, 3)), (5, (2, 3))])
def test_the_layout_fits_the_images(server, one_image, preferences, count, grid):
    session = _mcp.CartaTools.session
    session.views.return_value = [one_image] * count
    call(server, "set_view", layout="side by side")
    session.set_viewer_grid.assert_called_once_with(*grid)
    call(server, "set_view", layout="one image")
    session.set_viewer_mode.assert_called_once_with(PanelMode.SINGLE)


def test_methods_which_store_a_preference_are_refused(server):
    result, text = call(server, "call_method", object="session", part="raster", method="show_pixel_grid")
    assert result.is_error and "stored as a preference" in text


def test_the_user_gets_the_color_of_pixels_without_a_value_back(server, one_image, preferences):
    preferences.get.return_value = "#137CBD"
    assert json.loads(call(server, "set_view", nan_color="user")[1])["nan_color"] == "#137CBD"
    preferences.reset.assert_called_once_with(["nanColorHex"], session_only=True)
    preferences.set.assert_not_called()


def test_a_wrong_color_changes_nothing(server, one_image, preferences):
    assert "is not a color" in call(server, "set_view", channel=3, nan_color="greyish")[1]
    one_image.set_channel.assert_not_called()
    preferences.set.assert_not_called()


class FakePreferences:
    """Preferences which behave as in the frontend: a value for this session hides the stored one."""

    SCOPES = {"nanColorHex": "session", "regionLineWidth": "session", "colormap": "session", "theme": "user"}
    DEFAULTS = {"nanColorHex": "blue", "regionLineWidth": 2, "colormap": "inferno", "theme": "auto", "telemetryMode": 1}

    def __init__(self):
        self.stored, self.hiding = {"regionLineWidth": 4}, {}
        self.says_what_is_stored = False

    def raw(self, path, names=None, **kwargs):
        assert path == "scripting.getPreferences"
        for name in names or []:
            if name not in self.DEFAULTS:
                raise CartaValidationFailed(f'CARTA has no preference "{name}" that a script can use')
        return {
            name: {
                "value": self.get(name),
                "isSessionOnly": name in self.hiding,
                "scope": self.SCOPES.get(name, "none"),
            }
            | ({"isStored": name in self.stored} if self.says_what_is_stored else {})
            | ({"label": "Render: NaN color", "accepts": "a color"} if name == "nanColorHex" else {})
            for name in names or self.DEFAULTS
        }

    def get(self, name):
        return {**self.DEFAULTS, **self.stored, **self.hiding}[name]

    def set(self, name, value, *, session_only=False):
        if value == "wrong":
            raise CartaValidationFailed(f"The preference {name} must be a number")
        (self.hiding if session_only else self.stored)[name] = value

    def reset(self, names, *, session_only=False):
        for name in names:
            (self.hiding if session_only else self.stored).pop(name, None)


@pytest.fixture
def fake_preferences(mocker):
    session = mocker.patch.object(_mcp.CartaTools, "session", new_callable=mocker.PropertyMock).return_value
    session.preferences = FakePreferences()
    session.call_action.side_effect = session.preferences.raw
    return session.preferences


def change(server, **arguments):
    result, text = call(server, "change_preferences", **arguments)
    assert not result.is_error, text
    return json.loads(text)


def test_a_preference_is_for_the_session_by_default(server, fake_preferences):
    result = change(server, values={"regionLineWidth": 3, "colormap": "viridis"})
    assert fake_preferences.stored == {"regionLineWidth": 4}
    assert fake_preferences.hiding == {"regionLineWidth": 3, "colormap": "viridis"}
    assert result["changed"][0] == {"name": "regionLineWidth", "old": 4, "new": 3}
    assert result["stored_for_the_user"] is False and "last image is closed" in result["lasts"]
    assert result["to_go_back"] == {"reset": ["regionLineWidth", "colormap"], "permanent": False}
    change(server, **result["to_go_back"])
    assert fake_preferences.hiding == {}

    change(server, values={"regionLineWidth": 3})
    again = change(server, values={"regionLineWidth": 5})
    assert again["to_go_back"] == {"values": {"regionLineWidth": 3}, "permanent": False}


def test_a_stored_preference(server, fake_preferences):
    change(server, values={"regionLineWidth": 3})
    result = change(server, values={"regionLineWidth": 5, "theme": "dark"}, permanent=True)
    # The old value is the stored one, and not the one of this session, which hid it.
    assert result["changed"] == [
        {"name": "regionLineWidth", "old": 4, "new": 5},
        {"name": "theme", "old": "auto", "new": "dark"},
    ]
    assert result["stored_for_the_user"] is True and "later sessions" in result["lasts"]
    assert (fake_preferences.stored, fake_preferences.hiding) == ({"regionLineWidth": 5, "theme": "dark"}, {})
    assert result["to_go_back"] == {"values": {"regionLineWidth": 4, "theme": "auto"}, "permanent": True}
    assert change(server, reset=["regionLineWidth"], permanent=True)["changed"][0]["new"] == 2


def test_the_way_back_to_a_default_does_not_store_it(server, fake_preferences):
    fake_preferences.says_what_is_stored = True
    result = change(server, values={"regionLineWidth": 5, "colormap": "viridis"}, permanent=True)
    assert result["to_go_back"] == {"values": {"regionLineWidth": 4}, "reset": ["colormap"], "permanent": True}
    change(server, **result["to_go_back"])
    assert fake_preferences.stored == {"regionLineWidth": 4}


@pytest.mark.parametrize(
    "arguments, match",
    [
        ({}, "Nothing to change"),
        ({"values": {"colormap": "gray"}, "reset": ["colormap"]}, "not in both"),
        ({"values": {"colormap": "gray", "nosuch": 1}}, "no preference"),
        (
            {"values": {"colormap": "gray", "telemetryMode": 2}, "permanent": True},
            "Only the user can change telemetryMode",
        ),
        ({"values": {"colormap": "gray", "theme": "dark"}}, "theme cannot be changed for this session only"),
        ({"reset": ["theme"]}, "only if the user has asked"),
    ],
)
def test_a_refused_preference_changes_nothing(server, fake_preferences, arguments, match):
    result, text = call(server, "change_preferences", **arguments)
    assert result.is_error and match in text
    assert (fake_preferences.stored, fake_preferences.hiding) == ({"regionLineWidth": 4}, {})


def test_an_error_says_which_preferences_were_changed(server, fake_preferences):
    result, text = call(server, "change_preferences", values={"colormap": "gray", "regionLineWidth": "wrong"})
    assert result.is_error and "Already changed before this error: colormap from 'inferno' to 'gray'." in text


def test_a_failed_store_keeps_the_value_of_the_session(server, fake_preferences):
    change(server, values={"regionLineWidth": 3})
    assert call(server, "change_preferences", values={"regionLineWidth": "wrong"}, permanent=True)[0].is_error
    assert (fake_preferences.stored, fake_preferences.hiding) == ({"regionLineWidth": 4}, {"regionLineWidth": 3})


def test_search_finds_preferences(server, fake_preferences):
    def found(words):
        return json.loads(call(server, "search_capabilities", words=words)[1]).get("preferences", [])

    assert found("region line width") == [{"name": "regionLineWidth", "value": 4}]
    assert found("NaN") == [
        {"name": "nanColorHex", "value": "blue", "label": "Render: NaN color", "accepts": "a color"}
    ]
    assert found("theme")[0]["can_change"] == "only with permanent=true"
    assert found("telemetry")[0]["can_change"] == "only the user"
    assert len(found("preference")) == 5


def test_preferences_are_not_changed_with_call_method(server):
    found = [entry["method"] for entry in methods.search("preferences") if entry.get("part") == "preferences"]
    assert set(found) == {"all", "get"}
    result, text = call(
        server,
        "call_method",
        object="session",
        part="preferences",
        method="set",
        arguments={"name": "theme", "value": "dark"},
    )
    assert result.is_error and "change_preferences" in text


def test_set_view_without_changes(server, one_image):
    assert "Nothing to change" in call(server, "set_view")[1]


@pytest.mark.parametrize(
    "region, match",
    [
        ({"shape": "rectangle", "center": [1, 2]}, "needs size"),
        ({"shape": "point", "center": [1, 2], "size": [3, 4]}, "does not use size"),
        ({"shape": "line", "points": [[1, 2]]}, "2 points"),
        ({"shape": "point", "center": [1, 2], "radius": 3}, "radius"),
        ({"shape": "circle", "center": [1, 2]}, "shape"),
    ],
)
def test_wrong_regions_draw_nothing(server, one_image, region, match):
    good = {"shape": "point", "center": [1, 2]}
    result, text = call(server, "add_regions", regions=[good, region])
    assert result.is_error and match in text
    assert one_image.regions.method_calls == []


@pytest.mark.parametrize("path, match", [("figure.png", "full path"), ("/tmp/figure.jpg", ".png, .pdf or .svg")])
def test_export_figure_paths(server, mocker, path, match):
    export = mocker.patch.object(Session, "export_png")
    if sys.platform == "win32":
        path = path.replace("/tmp", "C:")
    assert match in call(server, "export_figure", path=path)[1]
    export.assert_not_called()


@pytest.mark.parametrize("ending", ["png", "pdf", "svg"])
def test_the_ending_chooses_the_format_of_a_figure(server, mocker, tmp_path, ending):
    exports = {
        name: mocker.patch.object(Session, f"export_{name}", return_value=ExportResult("figure", 8, 6, 1, 2))
        for name in ("png", "pdf", "svg")
    }
    mocker.patch.object(Session, "screenshot", return_value=b"picture")
    path = str(tmp_path / f"figure.{ending.upper()}")
    result, text = call(server, "export_figure", path=path, background="transparent")
    assert [content.type for content in result.content] == ["text", "image"], text
    # A reader of the screenshot must not think that the box at the cursor is in the figure.
    assert json.loads(result.content[0].text)["width"] == 8 and "not the file" in result.content[0].text
    exports.pop(ending).assert_called_once_with(path, scale=2, background=None, overwrite=False)
    assert not any(export.called for export in exports.values())
    if ending != "png":
        assert "Only a PNG" in call(server, "export_figure", path=path, dpi=300)[1]


def test_open_workspace_asks_before_it_closes_images(server, mocker, image):
    load = mocker.patch.object(Session, "load_workspace", return_value={})
    mocker.patch.object(Session, "views", return_value=[image])
    assert "replace_all" in call(server, "open_workspace", name="a")[1]
    load.assert_not_called()
    assert not call(server, "open_workspace", name="a", replace_all=True)[0].is_error
    load.assert_called_once_with("a", wait=False)


def test_call_method(server, mocker):
    set_grid = mocker.patch.object(Session, "call_action")
    result, text = call(
        server,
        "call_method",
        object="session",
        part="channel_map",
        method="set_grid",
        arguments={"columns": 2, "rows": 3},
    )
    assert not result.is_error, text
    assert set_grid.called


@pytest.mark.parametrize(
    "arguments, match",
    [
        ({"method": "execute_js", "arguments": {"code": "1"}}, "execute_js cannot be called here"),
        ({"method": "set", "part": "preferences", "arguments": {}}, "Use the tool change_preferences"),
        ({"method": "describe", "part": "_protocol"}, "no part"),
        ({"method": "ls", "arguments": {"folder": "x"}}, "folder"),
        ({"object": "region", "method": "delete"}, "Give region_id"),
    ],
)
def test_call_method_refuses(server, arguments, match):
    result, text = call(server, "call_method", **{"object": "session", **arguments})
    assert result.is_error and match in text


def test_a_failed_action_is_an_error(server, mocker):
    mocker.patch.object(Session, "ls", side_effect=CartaActionFailed("no such folder"))
    result, text = call(server, "list_files", folder="x")
    assert result.is_error and "no such folder" in text


def test_the_command_without_the_sdk():
    script = "import sys; sys.modules['mcp'] = None; from carta._cli import main; sys.exit(main(['mcp']))"
    result = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True, stdin=subprocess.DEVNULL)
    assert result.returncode == 1
    assert 'pip install "carta-python[mcp]"' in result.stderr


@pytest.mark.parametrize(
    "words, expected",
    [
        ("colorbar label", "session wcs.colorbar.label set_text"),
        ("colour label text", "session wcs.colorbar.label set_text"),
        ("publication style", "session wcs set_publication_style"),
        ("contours hide", "image contours hide"),
        ("beam color", "session wcs.beam set_color"),
    ],
)
def test_search_finds_parts_and_puts_the_best_first(words, expected):
    assert expected in [methods.short_name(entry) for entry in methods.search(words)[:10]]


@pytest.mark.parametrize(
    "words, tool",
    [("maximum", "get_statistics"), ("noise", "get_statistics"), ("peak", "get_spectrum"), ("PDF", "export_figure")],
)
def test_search_names_the_tools_too(server, words, tool):
    server.tools._session = None
    result = json.loads(call(server, "search_capabilities", words=words)[1])
    assert tool in result["tools"]
    assert "call_method" not in result["tools"]


def test_search_without_a_result(server):
    server.tools._session = None
    result = json.loads(call(server, "search_capabilities", words="nosuchword")[1])
    assert result == {"found": 0, "methods": [], "hint": "Try fewer or other words."}


def test_search_gives_names_for_enums_and_lists_a_region_method_once():
    [mode] = [e for e in methods.search("contours set_dash_mode") if e["method"] == "set_dash_mode"]
    assert "DASHED" in mode["parameters"][0]["choices"]
    assert len([e for e in methods.search("region delete") if (e["object"], e["method"]) == ("region", "delete")]) == 1


def test_wrong_arguments_list_the_right_ones(server):
    result, text = call(
        server, "call_method", object="session", part="wcs.colorbar.label", method="set_text", arguments={"text": "x"}
    )
    assert result.is_error
    assert "There is no argument text. label_text is needed. The arguments are: label_text (needed)" in text


def added(kind, id, kept_because=None):
    return AddedObject(kind, id, "name", None, kept_because)


def test_the_work_of_the_user_is_not_removed_without_a_confirmation(server, one_image, mocker):
    mocker.patch.object(_mcp.CartaTools, "_object", lambda self, image_id, region_id: Region(one_image, region_id))
    delete = mocker.patch.object(Region, "delete", autospec=True, return_value=None)
    objects = [added("region", 1), added("region", 2, "the user has moved it"), added("image", 3)]
    mocker.patch.object(Session, "added", return_value=objects)
    options = {"object": "region", "method": "delete"}
    assert not call(server, "call_method", region_id=1, **options)[0].is_error
    delete.assert_called_once()
    for region_id in (2, 3):
        assert "what the user has made" in call(server, "call_method", region_id=region_id, **options)[1]
    delete.assert_called_once()
    call(server, "call_method", region_id=3, remove_work_of_user=True, **options)
    assert delete.call_count == 2


def test_what_replaces_or_clears_the_work_of_the_user_needs_a_confirmation(server, one_image, mocker):
    """Also if an argument of the method, or its default, is what removes something."""
    mocker.patch.object(_mcp.CartaTools, "_object", lambda self, image_id, region_id: region)
    region = RectangularRegion(one_image.regions, 2)
    replaced = mocker.patch.object(RectangularRegion, "as_polygon", autospec=True, return_value=None)
    mocker.patch.object(Session, "added", return_value=[added("region", 1)])
    options = {"object": "region", "region_id": 2, "method": "as_polygon"}
    assert not call(server, "call_method", **options)[0].is_error
    assert "region 2" in call(server, "call_method", **options, arguments={"delete": True})[1]
    assert replaced.call_count == 1
    layout = mocker.patch.object(Session, "apply_layout", autospec=True, return_value=None)
    options = {"object": "session", "method": "apply_layout", "arguments": {"name": "Default"}}
    assert "remove_work_of_user" in call(server, "call_method", **options)[1]
    layout.assert_not_called()
    call(server, "call_method", **options, remove_work_of_user=True)
    layout.assert_called_once()


def test_a_default_which_removes_something_counts(mocker):
    image = Image(mocker.Mock(spec=Session), 0)
    session = mocker.Mock(added=lambda: [])

    def as_polygon(self, delete=True): ...

    mocker.patch.object(RectangularRegion, "as_polygon", as_polygon)
    with pytest.raises(methods.MethodRefused):
        methods.check_removal(session, "as_polygon", RectangularRegion(image.regions, 2), {})


def test_contours_of_the_user_are_not_cleared(server, mocker):
    image = Image(server.tools._session, 0)
    mocker.patch.object(_mcp.CartaTools, "_image", return_value=image)
    applied = mocker.patch.object(type(image.contours), "applied", new_callable=mocker.PropertyMock, return_value=True)
    clear = mocker.patch.object(type(image.contours), "clear")
    objects = mocker.patch.object(Session, "added", return_value=[])
    assert "what the user has made" in call(server, "set_view", contour_levels=[])[1]
    clear.assert_not_called()
    objects.return_value = [added("contours", 0)]
    call(server, "set_view", contour_levels=[])
    clear.assert_called_once()
    objects.return_value, applied.return_value = [], False
    call(server, "set_view", contour_levels=[])
    assert clear.call_count == 2


def test_a_spectrum_has_the_velocities_of_its_own_coordinate():
    """The image can show another unit when the spectrum is ready."""
    raw = {"fileId": 0, "regionId": -1, "statistic": "Mean", "stokes": None, "channels": [0, 1], "x": [9e6, 9.1e6]}
    raw |= {"xUnit": "m/s", "xType": "VOPT", "xSystem": "LSRK", "y": [1, 2], "yUnit": "K", "restFrequencyHz": 2e11}
    profile = SpectralProfile._from_frontend(raw)
    axis = _mcp._axis_of(profile)
    assert [_mcp._velocity(axis, x) for x in profile.x] == [(9000, "optical"), (9100, "optical")]
    assert _mcp._axis_of(SpectralProfile._from_frontend({**raw, "xUnit": "", "xType": "CHANNEL"})) is None


def test_open_image_does_not_close_the_images_of_the_user(server, image, mocker):
    mocker.patch.object(Session, "added", return_value=[])
    mocker.patch.object(Session, "images", return_value=[image])
    open_image = mocker.patch("carta.image.Image.new")
    options = {"object": "session", "method": "open_image", "arguments": {"path": "a.fits", "append": False}}
    assert "remove_work_of_user" in call(server, "call_method", **options)[1]
    open_image.assert_not_called()


# Opening and closing CARTA


OF_USER, OF_TOOLS = (local._Server(f"http://127.0.0.1:{port}/", None, port) for port in (3001, 3002))


@pytest.fixture
def windows(server, mocker):
    """The open windows: a list which a test fills. The window with the ID 5 is the connected one."""
    windows = []
    mocker.patch.object(local, "_windows", lambda folder: (list(windows), []))
    mocker.patch.object(program, "find", return_value="CARTA")

    def attach(session_id, *_, **__):
        session = mocker.MagicMock(session_id=session_id)
        session.__enter__.return_value = session
        session._protocol.backend_token = None
        session.describe.return_value = {}
        session.changes.return_value = mocker.Mock(changes=[], incomplete=False)
        session.added.return_value = []
        session.images.return_value = windows_images.get(session_id, [])
        session.pwd.return_value = "/"
        return session

    windows_images = server.tools.images_of_windows = {}
    mocker.patch.object(Session, "attach", attach)
    mocker.patch.object(local, "_find", lambda id, folder: next(w for w in windows if w.session_id == id))
    return windows


def window(server, session_id):
    return local._Window(server, session_id, datetime.datetime.now(datetime.timezone.utc))


def test_start_carta_opens_no_second_window_by_itself(server, windows, mocker):
    windows.append(window(OF_USER, 5))
    opened = window(OF_TOOLS, 6)
    start = mocker.patch.object(program, "start_window", return_value=(program.Started(False, {OF_TOOLS}), [opened]))
    result, text = call(server, "start_carta")
    assert result.is_error and "open already" in text and not start.called
    result, text = call(server, "start_carta", another=True)
    assert json.loads(text)["session_id"] == 6


def test_start_carta_says_if_the_window_ends_with_the_program(server, windows, mocker):
    opened = [window(OF_TOOLS, 6)]
    started = program.Started(False, {OF_TOOLS}, ends_with_program=True)
    mocker.patch.object(program, "start_window", return_value=(started, opened))
    assert "can close when the AI program ends" in json.loads(call(server, "start_carta")[1])["about_window"]
    started.ends_with_program = False
    assert "about_window" not in json.loads(call(server, "start_carta")[1])


def test_start_carta_takes_the_window_for_the_folder(server, windows, mocker):
    """The app can bring back the windows of the last time, which begin in the same folder."""
    opened = [window(OF_TOOLS, 7), window(OF_USER, 6)]
    mocker.patch.object(program, "start_window", return_value=(program.Started(False, {OF_TOOLS, OF_USER}), opened))
    mocker.patch.object(_mcp, "server_path", return_value="/")
    result, text = call(server, "start_carta", folder=str(pathlib.Path.cwd()))
    assert not result.is_error and json.loads(text)["session_id"] == 7


def test_close_carta_leaves_a_window_of_the_user(server, windows):
    windows.append(window(OF_USER, 5))
    result, text = call(server, "close_carta", remove_work_of_user=True)
    assert result.is_error and "only the user can close it" in text


def test_close_carta_asks_if_the_user_has_worked_in_the_window(server, windows, mocker):
    windows.append(window(OF_TOOLS, 5))
    server.tools.started.append(program.Started(False, {OF_TOOLS}))
    server.tools.images_of_windows[5] = [mocker.Mock(image_id=0)]
    close = mocker.patch.object(type(server.tools), "_close_window")
    result, text = call(server, "close_carta")
    assert result.is_error and "Ask the user first" in text and not close.called
    result, text = call(server, "close_carta", remove_work_of_user=True)
    assert json.loads(text) == {"closed": 5} and close.called
    assert server.tools.started == [] and server.tools._session is None


def test_close_carta_asks_if_the_server_has_another_page(server, windows):
    windows += [window(OF_TOOLS, 5), window(OF_TOOLS, 6)]
    server.tools.started.append(program.Started(False, {OF_TOOLS}))
    result, text = call(server, "close_carta")
    assert result.is_error and "another page" in text


def test_connect_says_how_to_open_carta(server, mocker):
    mocker.patch.object(Session, "list_local_sessions", return_value=[])
    mocker.patch.object(Session, "attach", side_effect=CartaBadSession("No open CARTA window was found."))
    result, text = call(server, "connect")
    assert result.is_error and "call start_carta" in text
    result, text = call(server, "connect", session_id=4)
    assert result.is_error and "start_carta" not in text


def test_a_failed_start_in_the_background_leaves_nothing(server, windows, mocker):
    started = mocker.Mock(in_background=True)
    mocker.patch.object(program, "start_background", return_value=(started, 6))
    mocker.patch.object(Session, "attach", side_effect=CartaBadSession("gone"))
    result, _ = call(server, "start_carta", in_background=True)
    assert result.is_error and started.close_background.called
    assert server.tools.started == []


# A CARTA behind a controller

CONTROLLER = "https://carta.example.org/test"
LOGIN = "cookie-of-the-user"


@pytest.fixture
def controller(server, mocker):
    """The store has a login for one address, and Session.interact gives a session."""
    protocol = mocker.Mock(
        backend_token=None, refresh_token=ControllerToken(LOGIN), _scripting_token=ControllerToken("access-7")
    )
    session = Session(9, protocol)
    mocker.patch.object(Session, "introduce")
    mocker.patch.object(Session, "describe", return_value={"images": []})
    interact = mocker.patch.object(Session, "interact", return_value=session)
    find = mocker.patch.object(
        _mcp.auth, "_find_login", side_effect=lambda url: ControllerToken(LOGIN) if url == CONTROLLER else None
    )
    return mocker.Mock(interact=interact, find=find, session=session)


def test_connect_to_a_controller(server, controller, mocker):
    result, text = call(server, "connect", url="https://CARTA.example.org/test/?x=1#y", session_id=9)
    answer = json.loads(text)
    assert not result.is_error and answer["session_id"] == 9 and answer["carta_runs_on"] == "carta.example.org"
    assert controller.interact.call_args.args == (CONTROLLER, 9)
    mocker.patch.object(Session, "ls", return_value=["a.fits"])
    mocker.patch.object(Session, "pwd", return_value="/data")
    assert json.loads(call(server, "list_files")[1])["carta_runs_on"] == "carta.example.org"
    result, text = call(server, "close_carta")
    assert result.is_error and "only the user can close it" in text


@pytest.mark.parametrize(
    "url",
    [
        "https://carta.example.org.evil.org/test", "http://carta.example.org/test",
        "https://carta.example.org:8443/test", "https://carta.example.org/other",
    ],
)  # fmt: skip
def test_the_login_is_only_for_its_own_address(server, controller, url):
    result, text = call(server, "connect", url=url, session_id=9)
    assert result.is_error and "carta-python auth login http" in text and "Never ask for a password" in text
    assert not controller.interact.called


@pytest.mark.parametrize(
    "url, message",
    [
        ("http://localhost:3002/?token=abc-secret", "has the access token"),
        ("http://localhost:3002/#token=abc-secret", "has the access token"),
        ("https://carta.example.org/a b", "belong into the address"),
        ("https://carta.example.org@evil.org/test", "belong into the address"),
        ("https://carta.example.org/$(id)", "belong into the address"),
        ("file:///etc/passwd", "must be an address"),
        ("carta.example.org", "must be an address"),
    ],
)
def test_addresses_which_are_refused(server, controller, url, message):
    result, text = call(server, "connect", url=url, session_id=9)
    assert result.is_error and message in text and "secret" not in text
    assert not controller.interact.called and not controller.find.called


def test_connect_to_a_controller_needs_the_session_id(server, controller):
    result, text = call(server, "connect", url=CONTROLLER)
    assert result.is_error and "Copy Python connection" in text


def test_an_ended_login(server, controller, mocker):
    controller.interact.side_effect = CartaBadToken("expired, use a BackendToken")
    result, text = call(server, "connect", url=CONTROLLER, session_id=9)
    assert result.is_error and f"carta-python auth login {CONTROLLER}" in text and "BackendToken" not in text
    assert server.tools._session.session_id == 5

    controller.interact.side_effect = None
    call(server, "connect", url=CONTROLLER, session_id=9)
    mocker.patch.object(Session, "describe", side_effect=CartaBadToken("expired"))
    result, text = call(server, "get_state")
    assert result.is_error and f"carta-python auth login {CONTROLLER}" in text
    assert server.tools._session is None and server.tools._controller is None


@pytest.mark.parametrize(
    "error, message",
    [
        (CartaRequestFailed("no session", status_code=404, backend_message=""), "Copy Python connection"),
        (CartaConnectionError("refused"), "cannot be reached"),
        (CartaActionFailed(f"{LOGIN} and access-7"), "<redacted> and <redacted>"),
    ],
)
def test_errors_of_a_controller(server, controller, mocker, error, message):
    call(server, "connect", url=CONTROLLER, session_id=9)
    mocker.patch.object(Session, "describe", side_effect=error)
    result, text = call(server, "get_state")
    assert result.is_error and message in text


def test_a_result_says_on_which_computer_a_file_is(server, controller, mocker, tmp_path):
    path = str(tmp_path / "a.png")
    mocker.patch.object(Session, "export_png", return_value=ExportResult(path, 8, 6, 1, 2))
    mocker.patch.object(Session, "screenshot", return_value=b"picture")
    call(server, "connect", url=CONTROLLER, session_id=9)
    answer = json.loads(call(server, "export_figure", path=path)[1])
    assert answer["file_is_on"].startswith("the computer of the user")


def test_changes_come_in_parts(server, mocker):
    """Nobody may miss the changes which one result has no room for."""
    from carta.changes import Change, SessionChanges

    now = datetime.datetime.now(datetime.timezone.utc)
    every = [Change(i, now, "regionCreated", "user", 0, i, None, {}) for i in range(1, 52)]

    def changes(since=0, **_):
        return SessionChanges(tuple(c for c in every if c.id > since), 60, False)

    mocker.patch.object(Session, "changes", side_effect=changes)
    first = json.loads(call(server, "get_changes", since=0)[1])
    assert (len(first["changes"]), first["latest"], first["has_more"]) == (50, 50, True)
    rest = json.loads(call(server, "get_changes", since=first["latest"])[1])
    assert ([c["id"] for c in rest["changes"]], rest["latest"], rest["has_more"]) == ([51], 60, False)


def test_add_regions_gives_the_id_of_each(server, one_image, mocker):
    mocker.patch.object(_mcp, "_check_region")
    mocker.patch.object(_mcp, "_add_region", side_effect=[mocker.Mock(region_id=i) for i in range(1, 121)])
    regions = [{"shape": "point", "center": [1, 1]}] * 120
    result = json.loads(call(server, "add_regions", regions=regions)[1])
    assert [region["region_id"] for region in result["regions"]] == list(range(1, 121))


def test_a_result_has_a_largest_size():
    plain = methods.Plain()
    assert len(plain("x" * 5_000_000)) == methods.MAX_TEXT
    assert "5000000 characters" in plain.cut[0]
    plain = methods.Plain()
    assert len(json.dumps(plain({str(i): ["y" * 1000] * 50 for i in range(150)}))) < 1.2 * methods.MAX_CHARACTERS
    assert "too long" in plain.cut[-1]
