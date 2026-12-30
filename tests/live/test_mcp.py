"""Live tests of the MCP server, through a real MCP client which starts ``carta-python mcp``."""

import asyncio
import base64
import contextlib
import json
import re
import struct
import sys

import pytest

pytest.importorskip("mcp")

from mcp import StdioServerParameters  # noqa: E402
from mcp.client import Client  # noqa: E402
from mcp.client.stdio import stdio_client  # noqa: E402

from tests.live import data  # noqa: E402
from tests.live.test_local import open_window, server  # noqa: E402, F401
from tests.live.test_old_reports import read_png  # noqa: E402

pytestmark = pytest.mark.live


class Tools:
    """A connection of an AI program to the MCP server."""

    def __init__(self, client):
        self.client = client

    async def raw(self, tool, /, **arguments):
        return await self.client.call_tool(tool, arguments)

    async def __call__(self, tool, /, **arguments):
        result = await self.raw(tool, **arguments)
        [content] = result.content
        assert not result.is_error, content.text
        return json.loads(content.text)

    async def error(self, tool, /, **arguments):
        result = await self.raw(tool, **arguments)
        assert result.is_error, result.content
        return result.content[0].text


@pytest.fixture
def run(server):  # noqa: F811
    """A function which runs a test with the tools."""
    backend, settings = server

    def run(test):
        @contextlib.asynccontextmanager
        async def tools():
            parameters = StdioServerParameters(
                command=sys.executable, args=["-m", "carta", "mcp", "--settings-folder", str(settings)]
            )
            async with Client(stdio_client(parameters)) as client:
                yield Tools(client)

        async def main():
            async with tools() as connected:
                await asyncio.wait_for(test(connected), 90)

        asyncio.run(main())

    return run


def test_connect_look_and_images(run, open_window):  # noqa: F811
    window = open_window()

    async def test(tools):
        assert "Call connect first" in await tools.error("get_state")
        assert (await tools("connect"))["session_id"] == window.session_id
        assert "cube.fits" in (await tools("list_files"))["files"]
        opened = await tools("open_images", paths=["cube.fits", "matching-cube.fits"], match="sky and channels")
        first, second = [image["image_id"] for image in opened["images"]]
        changed = await tools(
            "set_view",
            image_id=first,
            channel=5,
            colormap="inferno",
            scaling="sqrt",
            clip=99.5,
            contour_levels=[0.5, 1],
        )
        assert changed["channel"] == 5 and set(changed["vertices_of_each_contour_level"]) == {"0.5", "1"}
        assert changed["velocity_kms"] == pytest.approx(data.velocity(5))
        state = await tools("get_state", image_id=second)
        assert state["velocity_kms"] == pytest.approx(data.velocity(5))
        stored = "return Object.keys(await app.apiService.getPreferences()).filter(name => name.startsWith('image'))"
        await tools("set_view", layout="side by side")
        assert (await tools("get_state"))["viewer_grid"][:2] == [1, 2]
        await tools("set_view", layout="one image")
        assert window.run("return app.preferenceStore.isImageMultiPanelEnabled") is False
        assert window.run(stored) == []
        assert (await tools("get_state"))["viewer_mode"] == "SINGLE"
        assert state["channel"] == 8
        picture = await tools.raw("take_screenshot", max_width=400)
        assert picture.content[0].mime_type == "image/png"
        start = (await tools("get_changes"))["latest"]
        window.run("app.activeFrame.setChannel(2)")
        changes = await tools("get_changes", since=start, wait_seconds=10)
        assert ("channelChanged", {"channel": 2}) in [(c["event"], c["details"]) for c in changes["changes"]]
        found = (await tools("search_capabilities", words="beam color"))["methods"]
        assert ("wcs.beam", "set_color") in [(entry["part"], entry["method"]) for entry in found]
        await tools("call_method", object="image", part="wcs.beam", method="set_color", arguments={"color": "red"})
        assert "cannot be called" in await tools.error(
            "call_method", object="session", method="execute_js", arguments={"code": "1"}
        )
        assert "INFERNO" in await tools.error("set_view", colormap="infermo")

    run(test)


def test_regions_analysis_and_files(run, server, open_window, live_data, tmp_path):  # noqa: F811
    from astropy.io import fits

    window = open_window()

    async def test(tools):
        await tools("connect")
        [cube] = (await tools("open_images", paths=["cube.fits"]))["images"]
        added = await tools(
            "add_regions",
            regions=[
                {"shape": "ellipse", "center": [32, 24], "semi_axes": [12, 12], "name": "source", "color": "red"},
                {"shape": "line", "points": [[10, 24], [54, 24]]},
                {"shape": "text", "center": [10, 40], "text": "S1"},
                {"shape": "rectangle", "center": ["270.0deg", "-22.0deg"], "size": ["1arcsec", "1arcsec"]},
            ],
        )
        source, line, *_ = [region["region_id"] for region in added["regions"]]

        # The region which the user selects
        start = (await tools("get_changes"))["latest"]
        window.run(f"const r = app.activeFrame.regionSet; r.selectRegionFromList(r.regionMap.get({source}), r.regions)")
        changes = await tools("get_changes", since=start, wait_seconds=10)
        [change] = changes["changes"]
        assert change["event"] == "regionSelected" and change["details"]["region_ids"] == [source], change
        assert (await tools("get_state"))["images"][0]["selected_regions"] == [source]

        statistics = await tools("get_statistics", region_id=source, channel=8, quantiles=True)
        assert statistics["region_id"] == source and statistics["values"]["Max"] > 1, statistics
        spectrum = await tools("get_spectrum", region_id=source, statistic="flux_density", channels=[2, 9])
        assert spectrum["channels"] == list(range(2, 10)) and len(spectrum["y"]) == 8
        assert spectrum["velocity_kms"][0] == pytest.approx(data.velocity(2))
        peak = spectrum["peak"]
        assert peak["value"] == max(spectrum["y"]) and peak["velocity_kms"] == pytest.approx(
            data.velocity(peak["channel"])
        )
        by_velocity = await tools("get_spectrum", region_id=source, velocity_range=[2, -2])
        assert 0 < len(by_velocity["y"]) < 16
        fit = await tools("fit_gaussians", region_id=source, channel=8)
        assert "components" in fit, fit

        moments = await tools("make_moments", moments=["integrated", "Moment.MAX"], channels=[2, 12])
        assert [image["moment"] for image in moments["images"]] == ["INTEGRATED", "MAX"]
        pv = await tools("make_pv", line_region_id=line, image_id=cube["image_id"])
        assert pv["image_id"] not in [image["image_id"] for image in moments["images"]]

        catalog = await tools("open_catalog", path="catalog.vot", image_id=cube["image_id"], filters={"Jmag": "<15"})
        assert catalog["num_drawn"] == 5 and len(catalog["first_rows"]["columns"]["Name"]) == 5, catalog

        figure = str(tmp_path / "figure.png")
        exported = await tools.raw("export_figure", path=figure)
        assert json.loads(exported.content[0].text)["path"] == figure
        assert exported.content[1].mime_type == "image/png"
        assert "already exists" in await tools.error("export_figure", path=figure)
        assert not (await tools.raw("export_figure", path=figure, overwrite=True)).is_error

        # What the tools have drawn can be deleted, and what the user has drawn only after a confirmation.
        await tools("set_view", image_id=cube["image_id"], zoom="fit")
        window.run("app.activeFrame.regionSet.addRectangularRegion({x: 5, y: 5}, 4, 4)")
        [users] = [
            r for r in (await tools("get_state", image_id=cube["image_id"]))["regions"] if not r["is_added_by_script"]
        ]
        delete = {"object": "region", "method": "delete", "image_id": cube["image_id"]}
        assert "what the user has made" in await tools.error("call_method", region_id=users["region_id"], **delete)
        await tools("call_method", region_id=line, **delete)

        saved = await tools("save_image", path="mcp-cut.fits", image_id=cube["image_id"], channels=[2, 4])
        assert saved["path"].endswith("mcp-cut.fits")
        assert fits.getdata(live_data / "mcp-cut.fits").shape[-3] == 3
        assert "exist" in await tools.error("save_image", path="mcp-cut.fits", image_id=cube["image_id"])

        assert (await tools("save_workspace", name="mcp"))["name"] == "mcp"
        assert [item["name"] for item in (await tools("open_workspace"))["workspaces"]] == ["mcp"]
        assert "replace_all" in await tools.error("open_workspace", name="mcp")
        await tools("open_workspace", name="mcp", replace_all=True)
        images = {image["file_name"]: image["image_id"] for image in (await tools("get_state"))["images"]}

        histogram = await tools(
            "call_method", object="image", method="histogram", image_id=images["cube.fits"], arguments={"bins": 20}
        )
        assert sum(histogram["result"]["counts"]) == 64 * 48

    try:
        run(test)
    finally:
        (live_data / "mcp-cut.fits").unlink(missing_ok=True)


def test_two_windows_and_a_page_which_is_loaded_again(run, server, open_window):  # noqa: F811
    first, second = open_window(), open_window()
    token = server[0].token.string

    async def test(tools):
        several = await tools("connect")
        assert several["connected"] is False
        assert {window["session_id"] for window in several["windows"]} == {first.session_id, second.session_id}
        assert token not in json.dumps(several)
        assert "Call connect first" in await tools.error("get_state")
        assert (await tools("connect", session_id=second.session_id))["connected"] is True
        # The user sees which program is connected.
        assert second.run("return app.scripting.connection.name") != ""
        second.browser.driver.refresh()
        second.wait_for_id()
        assert "Call connect to connect again" in await tools.error("get_state")
        assert "Call connect first" in await tools.error("get_state")

    run(test)


def test_the_stop_button(run, open_window):  # noqa: F811
    window = open_window()

    async def test(tools):
        await tools("connect")
        window.run("app.scripting.connection.stop()")
        assert "Do not try again" in await tools.error("get_state")
        window.run("app.scripting.connection.allow()")
        await tools("get_state")

    run(test)


def test_preferences(run, open_window):  # noqa: F811
    window = open_window()
    # CARTA adds an ID of its own for the telemetry at some moment.
    stored = "return Object.fromEntries(Array.from(app.preferenceStore.preferences).filter(([k]) => !k.startsWith('telemetry')))"
    before = window.run(stored)
    assert "colormap" not in before

    async def test(tools):
        await tools("connect")
        await tools("open_images", paths=["image.fits"])
        [found] = [
            p for p in (await tools("search_capabilities", words="colormap"))["preferences"] if p["name"] == "colormap"
        ]
        assert "viridis" in found["accepts"] and found["label"]
        change = await tools("change_preferences", values={"colormap": "viridis"})
        assert change["changed"] == [{"name": "colormap", "old": found["value"], "new": "viridis"}]
        assert window.run(stored) == before
        await tools("change_preferences", **change["to_go_back"])

        assert "for this session only" in await tools.error("change_preferences", values={"theme": "dark"})
        for name in ("codeSnippetsEnabled", "telemetryMode"):
            text = await tools.error("change_preferences", values={name: True}, permanent=True)
            assert "Only the user" in text
        assert "colormap" in await tools.error("change_preferences", values={"colormap": "nosuch"})
        assert window.run(stored) == before

        change = await tools("change_preferences", values={"colormap": "magma"}, permanent=True)
        assert change["stored_for_the_user"] and window.run(stored)["colormap"] == "magma"
        assert window.run("return (await app.apiService.getPreferences()).colormap") == "magma"
        # It was the default, so the way back does not store it.
        assert change["to_go_back"] == {"reset": ["colormap"], "permanent": True}
        await tools("change_preferences", **change["to_go_back"])
        assert "colormap" not in window.run("return await app.apiService.getPreferences()")

    try:
        run(test)
    finally:
        window.run("await app.preferenceStore.clearPreferences(['colormap', 'theme'])")


def _pictures(path):
    """The raster images of a figure as PNG data. A PDF file has the same compressed rows as a PNG file."""
    content = path.read_bytes()
    if path.suffix == ".png":
        return [content]
    if path.suffix == ".svg":
        return [base64.b64decode(text) for text in re.findall(rb"data:image/png;base64,([A-Za-z0-9+/=]+)", content)]
    pictures = []
    for head, stream in re.findall(rb"/Subtype /Image\s(.*?)stream\r?\n(.*?)\r?\nendstream", content, re.DOTALL):
        if b"/Colors 3" in head:
            width, height = (int(re.search(rb"/%s (\d+)" % name, head)[1]) for name in (b"Width", b"Height"))
            header = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
            chunks = [(b"IHDR", header), (b"IDAT", stream)]
            pictures.append(
                b"\x89PNG\r\n\x1a\n" + b"".join(struct.pack(">I", len(d)) + k + d + bytes(4) for k, d in chunks)
            )
    return pictures


def _has_color(path, color):
    """Whether a figure has a row of pixels with the color."""
    pictures = _pictures(path)
    assert pictures
    for picture in pictures:
        part = path.with_name("part.png")
        part.write_bytes(picture)
        if ((read_png(part)[..., :3] == color).all(axis=-1).sum(axis=1) > 20).any():
            return True
    return False


def test_the_color_of_pixels_without_a_value(run, open_window, live_data, tmp_path):  # noqa: F811
    import numpy as np
    from astropy.io import fits

    path = live_data / "with-gap.fits"
    with fits.open(live_data / "image.fits") as hdus:
        values = hdus[0].data.astype(">f4")
        values[..., 10:30, 10:40] = np.nan
        fits.writeto(path, values, hdus[0].header)
    window = open_window()
    stored = "return app.preferenceStore.preferences.get('nanColorHex') ?? null"
    before = window.run(stored)

    async def test(tools):
        await tools("connect")
        await tools("open_images", paths=[path.name])
        users = (await tools("set_view", nan_color="user"))["nan_color"]
        for name, color, ending in [("#12ab34", (18, 171, 52), "png"), ("gray", (128, 128, 128), "svg")] + [
            ("#12ab34", (18, 171, 52), "pdf")
        ]:
            figure = tmp_path / f"figure.{ending}"
            assert (await tools("set_view", nan_color=name))["nan_color"] == name
            assert not (await tools.raw("export_figure", path=str(figure))).is_error
            assert _has_color(figure, color), ending
        assert (await tools("set_view", nan_color="user"))["nan_color"] == users
        assert not (await tools.raw("export_figure", path=str(figure), overwrite=True)).is_error
        assert not _has_color(figure, color)
        assert window.run(stored) == before

    try:
        run(test)
    finally:
        path.unlink()


def test_a_cancelled_call(run, open_window, live_data):  # noqa: F811
    """The program gives up while a moment image is made: CARTA stops, and the next call works."""
    import numpy as np
    from astropy.io import fits

    path = live_data / "large-cube.fits"
    with fits.open(live_data / "cube.fits") as hdus:
        header = hdus[0].header
    rng = np.random.default_rng(1)
    fits.writeto(path, rng.normal(size=(600, 700, 700)).astype(">f4"), header)
    window = open_window()
    progress = []

    async def report(value, total, message):
        progress.append(value)

    async def test(tools):
        await tools("connect")
        await tools("open_images", paths=[path.name])
        # On a busy computer the calculation can end before CARTA gets the cancellation. Then try again.
        for _ in range(3):
            progress.clear()
            call = asyncio.create_task(
                tools.client.call_tool("make_moments", {"moments": ["median"]}, progress_callback=report)
            )
            for _ in range(600):
                if progress or call.done():
                    break
                await asyncio.sleep(0.02)
            call.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await call
            state = await asyncio.wait_for(tools("get_state"), 10)
            for _ in range(50):
                jobs = window.run("return Array.from(app.scripting.jobs.values()).map(job => job.status)")
                if "running" not in jobs:
                    break
                await asyncio.sleep(0.1)
            assert "running" not in jobs, jobs
            if "cancelled" in jobs:
                break
        assert "cancelled" in jobs, jobs
        # Only a calculation which has ended made an image.
        assert len(state["images"]) == 1 + jobs.count("done")
        assert progress

    try:
        run(test)
    finally:
        path.unlink()
