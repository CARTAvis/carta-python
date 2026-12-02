Upgrading from carta-python 1.x
===============================

This page lists the changes in ``carta-python`` 2.0 and explains how to update
scripts written for 1.x (the last 1.x release is 1.2.0).

What's new in 2.0
-----------------

* The package is published on PyPI as ``carta-python``. Install it with
  ``pip install carta-python``. It requires Python 3.10 or later and
  CARTA 6.1.0 or later.
* Every session creation method checks the CARTA version. An unsupported
  version raises :obj:`carta.util.CartaUnsupportedVersion`; use
  ``version_mismatch_action=VersionMismatchAction.WARN`` to continue with a
  warning instead.
* Common names can be imported from the ``carta`` package:
  ``from carta import Session, Chrome, BackendToken, ControllerToken,
  VersionMismatchAction, CartaScriptingException``, as well as every
  exception class and the most used enums, such as ``Colormap`` and
  ``Scaling``. ``carta.__version__`` gives the installed version.
* Views: a session can contain images and color blending images.
  ``Session.views``, ``Session.images``, ``Session.color_blendings``,
  ``Session.active_view`` and ``Session.view_by_id`` replace the old image
  list methods.
* New color blending support: ``Session.create_color_blending``,
  ``Session.open_as_color_blending`` and :obj:`carta.color_blending.ColorBlending`.
* New region and annotation support through ``Image.regions``
  (:obj:`carta.region.RegionSet`).
* ``Session.image_list``, ``Session.image_by_id`` and ``Session.active_frame``
  are deprecated. They still work in 2.x, give a ``DeprecationWarning``, and
  will be removed in 3.0.
* Missing image, color blending, view and region IDs raise
  :obj:`carta.util.CartaBadID`.
* A session can be used in a ``with`` statement, which closes it at the end
  of the block. ``Session.close`` can be called more than once.
* **Breaking:** ``VectorOverlay.configure`` and ``VectorOverlay.plot`` take
  keyword arguments only, and ``pixel_averaging_enabled`` was removed.
* **Breaking:** an invalid session ID or a token of the wrong type passed to
  the session creation methods raises
  :obj:`carta.util.CartaValidationFailed` (it was ``CartaBadID`` or
  ``CartaBadToken``).
* **Breaking:** ``Image.from_list`` was removed. Use ``Session.images``.
* Selenium is an optional dependency: install
  ``carta-python[browser]`` to create sessions in a browser controlled by the
  wrapper.
* On macOS, sessions which start a local backend use the CARTA desktop app
  in ``/Applications`` by default, if it is installed.
* When a frontend action fails, the error message can include suggestions
  for fixing a version mismatch. :obj:`carta.util.CartaActionFailed` has
  the action ``path``, its ``parameters`` and the ``frontend_message`` as
  attributes.
* **Breaking:** a request which times out raises
  :obj:`carta.util.CartaTimeout`, and a request which cannot reach the
  backend or controller raises :obj:`carta.util.CartaConnectionError`. Both
  were ``CartaBadRequest``.
* **Breaking:** setters whose parameters are all optional raise
  :obj:`carta.util.CartaValidationFailed` when they are called without any
  of them, instead of doing nothing. ``Raster.set_clip`` with only ``min``
  or only ``max`` raises as well.
* ``Session.default_timeout`` sets the timeout of frontend requests which
  do not give one (10 seconds by default).
* Validation errors for enum parameters list the accepted values and suggest
  a member for a misspelled name, such as ``Scaling.LOG`` for ``"log"``.
* Each frontend call is logged at ``INFO`` level on the
  ``carta_scripting`` logger, with tokens removed. The logger is set to
  ``WARNING`` by default; use
  ``logging.getLogger("carta_scripting").setLevel(logging.INFO)`` to see the
  calls.
* ``CartaTimeout`` and ``CartaConnectionError`` are also subclasses of the
  built-in ``TimeoutError`` and ``ConnectionError``, which are subclasses of
  ``OSError``. An ``except OSError:`` around carta-python calls now catches
  them too.
* Parameters which take a list refuse generators and other iterators, because
  checking them would use them up. Pass a list or a tuple.

The sections below explain how to update a 1.x script.

Installation
------------

In 1.x the package was installed from a local checkout of the repository, and
its distribution name was ``carta``. In 2.0 the distribution name is
``carta-python``. The import name is still ``carta``. Both distributions
provide the ``carta`` import package, so uninstall the old one first:

.. code-block:: shell

    pip uninstall carta
    pip install --upgrade carta-python

To create sessions in a headless browser (``Session.create`` and
``Session.start_and_create``), also install the optional browser
dependencies. In 1.x you had to install ``selenium`` yourself:

.. code-block:: shell

    pip install --upgrade "carta-python[browser]"

``carta-python`` 2.0 no longer depends on ``simplejson``.

See :doc:`quickstart` for more installation options, including ``uv``.

Supported versions
------------------

.. list-table::
   :header-rows: 1

   * -
     - 1.x
     - 2.0
   * - Python
     - 3.6 or later
     - 3.10 or later
   * - CARTA
     - 4.0 or later
     - 6.1.0 or later

CARTA 6 renamed frontend properties which the wrapper uses, so some 1.x
features, such as the WCS overlay settings, do not work with current CARTA
versions. If you cannot upgrade CARTA to 6.1.0 or later, keep using 1.2.0.

Imports and version
-------------------

The submodule imports from 1.x still work. The most common names can now also
be imported from the ``carta`` package.

Before:

.. code-block:: python

    from carta.session import Session
    from carta.browser import Chrome
    from carta.token import BackendToken

After:

.. code-block:: python

    from carta import Session, Chrome, BackendToken

    import carta
    print(carta.__version__)

See :doc:`carta` for the full list.

CARTA version check
-------------------

In 1.x, ``Session.interact`` did not check that the frontend session could be
reached. In 2.0, every session creation method (``interact``,
``start_and_interact``, ``create`` and ``start_and_create``) asks the frontend
for its CARTA version when the session is created:

* If the version is older than 6.1.0, or cannot be read, the method raises
  :obj:`carta.util.CartaUnsupportedVersion`.
* If the request fails, for example because the session ID is wrong, the
  method raises :obj:`carta.util.CartaBadSession`.

To continue with an unsupported version and only log a warning, pass
``version_mismatch_action=VersionMismatchAction.WARN``. The
``connection_check_timeout`` parameter sets how long to wait for the version
request (the default is 10 seconds).

.. code-block:: python

    from carta import Session, VersionMismatchAction

    session = Session.interact(
        "http://HOSTNAME:PORT?token=SECURITY_TOKEN",
        123456,
        version_mismatch_action=VersionMismatchAction.WARN,
    )
    print(session.carta_version)

``session.carta_version`` is the version reported by the frontend. CARTA
versions earlier than 6.0 do not report a version, so with
``VersionMismatchAction.WARN`` this property raises an exception for them.

Views and color blending
------------------------

In 2.0, the views of a session can be images (:obj:`carta.image.Image`) or
color blending images (:obj:`carta.color_blending.ColorBlending`). Use these
session methods:

* :obj:`carta.session.Session.views` returns all open views in display order.
* :obj:`carta.session.Session.images` returns the open images.
* :obj:`carta.session.Session.color_blendings` returns the open color
  blending images.
* :obj:`carta.session.Session.active_view` returns the active view.
* :obj:`carta.session.Session.view_by_id` returns the view with a given
  ``view_index``, ``image_id`` or ``color_blending_id``. Pass exactly one of
  these keyword arguments.

Each view has a ``view_index`` property and a ``make_active`` method.

.. code-block:: python

    for view in session.views():
        print(view.view_index, view)

    img = session.view_by_id(image_id=0)
    cb = session.view_by_id(color_blending_id=0)
    first = session.view_by_id(view_index=0)

See :doc:`quickstart` for examples of creating and changing color blending
images.

Deprecated methods
------------------

These methods still work in 2.x, but give a ``DeprecationWarning``. They will
be removed in 3.0.

.. list-table::
   :header-rows: 1

   * - 1.x
     - 2.0
   * - ``session.image_list()``
     - ``session.images()``, or ``session.views()`` to include color blending
       images
   * - ``session.image_by_id(image_id)``
     - ``session.view_by_id(image_id=image_id)``
   * - ``session.active_frame()``
     - ``session.active_view()``

Before:

.. code-block:: python

    images = session.image_list()
    img = session.image_by_id(0)
    active = session.active_frame()

After:

.. code-block:: python

    images = session.images()
    img = session.view_by_id(image_id=0)
    active = session.active_view()

Two deprecated methods also behave differently from 1.x:

* ``image_by_id`` checks that the image is open and raises
  :obj:`carta.util.CartaBadID` if it is not. In 1.x it returned an image
  object without checking.
* ``active_frame`` raises ``TypeError`` if the active view is a color blending
  image. ``active_view`` returns the color blending object instead.

Python shows a ``DeprecationWarning`` by default only when the call is in the
script that you run. To find every deprecated call, turn the warnings into
errors:

.. code-block:: shell

    python -W error::DeprecationWarning your_script.py

Exceptions
----------

All exception classes defined in :obj:`carta.util` (such as
:obj:`carta.util.CartaBadID` and :obj:`carta.util.CartaValidationFailed`) are
still subclasses of :obj:`carta.util.CartaScriptingException`.

A missing ID raises :obj:`carta.util.CartaBadID`:

* ``Session.images(image_ids)`` and ``Session.color_blendings(color_blending_ids)``
  if an ID is not open.
* ``Session.view_by_id`` with an ``image_id`` or ``color_blending_id`` which
  is not open. With a ``view_index`` which is out of range it raises
  ``IndexError``.
* ``Session.image_by_id`` if the image is not open.
* ``view_index`` of a view which was closed.
* ``Image.regions.get(region_id)`` if there is no region with that ID.
* The WCS overlay methods which take ``image_ids`` (for example
  ``session.wcs.title.set_text(text, image_ids)`` and the
  ``session.wcs.beam`` methods) if an image is not open. In 1.x these
  methods did not check the IDs.

Invalid arguments to the session creation methods raise
:obj:`carta.util.CartaValidationFailed`:

* A session ID which is not an integer or a string of digits. In 1.x this
  raised ``CartaBadID``.
* A token of the wrong type. :obj:`carta.session.Session.interact` and
  :obj:`carta.session.Session.create` accept a
  :obj:`carta.token.BackendToken` or :obj:`carta.token.ControllerToken`
  object. :obj:`carta.session.Session.start_and_interact` and
  :obj:`carta.session.Session.start_and_create` accept only a
  :obj:`carta.token.BackendToken` object. In 1.x the token was checked
  only when the connection to the backend was set up, and an object which
  was not a token raised ``CartaBadToken``.

Before:

.. code-block:: python

    from carta.util import CartaBadID

    try:
        session = Session.interact(url, "abc")
    except CartaBadID:
        ...

After:

.. code-block:: python

    from carta.util import CartaValidationFailed

    try:
        session = Session.interact(url, "abc")
    except CartaValidationFailed:
        ...

Timeouts and connection errors
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

A request which does not finish before its timeout raises
:obj:`carta.util.CartaTimeout`, which is also a :obj:`TimeoutError`. A
request which cannot reach the backend or controller raises
:obj:`carta.util.CartaConnectionError`, which is also a
:obj:`ConnectionError`. In 1.x both raised ``CartaBadRequest``, which is now
used only for requests that could not be built or sent for other reasons.

Before:

.. code-block:: python

    from carta.util import CartaBadRequest

    try:
        image.set_channel(100)
    except CartaBadRequest:
        ...

After:

.. code-block:: python

    from carta import CartaTimeout

    session.default_timeout = 60  # for slow actions on large images

    try:
        image.set_channel(100)
    except CartaTimeout:
        ...

Setters called without arguments
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

Setters whose parameters are all optional, such as
``Raster.set_scaling``, ``Contours.plot`` and ``Region.set_line_style``,
did nothing in 1.x when they were called without any of them. They now raise
:obj:`carta.util.CartaValidationFailed`, so that a mistake in a script is
reported. ``Raster.set_clip`` also raises when only ``min`` or only ``max``
is given without ``rank``; give both to set a custom range.

Using a session in a ``with`` statement
---------------------------------------

A session can be used as a context manager. ``session.close()`` is called when
the block ends, also when an exception is raised. This stops only the browser
and the backend that the wrapper started.

Before:

.. code-block:: python

    session = Session.start_and_create(Chrome())
    try:
        session.open_image("image.fits")
    finally:
        session.close()

After:

.. code-block:: python

    with Session.start_and_create(Chrome()) as session:
        session.open_image("image.fits")

``Session.close`` can now be called more than once. It also closes the HTTP
connections of the session.

Vector overlay
--------------

:obj:`carta.vector_overlay.VectorOverlay.configure` and
:obj:`carta.vector_overlay.VectorOverlay.plot` changed:

* All parameters are keyword-only. Positional calls raise ``TypeError``.
* ``pixel_averaging_enabled`` was removed. To turn off pixel averaging, set
  ``pixel_averaging=1``. ``pixel_averaging`` must be a positive integer.
* ``fractional_intensity`` must be a boolean (``0`` and ``1`` are also
  accepted). Other numbers, such as ``0.5``, are rejected.
* The new ``threshold_option`` parameter selects whether the threshold applies
  to Stokes I or to linear polarization.

Before:

.. code-block:: python

    from carta.constants import VectorOverlaySource

    img.vectors.configure(
        VectorOverlaySource.COMPUTED, VectorOverlaySource.COMPUTED, False
    )

After:

.. code-block:: python

    from carta.constants import VectorOverlaySource

    img.vectors.configure(
        angular_source=VectorOverlaySource.COMPUTED,
        intensity_source=VectorOverlaySource.COMPUTED,
        pixel_averaging=1,
    )

Other changes
-------------

* ``ContourDashMode.NEGATIVE_ONLY`` has the value ``"Negative only"``, which
  the current frontend uses (it was ``"NegativeOnly"``). Use the enum member
  instead of the string.
* ``VectorOverlaySource`` is an ``IntEnum``, so ``str()`` of its members is
  different on Python 3.11 and later.
* ``Image.from_list`` was removed. Use ``session.images()``.
* The text representation of image and session objects changed. For example,
  an image is shown as
  ``Image(view_index=0, file_name='image.fits', image_id=0)``.
* ``Backend.output`` and ``Backend.errors`` are
  ``collections.deque`` objects which keep only the most recent lines.
  The backend output is read in a background thread for as long as the
  process runs.
* On macOS, when the backend is started on the local host (without
  ``remote_host``), the default ``executable_path="carta"`` uses
  ``/Applications/CARTA.app`` if it is installed, and otherwise ``carta`` on
  ``PATH``. Pass ``executable_path`` to use another installation.
* ``ControllerToken.save`` creates the token file with owner-only (``0600``)
  permissions on POSIX systems.
* New enum members and enums in :obj:`carta.constants`, for example
  ``Colormap`` colors, ``Scaling.SINH`` and ``Scaling.ASINH``,
  ``CoordinateSystem.IMAGE``,
  ``ColormapSet``, ``ImageType`` and ``VersionMismatchAction``.
* New ``Image`` methods to convert coordinates and sizes, for example
  :obj:`carta.image.Image.from_world_coordinate_points` and
  :obj:`carta.image.Image.to_angular_size_points`.
