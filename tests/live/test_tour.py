"""A live test which runs the examples of the tour in the documentation, one after another, so that they stay correct."""

import importlib.util
import os
import pathlib
import re
import shutil
import textwrap

import pytest

pytestmark = pytest.mark.live

SOURCE = pathlib.Path(__file__).resolve().parents[2] / "docs" / "source"


def examples():
    """The line and the code of each example, without those which start CARTA or need the internet."""
    text = (SOURCE / "tour.rst").read_text()
    for block in re.finditer(r"(\.\. (?:startup|online)\n\n)?\.\. code-block:: python\n\n((?: {4}.*\n|\n)+)", text):
        if not block[1]:
            yield text.count("\n", 0, block.start(2)) + 1, textwrap.dedent(block[2])


@pytest.fixture
def folder(session, live_data, tmp_path, monkeypatch):
    spec = importlib.util.spec_from_file_location("make_sample_files", SOURCE / "tour" / "make_sample_files.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.write_files(live_data / "tour")
    monkeypatch.chdir(tmp_path)
    mode, grid = session.viewer_mode, session.viewer_grid
    channel_map = session.channel_map
    labels, columns, rows, step = channel_map.labels, channel_map.columns, channel_map.rows, channel_map.channel_step
    start = session.pwd()
    session.export_workspace("before.json")
    session.cd("tour")
    yield tmp_path
    session.import_workspace("before.json")
    session.cd(start)
    channel_map.set_grid(columns=columns, rows=rows)
    channel_map.set_channel_step(step)
    channel_map.set_labels(*labels)
    session.set_viewer_grid(*grid)
    session.set_viewer_mode(mode)


def test_the_examples_of_the_tour(session, live_data, folder):
    names = {"session": session}
    for line, code in examples():
        # The name and the line show in the traceback of an error.
        exec(compile("\n" * (line - 1) + code, str(SOURCE / "tour.rst"), "exec"), names)
    if os.environ.get("CARTA_LIVE_KEEP"):
        shutil.copytree(folder, os.environ["CARTA_LIVE_KEEP"], dirs_exist_ok=True)
    for name in ("first-figure.png", "pv.png", "two-colors.png", "channels.png", "window.png"):
        assert (folder / name).read_bytes().startswith(b"\x89PNG"), name
    assert len(names["fit"]) == 2
    assert (live_data / "tour" / "mom0.fits").exists() and (live_data / "tour" / "part.fits").exists()
