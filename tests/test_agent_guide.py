import ast
import importlib.util
import pathlib
import re

import pytest

import carta
import carta.constants

GUIDE = pathlib.Path(carta.agent_guide())

# The class of each name which the guide uses for an object in its examples. The objects which they lead to, such as
# image.raster, are found through the attributes, properties and return types in carta.capabilities(). A layer which
# adds an example with a new name adds the name here.
OBJECTS = {
    "carta": "carta",
    "Session": "carta.session.Session",
    "Image": "carta.image.Image",
    "session": "carta.session.Session",
    "image": "carta.image.Image",
    "mom0": "carta.image.Image",
    "first": "carta.image.Image",
    "other": "carta.image.Image",
    "region": "carta.region.Region",
    "line": "carta.region.LineRegion",
    "point": "carta.region.PointAnnotation",
    "box": "carta.region.RectangularRegion",
    "blending": "carta.color_blending.ColorBlending",
    "cube": "carta.image.Image",
    "catalog": "carta.catalog.Catalog",
    "cat": "carta.catalog.Catalog",
    "table": "carta.catalog.Catalog",
    "preview": "carta.generation.PvPreview",
    "spectrum": "carta.results.SpectralProfile",
    "curve": "carta.results.Photometry",
    "fit": "carta.profiles.ProfileFit",
    "job": "carta.jobs.Job",
    "widget": "carta.widgets.Widget",
}

# Lower-case names in the code of the guide which are not objects of carta-python.
OTHER_NAMES: set[str] = set()

# Names which the guide gives as examples of methods which do not exist.
MISSING_ON_PURPOSE = {"image.get_spectrum", "image.fit", "image.fit_profile"}


@pytest.fixture(scope="module")
def manifest():
    entries = carta.capabilities()
    by_name = {(entry["object"], entry["name"]): entry for entry in entries}
    classes = {}
    for entry in entries:
        if entry["kind"] == "class":
            classes[entry["object"]] = entry["object"]
            classes.setdefault(entry["name"], entry["object"])
    return by_name, classes


def code():
    """The Python code of the guide: the code blocks and the inline code, without the string literals."""
    text = GUIDE.read_text()
    blocks = re.findall(r"```python\n(.*?)```", text, flags=re.S)
    inline = re.findall(r"`([^`\n]+)`", re.sub(r"```.*?```", "", text, flags=re.S))
    return re.sub(r"\"[^\"\n]*\"|'[^'\n]*'", '""', "\n".join(blocks + inline))


def calls():
    """The ``object.method(`` calls in the code of the guide."""
    return sorted(set(re.findall(r"\b([A-Za-z_][\w.]*)\.(\w+)\(", code())))


def references():
    """The ``object.attribute`` chains in the code of the guide which are not calls, such as ``image.moments``."""
    return sorted(set(re.findall(r"(?<![\w.])([A-Za-z_]\w*(?:\.\w+)+)(?![\w(])", code())))


def _class_of(type_text, classes):
    """The class which a type in the manifest names, or ``None`` if it names none or several."""
    candidates = [part.strip() for part in (type_text or "").split("|") if part.strip() not in ("None", "")]
    return classes.get(candidates[0]) if len(candidates) == 1 else None


def resolve(chain, manifest):
    """Follow a chain such as ``image.raster.set_colormap`` through the manifest, and return the entry of its last part.

    A chain through a module of the package, such as ``carta.constants.Colormap``, or through an enum of
    :obj:`carta.constants`, such as ``Colormap.INFERNO``, is checked with ``hasattr``. Another capitalised root, such as
    ``Session``, must be a class in the manifest.
    """
    by_name, classes = manifest
    root, *parts = chain.split(".")
    if root not in OBJECTS and hasattr(carta.constants, root):
        target = getattr(carta.constants, root)
        for part in parts:
            assert hasattr(target, part), f"{chain} does not exist"
            target = getattr(target, part)
        return {"kind": "constant"}
    if root not in OBJECTS:
        assert root[0].isupper() and root in classes, f"{chain}: {root} is not an object, an enum or a class"
    current = OBJECTS.get(root) or classes[root]
    entry = None
    for i, part in enumerate(parts):
        if current is None:
            pytest.fail(f"{chain}: the type of {'.'.join([root, *parts[:i]])} is not one class in the manifest")
        if current == "carta" and (current, part) not in by_name and importlib.util.find_spec(f"carta.{part}"):
            module = importlib.import_module(f"carta.{part}")
            for rest in parts[i + 1 :]:
                assert hasattr(module, rest), f"{chain} does not exist"
                module = getattr(module, rest)
            return {"kind": "module"}
        entry = by_name.get((current, part))
        if entry is None and part.isupper():
            # A constant of a class, such as Session.DRAW_TIMEOUT
            owner = importlib.import_module(current.rsplit(".", 1)[0])
            assert hasattr(getattr(owner, current.rsplit(".", 1)[1]), part), f"{chain} does not exist"
            return {"kind": "constant"}
        assert entry is not None, f"{chain}: {current} has no {part} in carta.capabilities()"
        current = _class_of(entry.get("type") or entry.get("returns"), classes)
    return entry


def test_the_guide_names_only_known_objects():
    roots = {chain.split(".")[0] for chain in references()} | {owner.split(".")[0] for owner, _ in calls()}
    unknown = {root for root in roots if root[0].islower() and root not in OBJECTS and root not in OTHER_NAMES}
    assert not unknown, f"add these names to OBJECTS or OTHER_NAMES: {sorted(unknown)}"


def test_the_objects_are_in_the_manifest(manifest):
    _, classes = manifest
    for name, path in OBJECTS.items():
        assert path == "carta" or path in classes, name


def test_the_guide_is_in_the_package():
    assert GUIDE.name == "AGENTS.md"
    assert GUIDE.parent == pathlib.Path(carta.__file__).parent
    assert GUIDE.read_text().startswith("# carta-python guide for AI agents")


@pytest.mark.parametrize("owner,name", calls())
def test_every_call_in_the_guide_exists(owner, name, manifest):
    if owner.split(".")[0] in OTHER_NAMES:
        pytest.skip(f"{owner} is not an object of carta-python")
    entry = resolve(f"{owner}.{name}", manifest)
    assert entry["kind"] in ("method", "classmethod", "staticmethod", "function", "class", "module"), (
        f"{owner}.{name} is a {entry['kind']}, not a function"
    )


@pytest.mark.parametrize("chain", references())
def test_every_attribute_in_the_guide_exists(chain, manifest):
    if chain.split(".")[0] in OTHER_NAMES:
        pytest.skip(f"{chain} is not an object of carta-python")
    if chain in MISSING_ON_PURPOSE:
        with pytest.raises(AssertionError):
            resolve(chain, manifest)
        return
    resolve(chain, manifest)


@pytest.mark.parametrize(
    "chain",
    ["Colormap.INFERNOO", "Statistic.RMSS", "Sesion.interact", "Session.interactt", "carta.constants.Colormapp"],
)
def test_a_misspelled_name_is_refused(chain, manifest):
    with pytest.raises(AssertionError):
        resolve(chain, manifest)


def test_the_keyword_arguments_in_the_guide_exist(manifest):
    blocks = re.findall(r"```python\n(.*?)```", GUIDE.read_text(), flags=re.S)
    checked = 0
    for node in ast.walk(ast.parse("\n".join(blocks))):
        if not (isinstance(node, ast.Call) and node.keywords and isinstance(node.func, ast.Attribute)):
            continue
        chain = ast.unparse(node.func)
        if chain.split(".")[0] in OTHER_NAMES:
            continue
        parameters = resolve(chain, manifest).get("parameters", [])
        if any(p["kind"] == "var_keyword" for p in parameters):
            continue
        for keyword in node.keywords:
            assert keyword.arg in {p["name"] for p in parameters}, f"{chain} has no parameter {keyword.arg}"
        checked += 1
    assert checked


def test_the_guide_checks_enough_calls():
    checked = [call for call in calls() if call[0].split(".")[0] in OBJECTS]
    assert len(checked) > 30
    assert any(chain == "image.moments" for chain in references())


def test_the_cookbook_scripts_are_published():
    docs = pathlib.Path(__file__).resolve().parents[1] / "docs" / "source"
    scripts = {path.stem for path in (docs / "cookbook").glob("*.py")}
    page = (docs / "cookbook.rst").read_text()
    assert scripts == set(re.findall(r"literalinclude:: cookbook/(\w+)\.py", page))
