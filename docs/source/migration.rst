Upgrading from carta-python 1.x
===============================

This page lists the changes in ``carta-python`` 2.0 and explains how to update
scripts written for 1.x (the last 1.x release is 1.2.0).

What's new in 2.0
-----------------

:doc:`tour` shows most of the new features with examples.

* The package is published on PyPI as ``carta-python``. Install it with
  ``pip install carta-python``.
* Every session creation method checks the CARTA version. An unsupported
  version raises :obj:`carta.util.CartaUnsupportedVersion`; use
  ``version_mismatch_action=VersionMismatchAction.WARN`` to continue with a
  warning instead.
* Common names can be imported from the ``carta`` package:
  ``from carta import Session, Chrome, BackendToken, ControllerToken,
  VersionMismatchAction, CartaScriptingException``, as well as every
  exception class and the most used enums, such as ``Colormap`` and
  ``Scaling``, and the classes ``Image``, ``ColorBlending``, ``Region``,
  ``Gaussian`` and ``Line``. ``carta.__version__`` gives the installed version.
* Image, color blending, layer and region objects can be compared and used in
  sets and as dictionary keys. Two objects are equal if they belong to the same
  session object and have the same IDs, so ``image in session.images()`` works
  for an image from ``session.active_view``. Regions are compared by their ID
  only, because images which are spatially matched share their regions. The
  cursor region (ID 0) is the exception: cursor regions are equal only if they
  belong to the same image.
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
* ``Session.attach()`` connects to the CARTA window which is open on the same
  computer, without an address, a token or a session ID.
  ``Session.list_local_sessions()`` lists the windows if there are several.
  See :ref:`attach` below.
* ``Session.from_env()`` connects to the session which the environment variables
  ``CARTA_PYTHON_URL``, ``CARTA_PYTHON_SESSION_ID`` and ``CARTA_PYTHON_TOKEN`` give.
* A session can be used in a ``with`` statement, which closes it at the end
  of the block. ``Session.close`` can be called more than once.
* The package has type annotations and a ``py.typed`` marker, so editors can
  show the parameters and return values of its methods, and type checkers
  such as mypy and pyright can check scripts. A parameter which takes an enum is
  annotated with the enum class, such as ``Colormap``, and a point is
  annotated as a tuple: a type checker reports a string such as
  ``"viridis"`` or a point given as a list there, although carta-python still
  accepts them. The names of the type aliases in the signatures are explained
  in :ref:`type-aliases`.
* Selenium is an optional dependency: install
  ``carta-python[browser]`` to create sessions in a browser controlled by the
  wrapper.
* On macOS, sessions which start a local backend use the CARTA desktop app
  in ``/Applications`` by default, if it is installed.
* When a frontend action fails, the error message can include suggestions
  for fixing a version mismatch. :obj:`carta.util.CartaActionFailed` has
  the action ``path``, its ``parameters``, the ``frontend_message`` and the
  error ``code`` as attributes. The code is a name such as
  ``"ERROR_NOT_FOUND"`` or ``"ERROR_INVALID_REQUEST"``. What CARTA says about a
  request which worked, such as a value which it changed, is logged as a warning.
* When CARTA refuses one of the parameters, the exception is
  :obj:`carta.util.CartaValidationFailed`, as when carta-python refuses it
  itself. Its ``parameter`` has the name of the parameter. This also holds for a
  job which fails because of a parameter, such as an object name which SIMBAD
  does not know. A request which is refused for another reason, for example
  because an image is busy or was closed, raises
  :obj:`carta.util.CartaActionFailed`, or :obj:`carta.util.CartaJobFailed` for a
  job, so that a script can try it again. All of them have a ``reason``, such as
  ``"image_busy"``.
* ``Session.default_timeout`` sets the timeout of frontend requests which
  do not give one (10 seconds by default).
* Validation errors for enum parameters list the accepted values and suggest
  a member for a misspelled name, such as ``Scaling.LOG`` for ``"log"``.
* Each frontend call is logged at ``INFO`` level on the
  ``carta_scripting`` logger, with tokens removed. Use
  ``logging.basicConfig(level=logging.INFO)`` to see the calls.
* ``CartaTimeout`` and ``CartaConnectionError`` are also subclasses of the
  built-in ``TimeoutError`` and ``ConnectionError``, which are subclasses of
  ``OSError``. An ``except OSError:`` around carta-python calls now catches
  them too.
* ``Image.regions.add_annulus`` makes the area between two ellipses
  (:obj:`carta.region.AnnularRegion`), for example for a background. It can be
  used for statistics, histograms, spectral profiles, moments and saving a part of an image.
* ``Raster.set_colormap(..., num_steps=8)`` divides a colormap into steps.
* ``Image.set_raster_scaling_matching`` converts the clip range between
  units, such as Jy/beam and K. It raises
  :obj:`carta.util.CartaActionFailed` if there is no conversion.
* ``Raster.set_clip`` can choose the scaling type and the clip range from the
  noise and the peak of the image: ``set_clip(rule=ClipRule.AUTO)``, or
  ``ClipRule.ZSCALE`` for a range similar to zscale of DS9.
  ``Raster.clip_rule`` returns the rule. With ``region=...`` it uses only the
  pixels of a region, and follows it. ``Colormap`` has ``OKABE_ITO``, ``TURBO``,
  ``CIVIDIS``, ``BERLIN``, ``MANAGUA``, ``VANIMO`` and, for angles, the cyclic
  ``TWILIGHT`` and ``TWILIGHT_SHIFTED``.
* World coordinates and angular sizes accept astropy ``SkyCoord``,
  ``Angle`` and ``Quantity`` objects. Install ``carta-python[astropy]``
  to use them; astropy is not required otherwise.
* Rotations accept values with units, for example ``"30deg"`` or
  ``"0.5rad"``, and the same angular units as sizes, such as ``"500mas"``. ``carta.set_strict_units()`` makes a unit mandatory for
  them, and for the other parameters with one documented unit, such as
  velocities and frequencies.
* ``Session.ls`` takes an optional path, so a script can list another
  directory without changing the current one.
* ``session.wcs.global_settings`` is another name for ``session.wcs.global_``.
  The WCS overlay components are ordinary attributes, so editors and type
  checkers can see them.
* ``PaletteColor.CERULEAN`` replaces ``PaletteColor.COBALT``, which the
  frontend does not have, so a cobalt WCS overlay element was drawn in its
  default colour. ``COBALT`` is kept as another name of ``CERULEAN``; the
  string ``"auto-cobalt"`` is refused, so use ``PaletteColor.CERULEAN`` or
  ``"auto-cerulean"`` instead. The
  ``rgb_light`` and ``rgb_dark`` values of the palette colours and
  ``session.wcs.palette_to_rgb`` give the colours of the Blueprint version
  which the frontend uses.
* WCS overlay and beam colours also take HTML colours, such as ``"#000000"``,
  as the GUI's colour picker does. ``color`` returns such a colour as a string
  instead of raising ``ValueError`` when it is not in the palette. A hex
  colour with the wrong number of digits, such as ``"#00000"``, is refused;
  1.x accepted it.
* ``session.wcs.set_publication_style()`` draws the whole WCS overlay in one
  colour, black by default, for figures in publications (#118).
* ``Image.set_channel`` and ``Image.set_polarization`` use the frontend's
  ``setChannel`` and ``setStokes`` actions.
* ``Image.set_channel`` also takes a velocity or a frequency instead of the
  channel index, for example ``set_channel(velocity="5 km/s")`` or
  ``set_channel(frequency="230.538 GHz")``, or an astropy quantity, and
  returns the channel. ``Image.find_channel`` gives the channel without
  changing it, and ``Image.spectral_axis`` gives the value of every channel
  with its coordinate type, unit and system and the rest frequency.
* ``Image.set_spectral_system`` and ``Image.set_spectral_coordinate`` also
  work for cubes. In 1.x they were refused for images other than
  position-velocity images. They set the coordinate of the channel values,
  which ``Image.spectral_axis`` gives and which the GUI shows, and the
  frontend applies them to spectrally matched images too.
* ``Session.channel_map`` shows the channel map view: it enables and
  disables the view, sets the first channel (also by velocity or frequency),
  the step between the channels, the number of columns and rows and the
  labels of the channels, and
  ``Session.export_png`` exports the whole grid.
* ``Session.animator`` plays and stops animations of the channels, the
  polarizations or the images.
* ``Session.open_hips_image`` opens an image of a sky survey.
* ``Session.apply_layout``, ``Session.save_layout``, ``Session.set_theme`` and
  ``Session.preferences`` change the layout, the theme and the preferences.
* Work which runs in the frontend and can take long, such as making moment
  images, is represented by :obj:`carta.jobs.Job`. Methods which start such
  work wait for it by default and return its result; with ``wait=False``
  they return the job, which has ``status``, ``progress``, ``finished``,
  ``wait()`` and ``cancel()``. A job which fails raises
  :obj:`carta.util.CartaJobFailed`, a cancelled job
  :obj:`carta.util.CartaJobCancelled`, and a wait which runs out of time
  :obj:`carta.util.CartaJobTimeout`, which has the job as ``job``. The job
  keeps running after a timeout or an interrupted wait. ``Job.notes`` says what
  was not done exactly as asked, although the job is done.
* Analysis results come back as Python data: ``Image.statistics``,
  ``Image.spectral_profile``, ``Image.spatial_profile``, ``Image.histogram``,
  ``Image.pixel_value`` and ``Image.fit_gaussians``, and the same methods of a
  region where they make sense. They can use another channel or polarization
  than the image shows. ``SpectralProfile.smooth`` and ``SpectralProfile.fit``
  smooth and fit spectra as the GUI does.
* ``Image.moments`` and ``Image.pv`` make moment and PV images, and
  ``Image.pv.preview`` shows PV previews. ``Image.save`` writes an image, or a
  part of it, to a file.
* ``Image.catalogs`` loads catalogs from files, SIMBAD and VizieR, or makes them
  from tables in Python, and draws them. ``Catalog.read_rows`` and ``select`` use
  the selection of the user, and ``Catalog.save`` writes a VOTable on the server. ``Image.search_lines`` and ``Session.search_lines`` search Splatalogue.
* ``Session.save_workspace``, ``load_workspace``, ``export_workspace`` and
  ``import_workspace`` keep and restore a session.
* ``Session.screenshot`` takes a picture of the viewer or of the whole window,
  and ``Session.show_widget`` and ``Session.widgets`` open and list widgets.
* ``Session.execute_js`` runs JavaScript in the CARTA window, if the user has
  enabled code snippets.
* ``Session.export_png`` exports the active view with a resolution scale
  (as the GUI's 2x and 4x export), a size in pixels or centimetres, and a
  DPI written into the file. ``Image.export_channels`` exports one file per
  channel. ``Session.set_view_size``, ``Session.view_size`` and
  ``Session.device_pixel_ratio`` set and read the size of the view.
  With ``width`` or ``height`` the zoom is scaled with the view, so the file
  shows the same field as the screen.
* ``Session.export_pdf`` and ``Session.export_svg`` export the active view with
  the axes, labels, contours, regions and catalogs as vector graphics.
* ``Chrome`` accepts path objects, such as ``pathlib.Path``, for
  ``browser_path`` and ``driver_path``. ``options`` must be a list or a
  tuple; a generator is refused.
* Controllers can be used with every login method, including Google and
  other single sign-on providers, but not with an external login service. ``carta-python auth login URL`` or
  :obj:`carta.auth.login` stores your controller login, and
  ``Session.interact`` and ``Session.create`` use it when no token is given.
  See :ref:`controller-logins` below.
* ``Image.set_rest_frequency`` changes the rest frequency of an image, for the
  velocities which CARTA shows and for the files which it saves.
* ``Image.set_mask`` masks the pixels of an image by their value, also for
  everything which is calculated from the image.
* Images with more axes than CARTA shows, such as time:
  ``Image.set_axis_index`` shows another place on such an axis, and
  ``Session.open_image`` can use the axes in another way, for example time as
  the channels.
* ``Session.set_time_series`` makes open images a time series, and
  ``Session.animator`` plays it. ``Region.photometry`` measures the brightness
  of a source, in one image or at each of the times, and finds the position of a point source in
  the region. *nearby* takes the regions of other sources near it. The method
  ``"aperture"`` is the sum in the region without the background around it.
* ``Image.add_scale_bar`` shows a scale bar, and ``Image.set_offset_coordinates``
  labels the axes with offsets from a position. ``Session.set_cursor`` moves the
  cursor.
* ``describe()`` of a session, an image and a color blending returns their state
  as plain data.
* ``RegionSet.selected`` gives the regions which are selected in the GUI, and
  ``RegionSet.select`` selects some. ``describe()`` lists the regions, the open
  widgets and the state of the animator too.
* ``zoom_to_fit`` of an image shows the whole image.
* The CARTA window shows when a script uses the session, and the user can stop it. Then
  requests raise :obj:`carta.util.CartaStoppedByUser`. ``Session.introduce`` gives the
  name which the window shows. The menu item *File > Server > Copy Python connection*
  copies the code which connects to the window.
* ``Session.changes`` tells what the user or a script changed, and can wait for the
  user. ``Session.added`` and ``Session.remove_added`` list and remove what scripts
  have added.
* Nothing which exists is replaced unless the script asks for it with
  ``overwrite=True``: images, region files, workspaces, layouts, and the files which
  ``Session.export_png``, ``Session.screenshot`` and the other exports write.
  The deprecated ``Session.save_rendered_view`` still replaces a file, as in 1.x.
* ``Session.search_vizier_tables`` finds the tables for a query of VizieR.
* ``Session.alerts`` returns the alerts and notifications of CARTA, and
  ``Session.set_alerts_shown`` and ``Session.alerts_hidden`` turn the dialogs off.
  ``Session.list_workspaces`` and ``Session.delete_workspace`` manage the stored
  workspaces, and ``Session.read_only`` tells whether CARTA can save files.
* ``carta-python mcp`` starts an MCP server, with which an AI program such as
  Claude Desktop uses the open CARTA window. See :doc:`mcp`.
* For AI agents: ``carta.agent_guide()`` gives the path of a guide, and
  ``carta.capabilities()`` a manifest of the public interface. The documentation
  publishes them as `llms.txt <llms.txt>`_, `llms-full.txt <llms-full.txt>`_ and
  `capabilities.json <capabilities.json>`_.

Breaking changes
----------------

These changes can stop a script for 1.x, or change its result.

* 2.0 requires Python 3.11 or later and CARTA 7.0.0 or later.
* ``apply`` and ``plot`` of ``Contours`` and ``VectorOverlay`` wait
  until everything is drawn. ``Contours`` then returns the number of vertices of
  each level. ``wait=False`` returns a job instead.
* ``VectorOverlay.configure`` and ``VectorOverlay.plot`` take
  keyword arguments only, and ``pixel_averaging_enabled`` was removed.
* An invalid session ID or a token of the wrong type passed to
  the session creation methods raises
  :obj:`carta.util.CartaValidationFailed` (it was ``CartaBadID`` or
  ``CartaBadToken``).
* ``Image.from_list`` was removed. Use ``Session.images``.
* ``rotation``, ``set_rotation`` and ``rotate`` of regions raise
  :obj:`carta.util.CartaValidationFailed` on an image whose pixels are not
  square, because CARTA cannot rotate a region on it. In 1.x the region stayed
  upright without an error.
* A parameter which takes a number refuses ``True`` and
  ``False``, NaN and infinity with :obj:`carta.util.CartaValidationFailed`.
  This includes a number with a unit, such as a rotation, and timeouts.
  In 1.x a boolean was accepted as ``1`` or ``0``, and NaN or infinity made
  the request fail with an unclear error. Numbers from numpy, such as
  ``numpy.int64`` and ``numpy.float32``, are accepted.
* A parameter which takes a boolean refuses numbers such as
  ``1`` and ``0`` with :obj:`carta.util.CartaValidationFailed`, and a
  parameter which takes a constant, such as a scaling type, refuses ``True``
  and ``False``. In 1.x these values were sent to the frontend unchanged,
  and it read them differently from the wrapper. ``numpy.bool_`` is
  accepted as a boolean.
* A request which times out raises
  :obj:`carta.util.CartaTimeout`, and a request which cannot reach the
  backend or controller raises :obj:`carta.util.CartaConnectionError`. Both
  were ``CartaBadRequest``.
* Setters whose parameters are all optional raise
  :obj:`carta.util.CartaValidationFailed` when they are called without any
  of them, instead of doing nothing. ``Raster.set_clip`` with only ``min``
  or only ``max`` raises as well.
* ``Raster.set_scaling`` checks ``alpha`` against the range
  which the frontend uses for the scaling type which will be in use, and
  refuses ``alpha`` for a scaling type which does not use one, such as
  ``LINEAR`` or ``GAMMA``. In 1.x a value outside the range was clamped by
  the frontend, and ``alpha`` with such a scaling type did nothing, or set
  the gamma value. ``Raster.alpha`` returns the LOG alpha for these scaling
  types, so do not pass it back to ``set_scaling`` with them. ``gamma`` may
  be between 0.01 and 10, instead of 0.1 and 2.
* The ``carta_scripting`` logger has no handler and no level of
  its own, as the Python documentation recommends for a library. Without any
  logging configuration, warnings and errors are still printed. With
  ``logging.basicConfig()``, each warning is printed once (in 1.x it was
  printed twice), and the level given to ``basicConfig`` applies to
  carta-python as well.
* Parameters which take a list refuse a string, bytes and a
  dictionary with :obj:`carta.util.CartaValidationFailed`. In 1.x a string
  was split into its characters, so ``Session.open_images("img.fits")``
  tried to open a file for each character; pass ``["img.fits"]``. They also
  refuse a ``set`` or ``frozenset`` where the order of the values matters,
  such as ``Session.open_images``, because a set has no order. Lists of IDs
  and contour levels still accept a set. Generators and other iterators are
  refused too, because checking them would use them up. numpy arrays and
  ``range`` objects are still accepted.
* Some style values are checked against the ranges of the
  GUI, and values outside them raise :obj:`carta.util.CartaValidationFailed`.
  In 1.x they were sent to the frontend, which did not check them. If a
  method sets several values and one of them is refused, nothing changes:

  * ``View.set_zoom_level``: the zoom level must be positive.
  * Contours: the thickness must be from 0.5 to 10, and the smoothing factor
    an integer from 1 to 33.
  * ``VectorOverlay.set_thickness``: from 0.5 to 10.
    ``VectorOverlay.set_length_range``: the lengths must not be negative, and
    the minimum must not be greater than the maximum.
  * The font sizes of the WCS overlay and the colorbar: from 7 to 96.
  * The widths of the WCS overlay: at least 0.001 for the grid and the axes,
    from 0.001 to 30 for the ticks, and from 0.5 to 30 for the border.
  * The colorbar: a width from 1 to 100, an offset from 0 to 100, a border
    and tick width from 0.5 to 30, a tick density from 0.2 to 20, a tick length
    of at least 0.5, and a precision from 0 to 15. Its label can be rotated by
    -90 or 90 degrees, but not by 0.
  * ``Global.set_tolerance``: at least 0.1. ``Grid.set_gap``: at least 0.001.
    ``set_precision``: a whole number.
  * ``Session.cd`` and ``Session.resolve_file_path`` refuse a path which is
    not a string.
* World coordinates and angular sizes: strings without a unit are refused, and
  the strings no longer depend on the session's number format.
  ``Image.set_center`` and ``Image.zoom_to_size`` raise an exception when CARTA
  cannot use the position or the size. See :ref:`coordinates-and-units` below.
* In a session attached to the user's browser or the desktop
  app (``Session.attach``, ``Session.interact`` and
  ``Session.start_and_interact``),
  ``open_image`` and the other methods which open images raise
  :obj:`carta.util.CartaValidationFailed` if images are already open and
  ``append`` is not given. See :ref:`opening-images` below.
* ``Session.rendered_view_data`` raises
  :obj:`carta.util.CartaValidationFailed` if there is no active view or if
  the browser could not create the image because it would be too large, and
  :obj:`carta.util.CartaBadResponse` if the frontend returns image data which
  is not a PNG image. In 1.x it raised ``AttributeError`` without an active
  view, and returned empty bytes for an image which was too large.
* A headless ``Chrome()`` has a fixed window size
  (1920 x 1080), a device pixel ratio of 1, hidden scroll bars, the sRGB
  color profile, ANGLE for WebGL and the light color scheme, so that exported
  images have the same size and colors on every computer with the same CARTA
  preferences. A theme set in the CARTA preferences of the user who runs the
  backend, for example a dark theme, still applies. On a computer with
  a high-resolution screen, exported images are half as wide and high as in
  1.x; use ``device_scale_factor=2`` or ``export_png(..., scale=2)`` for the
  old size. Use ``software_rendering=True`` on a server without a GPU.
* :obj:`carta.token.ControllerToken` is an opaque string. Its
  ``expires``, ``username``, ``refresh`` and ``scripting`` properties and
  its ``valid()`` method were removed, and ``Protocol.check_refresh_token``
  was removed. ``Protocol.request_refresh_token`` is deprecated.
* ``Session.start_and_interact`` raises :obj:`carta.util.CartaBadSession` when it
  cannot read the frontend URL or the session ID from the backend output, instead
  of ``CartaBadUrl`` or ``CartaBadID``.
* An action which CARTA refuses because of one of its parameters raises
  :obj:`carta.util.CartaValidationFailed` instead of ``CartaActionFailed``.
* ``Session.image_by_id``, and the WCS overlay methods which take ``image_ids``,
  raise :obj:`carta.util.CartaBadID` for an image which is not open.
  ``Session.active_frame`` raises ``TypeError`` if the active view is a color
  blending image.
* ``Image.shape`` and ``Image.polarizations`` return tuples,
  and ``Image.spectral_systems_supported`` and
  ``Image.spectral_coordinate_types_supported`` return frozensets (they were
  lists and sets in 1.x). These values are cached, so they can no longer be
  changed by mistake. ``Image.header`` returns a new copy each time.
* ``Image.polarizations`` has ``None`` for a polarization whose name the file does
  not give.
* ``Backend.output`` and ``Backend.errors`` are ``collections.deque`` objects which
  keep only the most recent lines. They were lists.
* ``Browser.exit`` was removed. Use ``Session.close``.
* ``ContourDashMode.NEGATIVE_ONLY`` has the value ``"Negative only"``, which
  the current frontend uses (it was ``"NegativeOnly"``). Use the enum member
  instead of the string. The string ``"auto-cobalt"`` is refused as well; use
  ``PaletteColor.CERULEAN``.
* ``VectorOverlaySource`` is an ``IntEnum``, so ``str()`` of its members is
  the number, for example ``"-1"`` for ``VectorOverlaySource.NONE``. It was
  ``"VectorOverlaySource.NONE"``.
* The text representation of an image changed from ``123:0:image.fits`` to
  ``Image(image_id=0, file_name='image.fits')``. It sends no request to the
  frontend, so it shows only the values which are already known.
* ``Session.cd`` raises :obj:`carta.util.CartaActionFailed` if the directory does
  not exist. In 1.x it changed to every path without an error.
* ``Session.set_viewer_mode``, ``Session.set_viewer_grid`` and ``Session.cd`` change
  this session only. In 1.x they also changed the stored preferences of the user.
  The panels go back to the preferences when the last image is closed or replaced, so set them
  after opening the images.
* ``Session.pwd`` returns ``"/"`` in the top-level folder. It returned an empty
  string.
* On macOS, ``Session.start_and_interact`` and ``Session.start_and_create`` start the
  CARTA desktop app if it is installed, and not the ``carta`` on ``PATH``, unless you
  give ``executable_path``.
* CARTA 7 has other names for some attributes which a script can only read with
  ``get_value`` or use in a :obj:`carta.util.Macro`. The old names are gone. The methods
  of ``Image`` use the new ones:

  .. list-table::
     :header-rows: 1

     * - CARTA 6
       - CARTA 7
     * - ``requiredChannel``
       - ``chosen.channel``
     * - ``requiredStokes``
       - ``chosen.stokes``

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
     - 3.11 or later
   * - CARTA
     - 4.0 or later
     - 7.0.0 or later

CARTA 6 renamed frontend properties which the wrapper uses, so some 1.x
features, such as the WCS overlay settings, do not work with current CARTA
versions. If you cannot upgrade CARTA to 7.0.0 or later, keep using 1.2.0.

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

.. _attach:

Connecting to a CARTA on the same computer
------------------------------------------

In 1.x, a script needed the address with the token and the session ID, also for
a CARTA on the same computer:

.. code-block:: python

    session = Session.interact("http://localhost:3002/?token=SECURITY_TOKEN", 123456)

In 2.0, this connects to the window which is open:

.. code-block:: python

    session = Session.attach()

If several windows are open, choose one with ``Session.attach(session_id)``. The
error and ``Session.list_local_sessions()`` give the IDs. A CARTA which is started
from the command line needs the option ``--enable-scripting``.
``Session.interact`` works as before, and is still needed for a controller and
for a CARTA on another computer.

CARTA version check
-------------------

In 1.x, ``Session.interact`` did not check that the frontend session could be
reached. In 2.0, every session creation method (``attach``, ``from_env``, ``interact``,
``start_and_interact``, ``create`` and ``start_and_create``) asks the frontend
for its CARTA version when the session is created:

* If the version is older than 7.0.0, or cannot be read, the method raises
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
     - ``session.active_view``
   * - ``session.open_LEL_image(...)``
     - ``session.open_lel_image(...)``, with the same parameters
   * - ``session.save_rendered_view(file_name, background_color)``
     - ``session.export_png(file_name, background=background_color)``
   * - ``session.rendered_view_data(background_color)``
     - ``session.export_png(background=background_color)``, which returns the
       data without a path
   * - ``session.rendered_view_url(background_color)``
     - ``session.export_png(background=background_color)``
   * - ``session.wcs.set_view_area(width, height)``
     - ``session.set_view_size(width, height)``
   * - ``Protocol.request_refresh_token(url, username, path)``
     - ``carta.auth.login(url)`` or
       ``carta.auth.login_with_password(url, username)``; see
       :ref:`controller-logins`

Before:

.. code-block:: python

    images = session.image_list()
    img = session.image_by_id(0)
    active = session.active_frame()

After:

.. code-block:: python

    images = session.images()
    img = session.view_by_id(image_id=0)
    active = session.active_view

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

.. _controller-logins:

Controller logins
-----------------

In 1.x, a script signed in to a controller with a username and password,
which worked only with local (PAM or LDAP) authentication, and saved the
result to a file which it loaded for every session. In 2.0, carta-python
stores your own controller login, with any login method that the controller
uses, and the session creation methods find it by the URL.

Before:

.. code-block:: python

    from carta import Session, ControllerToken
    from carta.protocol import Protocol

    Protocol.request_refresh_token("https://carta.example.org/", "USERNAME", "path/to/token")
    session = Session.interact(
        "https://carta.example.org/", 123456, ControllerToken.from_file("path/to/token")
    )

After, log in once:

.. code-block:: shell

    carta-python auth login https://carta.example.org/

and then:

.. code-block:: python

    from carta import Session

    session = Session.interact("https://carta.example.org/", 123456)

See :ref:`controller-login` in the quick start for computers without a
display, and for logging in with a username and password. The
stored login gives a script the same access as your controller login; treat
it like a password.

* The requests of a script to a controller do not follow a redirect, so that
  they are not sent to another address. In 1.x they did. If the address of your
  controller redirects, for example from ``http://`` to ``https://``, use the
  final address.
* A ``ControllerToken`` passed explicitly, for example one loaded with
  ``ControllerToken.from_file``, still works. carta-python does not decode
  it, so it no longer raises ``CartaBadToken`` for a login cookie which is
  not a readable JWT, and it does not check the expiry date itself: the
  controller decides whether the login is still valid, and a login which it
  does not accept raises :obj:`carta.util.CartaBadToken`.
* If no token is given and the URL contains none, the login stored for that
  URL is used. In 1.x this raised ``CartaBadToken``; it still does if no login
  is stored.
* Access tokens are renewed automatically when they are about to expire, and
  once more if the controller refuses one. If the controller sends an
  updated login, a stored login is updated as well.
* ``Protocol.request_refresh_token`` gives a ``DeprecationWarning``. A wrong
  username or password raises :obj:`carta.util.CartaLoginFailed` (it was
  ``CartaRequestFailed``).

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
  :obj:`carta.util.CartaBadIndex` (see below).
* ``Session.image_by_id`` if the image is not open.
* ``view_index`` of a view which was closed.
* ``Image.regions.get(region_id)`` if there is no region with that ID.
* The WCS overlay methods which take ``image_ids`` (for example
  ``session.wcs.title.set_text(text, image_ids)`` and the
  ``session.wcs.beam`` methods) if an image is not open. In 1.x these
  methods did not check the IDs.

An index which is out of range, such as a ``view_index`` of
``Session.views`` or ``Session.view_by_id``, raises
:obj:`carta.util.CartaBadIndex`. It is a subclass of both
:obj:`carta.util.CartaBadID` and ``IndexError``, so code which catches
``IndexError`` still works.

:obj:`carta.session.Session.start_and_interact` raises
:obj:`carta.util.CartaBadSession` when it cannot read the frontend URL or the
session ID from the backend output, as
:obj:`carta.session.Session.start_and_create` does. In 1.x it raised
``CartaBadUrl`` and ``CartaBadID``.

``Session.create_color_blending()`` without ``images`` raises
:obj:`carta.util.CartaValidationFailed` when no images are open.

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
``Raster.set_scaling`` and ``Contours.plot``,
did nothing in 1.x when they were called without any of them. They now raise
:obj:`carta.util.CartaValidationFailed`, so that a mistake in a script is
reported. ``Raster.set_clip`` also raises when only ``min`` or only ``max``
is given without ``rank``; give both to set a custom range.

.. _coordinates-and-units:

Coordinates and units
---------------------

**World coordinates.** In 1.x, ``Image.set_center`` read world
coordinate strings in the session's number format, so the same script
worked or failed depending on ``session.wcs.numbers.set_format`` or on the
format a user had chosen in the GUI. In 2.0 the input does not depend on the
number format. A world coordinate can be:

* degrees with a unit: ``"187.5deg"``, ``"-30.5 degrees"``;
* hours or degrees with letters: ``"12h30m00s"``, ``"-30d30m00s"``;
* values with colons: ``"12:30:00"``. These are read as hours for the right
  ascension of an equatorial system (ICRS, FK5 or FK4) and as degrees
  otherwise, unless the session's number format for the axis is H:M:S or
  D:M:S. Use letters to avoid any doubt;
* a :obj:`carta.units.WorldValue`, as returned by
  ``Image.to_world_coordinate_points``;
* an astropy ``Angle`` or ``Quantity``, or a single ``SkyCoord`` instead of
  a pair. A ``SkyCoord`` is converted to the session's coordinate system.

Strings without a unit are refused. In 1.x, ``"187.5"`` meant degrees for a
coordinate and arcseconds for a size. Numbers are still pixels.

World coordinates need an image with valid WCS information and a sky
coordinate system. If the session's coordinate system is set to image
coordinates, the conversion methods, ``set_center`` and the region methods
raise ``CartaValidationFailed`` instead of using the previous sky system.

Other changes to the accepted values:

* values with colons need all three fields: ``"12:30:00"``. ``"12:30:"``
  and ``"::30"`` were accepted in 1.x when the number format was H:M:S or
  D:M:S, and are refused now;
* a negative longitude, such as ``"-10deg"`` or ``"-1h"``, is wrapped into
  the range 0 to 360 degrees. In 1.x, ``"-10deg"`` lost its sign and was
  read as 10 degrees when the number format was degrees. A longitude of 360
  degrees or more is refused;
* a :obj:`carta.units.WorldValue` must be given for its own axis and in the
  coordinate system in which the image is shown. With
  ``CoordinateSystem.AUTO``, that is the system of the image's own file, or of
  the image to which it is matched spatially, so two images can have different
  systems. ``session.wcs.global_.effective_coordinate_system`` and
  ``session.wcs.numbers.format`` are those of the active image;
* an astropy ``SkyCoord`` is converted to the system of the image with the
  equinox which CARTA uses. With ``CoordinateSystem.AUTO``, that is the
  equinox (and, for FK4, the epoch) of the file. If a system is set for the
  session, it is J2000 for FK5 and B1950 for FK4. ``SkyCoord`` objects
  returned with ``output="skycoord"`` use the same frame;
* the strings returned with ``output="strings"`` have no unit when the number
  format is degrees, so pass the default ``WorldValue`` objects to other
  methods instead.

``set_center`` raises ``CartaValidationFailed`` for a world position which has
no position in the image, for example one on the far side of the sky in a SIN
projection, and ``zoom_to_size`` raises ``CartaActionFailed`` when the frontend
does not accept the size. In 1.x these calls did nothing, or moved the view far
away.

Before:

.. code-block:: python

    session.wcs.numbers.set_format(NumberFormat.DEGREES, NumberFormat.DEGREES)
    image.set_center("187.5", "-30.5")

After:

.. code-block:: python

    image.set_center("187.5deg", "-30.5deg")
    image.set_center("12h30m00s", "-30d30m00s")

    from astropy.coordinates import SkyCoord
    image.set_center(SkyCoord.from_name("M87"))

**Returned coordinates.** ``Image.to_world_coordinate_points`` returns pairs
of :obj:`carta.units.WorldValue` objects, which hold the value in degrees,
the axis and the coordinate system. They can be passed to any method which
accepts world coordinates. They are not numbers, so they cannot be mistaken
for pixel positions. Use ``output="strings"`` for the strings formatted by
the frontend, or ``output="skycoord"`` for astropy ``SkyCoord``
objects. The region properties which return world coordinates, such as
``Region.wcs_center``, return :obj:`carta.units.WorldValue` objects too.

.. code-block:: python

    [(ra, dec)] = image.to_world_coordinate_points([(100, 100)])
    ra.degrees  # 187.5
    image.set_center(ra, dec)

    [(ra, dec)] = image.to_world_coordinate_points([(100, 100)], output="strings")

**Angular sizes** accept strings with a unit, such as ``"2arcsec"`` or
``'2"'``, and astropy angle quantities. Numbers are pixels. A string without
a unit, which meant arcseconds in 1.x, is refused.

**Physical quantities.** Parameters with one documented unit accept a plain
number in that unit, a string with a unit or an astropy quantity. These are
the region rotations and the vector overlay rotation offset, in degrees; the
``velocity`` and ``frequency`` of ``Image.set_channel``,
``Image.find_channel`` and ``ChannelMap.set_start_channel``, in km/s and Hz;
and the ``distance`` of ``Image.add_scale_bar``, in parsecs. With
``carta.set_strict_units()``, a plain number other than zero is refused for
these parameters, so that a value in the wrong unit is not used by mistake.
Values in the unit of the image, such as contour levels, the clip range and
the vector overlay intensities, are plain numbers.

.. code-block:: python

    import carta

    carta.set_strict_units()
    region.set_rotation("30deg")
    image.vectors.set_rotation_offset("90deg")

.. _opening-images:

Opening images in a user's session
----------------------------------

``open_image``, ``open_complex_image``, ``open_lel_image``,
``open_images`` and ``open_hypercube`` close the open images unless
``append=True`` is given. In a session that carta-python started in its own
browser (``Session.create`` or ``Session.start_and_create``), this is still
the default. In a session attached to the user's browser or the desktop app,
the images belong to the user, so a script which forgets ``append=True``
would close the user's work. There, these methods now raise
:obj:`carta.util.CartaValidationFailed` if images are already open and
``append`` is not given. Give ``append=True`` to add the image, or
``append=False`` to close the open images on purpose.

Before:

.. code-block:: python

    session = Session.interact(url, session_id)
    session.open_image("cube.fits")  # closed the user's images

After:

.. code-block:: python

    session = Session.interact(url, session_id)
    session.open_image("cube.fits", append=True)

``Session.open_as_color_blending`` takes the same ``append`` parameter, and
combines only the files it opens. With ``append=True`` the images which were
already open are kept, but the first new image becomes the spatial reference,
as in 1.x.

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
* ``fractional_intensity`` must be a boolean. Numbers, such as ``1`` or
  ``0.5``, are rejected.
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

* The backend output is read in a background thread for as long as the process
  runs.
* ``Backend.stop`` no longer waits forever. It sends ``SIGINT`` and waits up
  to ``timeout`` seconds (default 10), and then sends ``SIGTERM`` and
  ``SIGKILL`` if the process is still running. ``Session.close`` uses it, so
  closing a session waits at most about 15 seconds for the backend.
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

From a development version of 2.0
---------------------------------

These names were only in development versions, and have no deprecated alias:

.. list-table::
   :header-rows: 1

   * - Development version
     - 2.0
   * - ``region.focus()``
     - ``region.center_view()``
   * - ``text.set_text_position(...)``
     - ``text.set_position(...)``
   * - ``compass.set_label(...)``
     - ``compass.set_labels(...)``
   * - ``compass.set_label_offset(...)``
     - ``compass.set_label_offsets(...)``
   * - ``compass.set_arrowhead_visible(...)``
     - ``compass.set_arrowheads_visible(...)``
   * - ``region.to_polygon()``, ``line.to_polyline()``
     - ``region.as_polygon()``, ``line.as_polyline()``, which keep the region
       unless you give ``delete=True``
   * - ``image.scale_bars()``
     - ``image.scale_bar``, a property: an image has one scale bar or none, and
       ``image.add_scale_bar`` changes the one which is there
   * - ``Region.existing``, ``Region.from_list``, ``Layer.from_list``
     - ``image.regions.list()`` or ``image.regions.get(region_id)``, and
       ``color_blending.layers``

Known CARTA issues
------------------

These are problems in the CARTA frontend which affect scripts. carta-python
raises an error instead of giving a wrong result.

* The frontend draws a blank or empty image without an error when the
  canvas is larger than the browser can draw (`CARTAvis/carta-frontend#3109
  <https://github.com/CARTAvis/carta-frontend/issues/3109>`_).
  ``Session.export_png`` checks the WebGL limit of a browser which
  carta-python started before it changes the view, and raises an error for an
  empty image. For a high resolution, use ``scale`` rather than a very large
  ``width`` or ``height``, and pass ``strict=True`` to raise an error instead
  of a warning when the frontend lowers the scale.
