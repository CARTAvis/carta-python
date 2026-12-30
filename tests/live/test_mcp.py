"""Live tests of the MCP server, through a real MCP client which starts ``carta-python mcp``."""

import asyncio
import contextlib
import json
import sys

import pytest

pytest.importorskip("mcp")

from mcp import StdioServerParameters  # noqa: E402
from mcp.client import Client  # noqa: E402
from mcp.client.stdio import stdio_client  # noqa: E402

from tests.live.test_local import open_window, server  # noqa: E402, F401

pytestmark = pytest.mark.live


class Tools:
    """A connection of an AI program to the MCP server."""

    def __init__(self, client):
        self.client = client

    async def raw(self, name, **arguments):
        return await self.client.call_tool(name, arguments)

    async def __call__(self, name, **arguments):
        result = await self.raw(name, **arguments)
        [content] = result.content
        assert not result.is_error, content.text
        return json.loads(content.text)

    async def error(self, name, **arguments):
        result = await self.raw(name, **arguments)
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
        print(changed)
        state = await tools("get_state", image_id=second)
        print(json.dumps(state)[:3000])
        assert state["channel"] == 8
        picture = await tools.raw("take_screenshot", max_width=400)
        assert picture.content[0].mime_type == "image/png"
        start = (await tools("get_changes"))["latest"]
        window.run("app.activeFrame.setChannel(2)")
        changes = await tools("get_changes", since=start, wait_seconds=10)
        print(changes)
        print(await tools("search_capabilities", words="beam color"))
        print(
            await tools("call_method", object="image", part="wcs.beam", method="set_color", arguments={"color": "red"})
        )
        print(await tools.error("call_method", object="session", method="execute_js", arguments={"code": "1"}))
        print(await tools.error("set_view", colormap="infermo"))

    run(test)
