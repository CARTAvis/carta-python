import pathlib
import re

import pytest

import carta
from carta.channel_map import ChannelMap
from carta.color_blending import ColorBlending
from carta.contours import Contours
from carta.generation import MomentImages, PvImages
from carta.image import Image
from carta.raster import Raster
from carta.region import LineRegion, RectangularRegion, Region, RegionSet
from carta.session import Session
from carta.wcs_overlay import SessionWCSOverlay

GUIDE = pathlib.Path(carta.agent_guide())

# The class of each name which the guide uses for an object in its examples.
OBJECTS = {
    "session": Session,
    "image": Image,
    "mom0": Image,
    "first": Image,
    "other": Image,
    "image.raster": Raster,
    "image.contours": Contours,
    "mom0.contours": Contours,
    "image.regions": RegionSet,
    "mom0.regions": RegionSet,
    "image.moments": MomentImages,
    "image.pv": PvImages,
    "session.channel_map": ChannelMap,
    "session.wcs": SessionWCSOverlay,
    "region": Region,
    "line": LineRegion,
    "box": RectangularRegion,
    "blending": ColorBlending,
    "carta": carta,
}

# Calls which the guide names before they are on this branch. carta.capabilities comes with #238.
NOT_YET = {("carta", "capabilities")}


def calls():
    """The ``object.method(`` calls in the code of the guide."""
    text = GUIDE.read_text()
    blocks = re.findall(r"```python\n(.*?)```", text, flags=re.S)
    inline = re.findall(r"`([^`\n]+)`", re.sub(r"```.*?```", "", text, flags=re.S))
    code = "\n".join(blocks + inline)
    return sorted(set(re.findall(r"\b([a-z_][\w.]*)\.(\w+)\(", code)))


def test_the_guide_is_in_the_package():
    assert GUIDE.name == "AGENTS.md"
    assert GUIDE.parent == pathlib.Path(carta.__file__).parent
    assert GUIDE.read_text().startswith("# carta-python guide for AI agents")


@pytest.mark.parametrize("owner,name", calls())
def test_every_call_in_the_guide_exists(owner, name):
    if owner not in OBJECTS:
        pytest.skip(f"{owner} is not an object of carta-python")
    if (owner, name) in NOT_YET and not hasattr(OBJECTS[owner], name):
        pytest.xfail(f"{owner}.{name} is not on this branch yet")
    assert hasattr(OBJECTS[owner], name), f"{owner}.{name} does not exist"


def test_the_guide_checks_enough_calls():
    checked = [call for call in calls() if call[0] in OBJECTS]
    assert len(checked) > 30


def test_the_cookbook_scripts_are_published():
    docs = pathlib.Path(__file__).resolve().parents[1] / "docs" / "source"
    scripts = {path.stem for path in (docs / "cookbook").glob("*.py")}
    page = (docs / "cookbook.rst").read_text()
    assert scripts == set(re.findall(r"literalinclude:: cookbook/(\w+)\.py", page))
