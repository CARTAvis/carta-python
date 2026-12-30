Development
===========

Set up a development environment with ``uv``:

.. code-block:: shell

   uv sync --all-extras

Run the test suite and documentation build before submitting changes:

.. code-block:: shell

   uv run pytest
   uv run sphinx-build -W -b html docs/source docs/build/html

The unit tests also run without the extras, because carta-python must work
without numpy, astropy, Selenium, websocket-client, keyring and the MCP SDK. A test which
needs one of them imports it with ``pytest.importorskip``, so that it is skipped
when the package is missing. A test parameter which needs numpy or astropy is
made with ``with_numpy``, ``with_units`` or ``with_astropy`` from
``tests/helpers.py``, for example ``with_units(lambda u: 2 * u.arcsec)``. The
CI runs the unit tests on Linux with each supported Python version, and on one
Python version on Linux without extras, on Linux with all extras, on macOS and
on Windows.

Live tests
----------

The tests in ``tests/live`` run carta-python against a real CARTA backend and
frontend in headless Chrome. They make their own small FITS images, so they
need no data files: a cube and a 2D image, and images with the cases which
scripts often meet, such as a cube without a rest frequency or without a
spectral axis, a single channel, four polarizations, a spectral axis which is
not the third axis, and a second cube for spectral matching
(``tests/live/data.py``). They cover opening images, channels by index,
velocity and frequency, spectral matching, channel maps, moment and PV images, region statistics, spectral and spatial profiles, histograms, pixel values, the
rest frequency, the angular sizes of regions, exporting the view, saving images, alerts, workspaces, screenshots and the cookbook scripts. They are skipped unless ``CARTA_LIVE_BACKEND`` is set, so
``uv run pytest`` and the CI do not run them. Run them before submitting a
change which depends on how the frontend or backend behaves:

.. code-block:: shell

   CARTA_LIVE_BACKEND=/path/to/carta_backend uv run pytest tests/live

The environment variables are:

* ``CARTA_LIVE_BACKEND``: the ``carta_backend`` executable. Required.
* ``CARTA_LIVE_FRONTEND``: a frontend build folder, passed to the backend as
  ``--frontend_folder``. By default the backend uses its own frontend.
* ``CARTA_LIVE_CHROMEDRIVER``: the chromedriver to use. By default Selenium
  Manager finds or downloads one.
* ``CARTA_LIVE_PORT``: the port of the backend. By default it uses the first
  free port from 3002.
* ``CARTA_LIVE_HIPS_SERVICE``: set it to ``1`` for a backend with the option
  ``--hips-service``. The tests of the survey images then use a service of
  their own; without it they are skipped.

The backend only listens on ``127.0.0.1``, only reads the folder of the test
images, and ignores the user's and the system's CARTA configuration files. It
runs with an empty temporary home folder, so it uses the default CARTA
preferences instead of those of the user who runs the tests, and does not
change them. Relative paths in the variables are relative to the folder in
which the tests are run. The live tests need the
``browser`` and ``astropy`` extras (``uv sync --all-extras``); without them
they fail instead of being skipped.

The live tests share one backend and one browser, and each test starts with no
open images. A test which changes other state, such as color blendings, the
viewer grid, the channel map or the preferences, must restore it.

Development topics
------------------

.. toctree::
   :maxdepth: 1

   development/api-conventions
   development/api-contract
   development/release-cycle
