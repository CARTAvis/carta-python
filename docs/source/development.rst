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
without numpy, astropy, Selenium, websocket-client and keyring. A test which
needs one of them imports it with ``pytest.importorskip``, so that it is skipped
when the package is missing. A test parameter which needs numpy or astropy is
made with ``with_numpy``, ``with_units`` or ``with_astropy`` from
``tests/helpers.py``, for example ``with_units(lambda u: 2 * u.arcsec)``. The
CI runs the unit tests on Linux with each supported Python version, and on one
Python version on Linux without extras, on Linux with all extras, on macOS and
on Windows. The Windows job may fail until Windows is supported.

Live tests
----------

The tests in ``tests/live`` run carta-python against a real CARTA backend and
frontend in headless Chrome. They make their own small FITS images, so they
need no data files: a cube and a 2D image, and images with the cases which
scripts often meet, such as a cube without a rest frequency or without a
spectral axis, a single channel, four polarizations, a spectral axis which is
not the third axis, and a second cube for spectral matching
(``tests/live/data.py``). They cover opening images, channels by index,
velocity and frequency, spectral matching, channel maps, the angular sizes of
regions and exporting the view. They are skipped unless ``CARTA_LIVE_BACKEND`` is set, so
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
* ``CARTA_LIVE_PORT``: the port of the shared backend. By default it uses the
  first free port from 3002. The backends of the export tests always use the
  first free port.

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
viewer grid or the preferences, must restore it. The export tests start their
own backend and browser, because the frontend can wait for an image tile which
never arrives after earlier tests, and then every export times out
(CARTAvis/carta-frontend#3125). The channel
map tests are skipped until the backend no longer hangs after a channel map
(CARTAvis/carta-backend#1613 and CARTAvis/carta-frontend#2863).

Development topics
------------------

.. toctree::
   :maxdepth: 1

   development/api-conventions
   development/api-contract
   development/release-cycle
