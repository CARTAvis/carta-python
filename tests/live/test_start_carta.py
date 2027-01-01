"""Live tests of the MCP tools which open and close CARTA. The browser of the user is a headless one here."""

import asyncio
import os
import signal
import subprocess
import sys
import time

import pytest

pytest.importorskip("mcp")

from mcp import StdioServerParameters  # noqa: E402
from mcp.client import Client  # noqa: E402
from mcp.client.stdio import stdio_client  # noqa: E402

from tests.live import conftest  # noqa: E402
from tests.live.test_local import Window  # noqa: E402
from tests.live.test_mcp import Tools  # noqa: E402

pytestmark = [pytest.mark.live, pytest.mark.skipif(sys.platform == "win32", reason="the test uses shell scripts")]


def descendants():
    """The processes which this one has started, also through others, with their commands."""
    children = {}
    commands = {}
    for line in subprocess.check_output(["ps", "-axo", "pid=,ppid=,command="], text=True).splitlines():
        pid, parent, command = line.split(None, 2)
        children.setdefault(int(parent), []).append(int(pid))
        commands[int(pid)] = command
    found, look = {}, [os.getpid()]
    while look:
        for pid in children.get(look.pop(), []):
            found[pid] = commands[pid]
            look.append(pid)
    return found


def alive(pids):
    states = subprocess.run(["ps", "-o", "pid=,stat=", "-p", ",".join(map(str, pids))], capture_output=True, text=True)
    return [line for line in states.stdout.splitlines() if "Z" not in line.split()[1]]


def assert_ended(pids):
    end = time.monotonic() + 15
    while (left := alive(pids)) and time.monotonic() < end:
        time.sleep(0.2)
    assert not left


@pytest.fixture
def carta(tmp_path, live_data):
    """The settings folder, the file with the address for the browser of the user, and a program for ``--carta``."""
    address = tmp_path / "address"
    commands = tmp_path / "commands"
    commands.mkdir()
    program = tmp_path / "carta_backend"
    program.write_text(
        f'#!/bin/sh\nPATH="{commands}:$PATH" exec "{conftest.BACKEND}" --frontend-folder "{conftest.FRONTEND}" "$@"\n'
    )
    program.chmod(0o755)
    # The commands with which the server opens the browser of the user
    for name in ("open", "xdg-open"):
        command = commands / name
        command.write_text(f'#!/bin/sh\nprintf %s "$1" > "{address}.new"\nmv "{address}.new" "{address}"\n')
        command.chmod(0o755)
    settings = tmp_path / "settings"
    settings.mkdir()
    return settings, address, program


def run(carta, test):
    settings, _, program = carta
    arguments = ["-m", "carta", "mcp", "--settings-folder", str(settings), "--carta", str(program)]

    async def main():
        async with Client(stdio_client(StdioServerParameters(command=sys.executable, args=arguments))) as client:
            await asyncio.wait_for(test(Tools(client)), 90)

    asyncio.run(main())


def pids_of_servers(settings):
    return [int(path.stem) for path in (settings / "run").glob("*.json")]


def test_in_the_background(carta, live_data, tmp_path):
    settings, address, _ = carta
    before = set(descendants())
    left = []

    async def test(tools):
        assert "start_carta" in await tools.error("connect")
        started = await tools("start_carta", in_background=True, folder=str(live_data))
        assert started["connected"] and started["in_background"]
        assert "cube.fits" in (await tools("list_files"))["files"]
        await tools("open_images", paths=["image.fits"])
        figure = tmp_path / "figure.png"
        assert not (await tools.raw("export_figure", path=str(figure))).is_error and figure.stat().st_size > 1000
        assert f"session_id={started['session_id']}" in await tools.error("start_carta", in_background=True)

        first = pids_of_servers(settings) + [pid for pid, c in descendants().items() if "chrom" in c.lower()]
        assert len(first) > 2
        # What the user has not seen needs no question.
        assert (await tools("close_carta"))["closed"] == started["session_id"]
        assert_ended(first)
        assert "start_carta" in await tools.error("get_state")

        await tools("start_carta", in_background=True)
        left.extend(set(descendants()) - before)

    run(carta, test)
    assert_ended(left)
    assert not address.exists()


def test_nothing_stays_if_the_tools_are_killed(carta):
    before = set(descendants())
    left = []

    async def test(tools):
        await tools("start_carta", in_background=True)
        left.extend(set(descendants()) - before)
        [tools_pid] = [pid for pid, c in descendants().items() if "carta mcp" in c]
        os.kill(tools_pid, signal.SIGKILL)

    try:
        run(carta, test)
    except Exception:
        # The client can complain about the end of the tools.
        pass
    assert len(left) > 3
    assert_ended(left)


def test_a_window_of_the_user(carta, live_data):
    settings, address, _ = carta
    windows = []

    async def open_window(tools, **arguments):
        address.unlink(missing_ok=True)
        call = asyncio.create_task(tools("start_carta", folder=str(live_data), **arguments))
        while not address.exists():
            assert not call.done(), call.result()
            await asyncio.sleep(0.1)
        windows.append(await asyncio.to_thread(Window, address.read_text()))
        return await call

    async def test(tools):
        started = await open_window(tools)
        window = windows[0]
        assert started["connected"] and started["session_id"] == window.session_id
        [server] = pids_of_servers(settings)
        assert "open already" in await tools.error("start_carta")
        second = await open_window(tools, another=True)
        assert second["session_id"] == windows[1].session_id
        assert len((await tools("connect"))["windows"]) == 2
        # The user has done nothing in the second window.
        await tools("open_images", paths=["image.fits"])
        assert (await tools("close_carta"))["closed"] == second["session_id"]

        await tools("connect")
        window.run(f"app.appendFile({str(live_data)!r}, 'cube.fits', '', false)")
        while not window.run("return app.frames.length"):
            await asyncio.sleep(0.1)
        assert "worked in this window" in await tools.error("close_carta")
        assert alive([server])

    async def next_tools(tools):
        """Another start of the tools does not own the window."""
        started = await tools("connect")
        assert started["session_id"] == windows[0].session_id
        assert "only the user can close it" in await tools.error("close_carta", remove_work_of_user=True)

    try:
        run(carta, test)
        # The window stays when the AI program ends.
        [server] = pids_of_servers(settings)
        time.sleep(1)
        assert alive([server])
        run(carta, next_tools)
    finally:
        for window in windows:
            window.browser.close()
        for pid in pids_of_servers(settings):
            os.kill(pid, signal.SIGTERM)
            assert_ended([pid])
