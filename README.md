carta-python
------------

Control [CARTA](https://cartavis.org), the Cube Analysis and Rendering Tool for Astronomy, from Python: open images, change how they are shown, make moment and position-velocity images, read statistics, spectra and fits, and export figures.

```python
from carta import Chrome, Session
from carta.constants import Moment

with Session.start_and_create(Chrome()) as session:
    cube = session.open_image("cube.fits")
    mom0 = cube.moments.generate([Moment.INTEGRATED])[Moment.INTEGRATED]
    mom0.make_active()
    session.export_png("mom0.png")
```

If CARTA is already open on your computer, connect to that window with `session = Session.attach()`.

Start with [the tour](https://carta-python.readthedocs.io/en/latest/tour.html), from the installation to a first figure.

Installation
------------

Requires Python 3.11 or later. Required dependencies are installed automatically.

CARTA 7.0 or later is needed. Install the beta release of `carta-python` 2.0 with:

    pip install --pre --upgrade carta-python

or from a local checkout of this repository with:

    pip install .

The distribution was previously installed as `carta`. Both distributions provide the `carta` import package, so uninstall the old one first with `pip uninstall carta`.

To create a new frontend session which is controlled by the wrapper instead of connecting to an existing frontend session, install the optional browser dependencies with `pip install --pre --upgrade "carta-python[browser]"`, or `pip install ".[browser]"` from a local checkout.

You also need to make sure that your desired browser is installed, together with a corresponding web driver.

The [documentation](https://carta-python.readthedocs.io) has a tour, a cookbook of complete scripts, and the API reference.

The design considers session and image objects to be lightweight conduits to the frontend. They store as little state as possible and are not guaranteed to be unique or valid connections -- it is the caller's responsibility to manage the objects and store retrieved data as required.

Development
-----------

Development uses [`uv`](https://docs.astral.sh/uv/). From the root directory of the repository, create the development environment:

```
uv sync --all-extras
```

This creates a local virtual environment, installs the package in editable mode with its optional dependencies, and installs the development tools from `uv.lock`.

Run the tests and checks:

```
uv run pytest tests/                 # unit tests
uv run pytest -v tests/              # verbose unit tests
uv run pytest --cov=carta tests/     # coverage
uv run ruff check                    # lint
uv run ruff format --check           # formatting check
```

To fix lint and formatting issues:

```
uv run ruff check --fix
uv run ruff format
```

See the [`pytest` documentation](https://docs.pytest.org/) for more options. After changing dependencies in `pyproject.toml`, update the lock file with `uv lock`.

Documentation
-------------

Build the docs locally with Sphinx:

```
uv run sphinx-build -W -b html docs/source docs/build/html
```

Or use the Makefile shortcut inside the `docs/` directory:

```
cd docs
uv run make html
```

Then open `docs/build/html/index.html` in a browser:

```
open docs/build/html/index.html        # macOS
xdg-open docs/build/html/index.html    # Linux
```

The published docs are hosted on [Read the Docs](https://carta-python.readthedocs.io). Read the Docs installs the package and its development dependencies with `uv sync`, using `uv.lock`.
