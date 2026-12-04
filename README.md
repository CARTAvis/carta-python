carta-python
------------

This is a prototype of a scripting interface which uses a generic HTTP interface in the CARTA backend as a proxy to call actions on the CARTA frontend.

Requires Python 3.11 or later. Required dependencies are installed automatically.

Once `carta-python` 2.0 is published on PyPI, install the latest release with:

    pip install --upgrade carta-python

Until then, install from a local checkout of this repository:

    pip install .

The distribution was previously installed as `carta`. Both distributions provide the `carta` import package, so uninstall the old one first with `pip uninstall carta`.

To create a new frontend session which is controlled by the wrapper instead of connecting to an existing frontend session, install the optional browser dependencies with `pip install --upgrade "carta-python[browser]"`, or `pip install ".[browser]"` from a local checkout.

You also need to make sure that your desired browser is installed, together with a corresponding web driver.

Some example usage of the client as a module is shown in the [documentation](https://carta-python.readthedocs.io).

The client is under rapid development and this API should be considered experimental and subject to change depending on feedback. The current overall design principle considers session and image objects to be lightweight conduits to the frontend. They store as little state as possible and are not guaranteed to be unique or valid connections -- it is the caller's responsibility to manage the objects and store retrieved data as required.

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
