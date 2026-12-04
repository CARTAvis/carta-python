Development
===========

Set up a development environment with ``uv``:

.. code-block:: shell

   uv sync --all-extras

Run the test suite and documentation build before submitting changes:

.. code-block:: shell

   uv run pytest
   uv run sphinx-build -W -b html docs/source docs/build/html

Live tests
----------

The tests in ``tests/live`` run carta-python against a real CARTA backend and
frontend in headless Chrome. They make their own small FITS images, so they
need no data files. They are skipped unless ``CARTA_LIVE_BACKEND`` is set, so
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
* ``CARTA_LIVE_PORT``: the port of the backend. The default is ``3300``.

All live tests share one backend and one browser, and each test starts with no
open images. The backend reads the CARTA preferences of the user who runs it,
such as the theme, so exported images can differ between users.

Development topics
------------------

.. toctree::
   :maxdepth: 1

   development/api-conventions
   development/api-contract
   development/release-cycle
