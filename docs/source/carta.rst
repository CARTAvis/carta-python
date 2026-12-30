carta package
=============

.. py:module:: carta

The ``carta`` package provides the most common names, so that they can be
imported directly, for example ``from carta import Session, Chrome``. They are
the same objects as in the submodules, and are documented there:

* :obj:`carta.session.Session`
* :obj:`carta.image.Image`, :obj:`carta.color_blending.ColorBlending` and
  :obj:`carta.region.Region`, for type hints and ``isinstance``
* :obj:`carta.fitting.Gaussian` and :obj:`carta.profiles.Line`, the components
  of fits
* :obj:`carta.browser.Chrome`
* :obj:`carta.token.BackendToken`
* :obj:`carta.token.ControllerToken`
* every exception class in :obj:`carta.util`, such as
  :obj:`carta.util.CartaScriptingException`,
  :obj:`carta.util.CartaValidationFailed` and :obj:`carta.util.CartaTimeout`
* the most used enums in :obj:`carta.constants`: ``Auto``, ``Colormap``,
  ``ContourDashMode``, ``CoordinateSystem``, ``FileType``, ``JobStatus``,
  ``NumberFormat``, ``PaletteColor``, ``PanelMode``, ``Polarization``,
  ``RegionType``, ``Scaling``, ``SmoothingMode``, ``SpectralSystem``,
  ``SpectralType``, ``SpectralUnit`` and ``VersionMismatchAction``
* :obj:`carta.units.WorldValue`, :obj:`carta.units.set_strict_units` and
  :obj:`carta.units.strict_units`
* :obj:`carta.jobs.Job`
* :obj:`carta.agent_guide`, the path of the guide for AI agents
* :obj:`carta.capabilities`, a manifest of the public classes, functions,
  methods, properties, attributes and fields,
  which the documentation also publishes as `capabilities.json <capabilities.json>`_

.. autofunction:: carta.agent_guide

.. autofunction:: carta.capabilities

.. py:data:: __version__
   :type: str

   The installed version of ``carta-python``, for example ``"2.0.0"``. It is
   ``"0+unknown"`` if the package is imported from a directory without
   installing it.

.. _type-aliases:

Type aliases
------------

The type annotations use these names for parameters which take several kinds
of values. The docstring of each parameter gives the details.

``CoordinateValue``
    A coordinate in pixels (a number), or a ``WorldCoordinateValue``.
``WorldCoordinateValue``
    A world coordinate string with a unit, such as ``"12h30m00s"``, a
    :obj:`carta.units.WorldValue`, or an astropy angle.
``WorldPointValue``
    A pair of ``WorldCoordinateValue`` values, or an astropy ``SkyCoord``.
``CoordinatePointValue``
    A pair of pixel coordinates (numbers), a ``WorldPointValue``, or an
    astropy ``SkyCoord``. Pixel and world coordinates cannot be mixed in one
    pair.
``SizePointValue``
    A pair of sizes in pixels (numbers), or a pair of ``AngleValue`` values.
    Pixel and angular sizes cannot be mixed in one pair.
``PixelOrAngleValue``
    A size in pixels (a number), a string with an angular size unit such as
    ``"2arcsec"``, or an astropy angle.
``AngleValue``
    A string with an angular size unit, or an astropy angle.
``PhysicalValue``
    A number in the default unit of the quantity, a string with a unit such
    as ``"5 km/s"``, or an astropy quantity.

Exceptions
----------

Every exception which carta-python raises for a scripting error is a
subclass of :obj:`carta.util.CartaScriptingException`, so
``except CartaScriptingException`` catches all of them. Four of them are also
subclasses of a built-in exception, given in brackets. ``TimeoutError`` and
``ConnectionError`` are subclasses of ``OSError``, so ``except OSError:`` also
catches those two:

* :obj:`carta.util.CartaScriptingException`

  * :obj:`carta.util.CartaValidationFailed` (:obj:`ValueError`): a parameter
    is invalid, or a call would change nothing.
  * :obj:`carta.util.CartaTimeout` (:obj:`TimeoutError`): a request did not
    finish before its timeout.

    * :obj:`carta.util.CartaJobTimeout`: a job was still running when the
      time given to wait for it ran out. It has the job as ``job``.
  * :obj:`carta.util.CartaConnectionError` (:obj:`ConnectionError`): the
    backend or controller could not be reached.
  * :obj:`carta.util.CartaBadRequest`: a request could not be built or sent.
  * :obj:`carta.util.CartaRequestFailed`: the backend returned an HTTP error.
  * :obj:`carta.util.CartaActionFailed`: the frontend reported that an action
    failed.
  * :obj:`carta.util.CartaStoppedByUser`: the user has stopped scripts in the CARTA
    window. Do not try again without asking the user.
  * :obj:`carta.util.CartaBadResponse`: the frontend returned an unexpected
    response.

    * :obj:`carta.util.CartaMissingResponse`: an expected response was
      missing.

  * :obj:`carta.util.CartaJobFailed`: a job which runs in the frontend failed.

    * :obj:`carta.util.CartaJobCancelled`: the job was cancelled.

  * :obj:`carta.util.CartaLoginFailed`: a login to a controller could not be
    completed or stored.
  * :obj:`carta.util.CartaBadSession`, :obj:`carta.util.CartaBadID`,
    :obj:`carta.util.CartaBadToken`, :obj:`carta.util.CartaBadUrl` and
    :obj:`carta.util.CartaUnsupportedVersion`: a session, ID, token, URL or
    CARTA version cannot be used.

    * :obj:`carta.util.CartaBadIndex` (:obj:`IndexError`): an index, such as
      a view index, is out of range.

carta.alerts module
-------------------

.. automodule:: carta.alerts
   :members:
   :undoc-members:
   :show-inheritance:

carta.animator module
---------------------

.. automodule:: carta.animator
   :members:
   :undoc-members:
   :show-inheritance:

carta.axes module
-----------------

.. automodule:: carta.axes
   :members:
   :undoc-members:
   :show-inheritance:

carta.auth module
-----------------

.. automodule:: carta.auth
   :members:
   :undoc-members:
   :show-inheritance:

carta.backend module
--------------------

.. automodule:: carta.backend
   :members:
   :undoc-members:
   :show-inheritance:

carta.browser module
--------------------

.. automodule:: carta.browser
   :members:
   :undoc-members:
   :show-inheritance:

carta.catalog module
--------------------

.. automodule:: carta.catalog
   :members:
   :undoc-members:
   :show-inheritance:

carta.changes module
--------------------

.. automodule:: carta.changes
   :members:
   :undoc-members:
   :show-inheritance:

carta.channel_map module
------------------------

.. automodule:: carta.channel_map
   :members:
   :undoc-members:
   :show-inheritance:

carta.color_blending module
---------------------------

.. automodule:: carta.color_blending
   :members:
   :undoc-members:
   :show-inheritance:
   :inherited-members: BasePathMixin, ABC, object
   :exclude-members: CUSTOM_CLASS, view_class

carta.constants module
----------------------

.. automodule:: carta.constants
   :members:
   :undoc-members:
   :show-inheritance:

carta.contours module
---------------------

.. automodule:: carta.contours
   :members:
   :undoc-members:
   :show-inheritance:

carta.export module
-------------------

.. automodule:: carta.export
   :members:
   :undoc-members:
   :show-inheritance:

carta.fitting module
--------------------

.. automodule:: carta.fitting
   :members:
   :undoc-members:
   :show-inheritance:

carta.generation module
-----------------------

.. automodule:: carta.generation
   :members:
   :undoc-members:
   :show-inheritance:

carta.image module
------------------

.. automodule:: carta.image
   :members:
   :undoc-members:
   :show-inheritance:
   :inherited-members: BasePathMixin, ABC, object
   :exclude-members: CUSTOM_CLASS, view_class

carta.jobs module
-----------------

.. automodule:: carta.jobs
   :members:
   :undoc-members:
   :show-inheritance:

carta.lines module
------------------

.. automodule:: carta.lines
   :members:
   :undoc-members:
   :show-inheritance:

carta.local module
------------------

.. automodule:: carta.local
   :members:
   :undoc-members:
   :show-inheritance:

carta.metadata module
---------------------

.. automodule:: carta.metadata
   :members:
   :undoc-members:
   :show-inheritance:

carta.preferences module
------------------------

.. automodule:: carta.preferences
   :members:
   :undoc-members:
   :show-inheritance:

carta.profiles module
---------------------

.. automodule:: carta.profiles
   :members:
   :undoc-members:
   :show-inheritance:

carta.protocol module
---------------------

.. automodule:: carta.protocol
   :members:
   :undoc-members:
   :show-inheritance:

carta.raster module
-------------------

.. automodule:: carta.raster
   :members:
   :undoc-members:
   :show-inheritance:

carta.region module
-------------------

.. automodule:: carta.region
   :members:
   :undoc-members:
   :show-inheritance:

carta.results module
--------------------

.. automodule:: carta.results
   :members:
   :undoc-members:
   :show-inheritance:

carta.scale_bar module
----------------------

.. automodule:: carta.scale_bar
   :members:
   :undoc-members:
   :show-inheritance:

carta.session module
--------------------

.. automodule:: carta.session
   :members:
   :undoc-members:
   :show-inheritance:

carta.spectral module
---------------------

.. automodule:: carta.spectral
   :members:
   :undoc-members:
   :show-inheritance:

carta.token module
------------------

.. automodule:: carta.token
   :members:
   :undoc-members:
   :show-inheritance:

carta.units module
------------------

.. automodule:: carta.units
   :members:
   :undoc-members:
   :show-inheritance:

carta.util module
-----------------

.. automodule:: carta.util
   :members:
   :undoc-members:
   :show-inheritance:

carta.validation module
-----------------------

.. automodule:: carta.validation
   :members:
   :undoc-members:
   :show-inheritance:

carta.vector_overlay module
---------------------------

.. automodule:: carta.vector_overlay
   :members:
   :undoc-members:
   :show-inheritance:

carta.view module
-----------------

.. automodule:: carta.view
   :members:
   :undoc-members:
   :show-inheritance:

carta.wcs_overlay module
------------------------

.. automodule:: carta.wcs_overlay
   :members:
   :undoc-members:
   :show-inheritance:

carta.widgets module
--------------------

.. automodule:: carta.widgets
   :members:
   :undoc-members:
   :show-inheritance:

carta.workspace module
----------------------

.. automodule:: carta.workspace
   :members:
   :undoc-members:
   :show-inheritance:
