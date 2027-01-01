CARTA scripting quick start
===========================

Installation
------------

The initial PyPI release, ``carta-python`` 2.0.0, supports CARTA 7.0.0 or
later. Session creation inspects the CARTA version reported by the frontend
and reports a version mismatch when this requirement is not met. As new
``carta-python`` series are published, the compatibility table retains the
recommended series for older CARTA releases.

The recommended installation workflow is:

#. Install the latest available ``carta-python`` release.
#. Connect to the desired CARTA session as described in
   `Connecting to an existing interactive session`_.
#. If session creation reports a version mismatch, follow its suggestion to
   upgrade CARTA or install the recommended older ``carta-python`` series.
#. Pin the selected release in the script or project so future installations
   use the same compatible version.

For the initial 2.0.0 release, a version mismatch only recommends upgrading
CARTA because no older ``carta-python`` releases exist on PyPI. Once multiple
series have been published, a mismatch may also recommend an older series.
For example, the following hypothetical future compatibility table response
shows ``carta-python`` 3.0.x recommending 2.0.x for CARTA 7.0:

.. code-block:: text

    CartaUnsupportedVersion: CARTA version validation failed:
    - CARTA version '7.0.0' is older than the minimum '7.2.0' required for complete functionality with carta-python 3.0.x.

    Suggested actions:
    - Upgrade CARTA to at least '7.2.0'.
    - If CARTA cannot be upgraded, use carta-python 2.0.x, the recommended series for CARTA 7.0 - 7.1.
    - If this combination is known to work, set `version_mismatch_action=VersionMismatchAction.WARN`.

Requires **Python 3.11** or later. Install with ``pip``:

.. code-block:: shell

    pip install --upgrade carta-python

If the compatibility error recommends an older published series, install the
latest release in that series. For example, for a recommendation of
``2.0.x``:

.. code-block:: shell

    pip install --upgrade "carta-python~=2.0.0"

If your script is managed with ``uv``, add the pinned dependency to the
script's inline metadata and run the script with ``uv run``. The following
example selects the latest release in the ``2.0.x`` series:

.. code-block:: shell

    uv add --script your_script.py "carta-python~=2.0.0" --upgrade-package carta-python
    uv run your_script.py

This updates the PEP 723 dependency metadata at the top of
``your_script.py``. It will look similar to:

.. code-block:: python

    # /// script
    # dependencies = [
    #   "carta-python~=2.0.0",
    # ]
    # ///

To add the latest ``carta-python`` release without selecting a specific
series, use:

.. code-block:: shell

    uv add --script your_script.py carta-python --upgrade-package carta-python
    uv run your_script.py

If the script already contains an exact pin such as
``carta-python==1.0.0``, specify the new requirement explicitly with
``uv add --script``. Updating a package in the system Python environment with
``pip`` does not change the isolated environment used by ``uv run``.

The required Python library dependencies should be installed automatically. To create new frontend sessions which are controlled by the wrapper instead of connecting to existing frontend sessions, you also need to install the optional browser dependencies:

.. code-block:: shell

    pip install --upgrade "carta-python[browser]"

For a script managed with ``uv``, add the optional extra to the script's inline
metadata:

.. code-block:: shell

    uv add --script your_script.py "carta-python[browser]"
    uv run your_script.py

To pin a browser-enabled release series, combine the extra with a version
constraint, for example:

.. code-block:: shell

    uv add --script your_script.py "carta-python[browser]~=2.0.0" --upgrade-package carta-python
    uv run your_script.py

If ``your_script.py`` already pins ``carta-python``, include the existing
version constraint when adding the ``browser`` extra. For example, replace
``carta-python~=2.0.0`` with ``carta-python[browser]~=2.0.0`` in one command.
Adding ``carta-python[browser]`` without a version constraint can replace the
existing requirement and remove its version restriction.

You need access either to a CARTA backend executable, on the local host or on a remote host which you can access through SSH, or to a CARTA controller instance (a multi-user system with web-based authentication). You must be able to access the frontend served by this CARTA instance. If you are using your own backend executable, you must start it with the ``--enable_scripting`` commandline parameter to enable the scripting interface.

If you want to create browser sessions from the wrapper, you also need to make sure that your desired browser is installed, together with a corresponding web driver. At present only Chrome (or Chromium) can be used for headless sessions.

CARTA version compatibility
----------------------------

Every session creation method checks that the CARTA version is compatible
with the minimum version supported by the installed ``carta-python`` wrapper.
The wrapper's minimum is maintained by the package and is not set by the
script. Version mismatches raise an exception by default. Use
``version_mismatch_action=VersionMismatchAction.WARN`` to continue with a
warning and suggested actions instead:

.. code-block:: python

    from carta import Session, VersionMismatchAction

    session = Session.interact(
        "http://HOSTNAME:PORT?token=SECURITY_TOKEN",
        123456,
        version_mismatch_action=VersionMismatchAction.WARN,
    )

When a script needs a specific ``carta-python`` version, pin that dependency
in the script's ``uv`` metadata rather than passing a CARTA version to the
session API.

If session creation fails during startup validation, check that the frontend
URL is reachable, the session ID is correct, the token is valid, and the
backend was started with ``--enable_scripting``.

The version recorded at startup is also used when a frontend action fails:

* If CARTA is older than the supported minimum (possible only with
  ``VersionMismatchAction.WARN``), every
  :obj:`carta.util.CartaActionFailed` message suggests upgrading CARTA,
  because any failure may come from the unsupported version.
* If the version is supported and the frontend reports a missing action,
  target or response path, the message suggests how to resolve an API
  mismatch, such as upgrading ``carta-python`` or updating hard-coded
  ``call_action()`` paths. Other failures on a supported version, such as a
  missing file, are reported unchanged.

.. _controller-login:

Logging in to a CARTA controller
--------------------------------

If you use CARTA through a controller (a multi-user server where you sign in on a web page), log in once with carta-python. It stores your login, and sessions use it when you do not give a token.

On your own computer, run this in a shell or in a Python session or Jupyter notebook. It needs Chrome and the browser dependencies (``carta-python[browser]``). On macOS and Linux, the browser dependencies are needed only to find or download Chrome when it is not in its usual place:

.. tabs::

    .. tab:: Shell

        .. code-block:: shell

            carta-python auth login https://carta.example.org/

    .. tab:: Python

        .. code-block:: python

            import carta.auth

            carta.auth.login("https://carta.example.org/")

Chrome opens the controller with a separate profile, which carta-python keeps in its configuration directory. It is started as an ordinary browser, not under automation, because Google and other identity providers refuse to sign in in a browser which a program controls. Sign in as you usually do, with a username and password, Google or your institution's single sign-on. carta-python asks Chrome for its cookies through Chrome's DevTools protocol, and Chrome closes by itself as soon as you are logged in, usually when you see CARTA. No key press is needed. You can also quit Chrome yourself once you see CARTA (on macOS with Chrome ▸ Quit, because closing the window leaves Chrome running); if you quit it before you have signed in, nothing is stored. On macOS and Linux this connection is a pipe which only carta-python holds; on Windows, Chrome accepts it on a port of ``127.0.0.1`` until the login ends.

The profile keeps your sign-in with Google or your single sign-on provider, so the next time you log in you only have to choose your account. The controller login itself is removed from the profile and kept only in the store described below. On macOS and Windows, Chrome encrypts the cookies in the profile with a key which the system keeps for Chrome (in the Keychain on macOS). On Linux, and on macOS when ``HOME`` is set to another directory, Chrome uses a fixed key, so the sign-in in the profile is protected only by the permissions of your configuration directory, even if the ``keyring`` package is installed. On a shared computer, or if you do not want it kept on disk, use ``carta-python auth login --temporary-profile URL`` (``temporary_profile=True`` in Python), which deletes the profile afterwards, or delete the kept profile with ``carta-python auth clear-browser`` (:obj:`carta.auth.clear_browser_profile`).

If Chrome is not installed, Selenium Manager downloads Chrome for Testing into ``~/.cache/selenium`` and the login uses it; signing in with Google works there too. Use ``--browser-path`` (``browser_path`` in Python) to choose another Chrome or Chromium. The login does not use chromedriver, so it also works where Selenium Manager and chromedriver cannot run, for example on Windows with Smart App Control, as long as Chrome is installed in the usual place or given with ``--browser-path``. :obj:`carta.session.Session.create` still needs chromedriver; on such a computer, install chromedriver yourself and give its path with ``driver_path`` (see :obj:`carta.browser.Chrome`).

Every login method of the controller works except an external login service, where another server handles logins for the controller; carta-python reports this before Chrome opens.

The login is stored in the system keyring if the optional ``keyring`` package is installed (``pip install "carta-python[keyring]"``) and a keyring is available, and otherwise in a file in your user configuration directory which only your account can read. carta-python exchanges it for short-lived access tokens and renews them automatically. You have to log in again when the controller ends the login. How long a login lasts depends on the controller and its login method: with a username and password or Google, it usually lasts a fixed time from when you signed in, such as a week; with single sign-on (OIDC), it can end after a period without use, often less than an hour, unless a script keeps using it. With OIDC, each renewal extends the login, so the expiry time that ``carta-python auth status`` shows moves forward while you use it.

.. warning::

   The stored login gives a script the same access as your controller login. Treat it like a password.

To see or remove stored logins:

.. code-block:: shell

    carta-python auth status
    carta-python auth logout https://carta.example.org/

The same is available as :obj:`carta.auth.status` and :obj:`carta.auth.logout`. Logging out removes the stored login only; to also forget your Google or single sign-on sign-in on this computer, run ``carta-python auth clear-browser``. If the ``carta-python`` command is not on your ``PATH``, use ``python -m carta`` instead, for example ``python -m carta auth status``.

Computers without a display
^^^^^^^^^^^^^^^^^^^^^^^^^^^

``carta.auth.login`` needs a display to show Chrome, so log in on the computer where you use CARTA, which is usually your own computer. Where Python runs without a display, such as on JupyterHub, a cluster or in an SSH session, ``carta.auth.login`` raises :obj:`carta.util.CartaLoginFailed`. If the controller uses local (PAM or LDAP) authentication, you can log in there with a username and password instead; a login with Google or another single sign-on provider needs a display. You are asked for the password:

.. code-block:: python

    import carta.auth

    carta.auth.login_with_password("https://carta.example.org/", "USERNAME")

On the command line this is ``carta-python auth login https://carta.example.org/ --password``.

Connecting to an existing interactive session
---------------------------------------------

Use the ``attach`` method to control a CARTA window which is open on the same computer, in the desktop app or in your browser. You do not need an address, a token or a session ID:

.. code-block:: python

    from carta import Session

    session = Session.attach()

If several windows are open, ``attach`` raises an error which lists them. You can also list them yourself, and choose one by its session ID:

.. code-block:: python

    for window in Session.list_local_sessions():
        print(window.session_id, window.images, window.opened, window.status)

    session = Session.attach(123456)

CARTA must allow scripts: if you start it from the command line, use the option ``--enable-scripting``. If you also use ``--settings-folder``, give the same folder as ``settings_folder``. Closing the session object leaves the window open.

``attach`` does not find a CARTA controller or a CARTA on another computer. Use the ``interact`` method for them:

.. tabs::

    .. tab:: Direct backend access

        .. code-block:: python

            from carta import Session, BackendToken

            session = Session.interact("FRONTEND URL", 123456, BackendToken("SECURITY TOKEN"))

        If you have launched a backend directly, the frontend URL and security token must match your running backend process. You have the option of using an environment variable, ``CARTA_AUTH_TOKEN``, to run CARTA with a fixed security token. Otherwise, a randomly generated token will be printed by the backend when it starts. If you include the security token in the URL, you may omit the security token parameter (it will be parsed from the URL automatically):

        .. code-block:: python

            session = Session.interact("http://HOSTNAME:PORT?token=SECURITY_TOKEN", 123456)

        The second parameter is the session ID, which must match the running frontend session. The easiest way is ``File > Server > Copy Python connection`` in the CARTA window, which copies this code with the URL and the session ID. Anyone who has this text can control the session.

    .. tab:: Controller access

        First :ref:`log in to the controller <controller-login>`. Then you do not need a token:

        .. code-block:: python

            from carta import Session

            session = Session.interact("https://carta.example.org/", 123456)

        The second parameter is the session ID, which must match the running frontend session: it's visible when you hover over the status indicator at the top right of the CARTA window in your browser. You can copy it by navigating to ``File > Server > Copy session ID to clipboard``.

If a program starts the script, such as a job system or an agent, it can give the connection in environment variables:

.. code-block:: shell

    export CARTA_PYTHON_URL="http://HOSTNAME:PORT"
    export CARTA_PYTHON_SESSION_ID=123456
    export CARTA_PYTHON_TOKEN="SECURITY_TOKEN"

.. code-block:: python

    session = Session.from_env()

Leave out ``CARTA_PYTHON_TOKEN`` for a controller. Every program which the script starts gets the same environment, and so also the token.

Creating a new interactive session
----------------------------------

.. tabs::

    .. tab:: Direct backend access

        Use the ``start_and_interact`` method if you want to start the backend process from an interactive Python session and connect to the default CARTA session which is automatically opened in your browser on startup.

        This method parses the frontend URL and the session ID from the output of the backend process.

        The wrapper can start the backend process on your local computer, or on a remote host if your Unix user has the appropriate permissions to ssh to the remote host without entering a password.

        .. code-block:: python

            from carta import Session

            # New session, start local backend
            session = Session.start_and_interact()

            # New session, start remote backend
            session = Session.start_and_interact(remote_host="REMOTE HOSTNAME OR IP")

        For local macOS launches with the default ``executable_path="carta"``,
        the wrapper uses the CARTA desktop app at
        ``/Applications/CARTA.app/Contents/MacOS/CARTA`` if it is installed,
        and otherwise a ``carta`` executable on ``PATH``. Shell aliases are not
        used. For a custom app name or location, specify its executable
        explicitly:

        .. code-block:: python

            session = Session.start_and_interact(
                executable_path="/Applications/CARTA-6.1.app/Contents/MacOS/CARTA"
            )

        Pass extra backend options with ``params``. See
        :obj:`carta.backend.Backend` for how the executable is found.

        ``start_and_interact`` returns once connected, without waiting for
        the CARTA window to close.
        To start CARTA and then continue at a Python prompt, save the
        following as ``start_carta.py``:

        .. code-block:: python

            from carta import Session

            session = Session.start_and_interact()
            # Open an image here with session.open_image(...), if needed.

        Run it with ``python -i start_carta.py``. Keep ``session`` at module
        scope so it remains available at the prompt, and call
        ``session.close()`` when finished. The session stops the backend it
        started when cleaned up, including when a normal script finishes.

    .. tab:: Controller access

        It isn't possible to create a new CARTA session automatically in your default browser using a controller instance. However, after you have :ref:`logged in to the controller <controller-login>`, you can adapt the instructions below for `creating a new non-interactive session`_ in a browser controlled by the wrapper, and use a custom browser which isn't headless. For example, you can disable the headless option in the built-in Chrome browser configuration with a parameter:

        .. code-block:: python

            from carta import Session, Chrome

            session = Session.create(Chrome(headless=False), "https://carta.example.org/")

        You can also create a custom :obj:`carta.browser.Browser` object with any appropriate browser executable and driver and any commandline parameters.


Creating a new non-interactive session
--------------------------------------

Use the ``create`` method if you want to write a non-interactive script which starts a new session in a headless browser, performs a series of actions, and saves output, with no input from you. The wrapper automatically parses the session ID from the frontend.

.. tabs::

    .. tab:: Direct backend access

        If you want to connect to an existing backend process, you must provide the frontend URL and the security token. You may omit the token if it is included in the URL.
    
        The ``start_and_create`` method additionally starts a backend process first and parses the frontend URL from the backend output. It can start the backend process on a remote host if your Unix user has the appropriate permissions to ssh to the remote host without entering a password.

        .. code-block:: python

            from carta import Session, Chrome, BackendToken

            # New session, connect to an existing backend
            session = Session.create(Chrome(), "FRONTEND URL", BackendToken("SECURITY TOKEN"))

            # New session, start local backend
            session = Session.start_and_create(Chrome())

            # New session, start remote backend
            session = Session.start_and_create(Chrome(), remote_host="REMOTE HOSTNAME OR IP")

    .. tab:: Controller access

        First :ref:`log in to the controller <controller-login>`. Then you do not need a token:

        .. code-block:: python

            from carta import Session, Chrome

            # New session, connect to an existing controller
            session = Session.create(Chrome(), "https://carta.example.org/")

These commands are further customisable with optional parameters. See :doc:`the API reference <carta>` for more information.

Opening and appending images
----------------------------

Helper methods on the session object open images in the frontend and return image objects which you can use to interact with individual images.

.. code-block:: python

    # Open or append images
    img0 = session.open_image("data/hdf5/first_file.hdf5")
    img1 = session.open_image("data/fits/second_file.fits", append=True)
    img2 = session.open_image("data/fits/third_file.fits", append=True)

    # Open multiple images in one call, closing the images above
    img0, img1, img2 = session.open_images(
        [
            "data/hdf5/first_file.hdf5",
            "data/fits/second_file.fits",
            "data/fits/third_file.fits",
        ],
        append=False,
    )

Without ``append=True``, opening an image closes the images which are already open. In a session attached to your own browser or the desktop app (``Session.attach``, ``Session.interact`` or ``Session.start_and_interact``), the images may be ones you opened yourself, so ``append`` must be given when images are open: ``append=True`` adds the new image and ``append=False`` closes the others. Otherwise the method raises :obj:`carta.util.CartaValidationFailed`.

Inspecting the list of open images
----------------------------------

The session's views are heterogeneous: they may contain both ordinary images (:obj:`carta.image.Image`) and color blending images (:obj:`carta.color_blending.ColorBlending`). Their order matches the views panel shown in the frontend, as illustrated below.

.. figure:: images/image_list.jpg
   :alt: CARTA frontend views panel showing images and a color blending entry.
   :align: center

   The frontend views panel. Each row corresponds to an item returned by :obj:`carta.session.Session.views`, and its position in the list is the item's ``view_index``.

Use :meth:`carta.session.Session.images` and
:meth:`carta.session.Session.color_blendings` to retrieve the two concrete
view types directly, optionally filtering by their stable IDs.

.. code-block:: python

    # All open views, in display order
    items = session.views()

    # Select views by their current indices, preserving the requested order
    selected = session.views(view_indices=[1, 0])

    # Get images or color blending images directly
    images = session.images()
    color_blendings = session.color_blendings()

    # Every view exposes its current view index
    print(img0.view_index)

    # Retrieve a specific view by view index
    img = session.view_by_id(view_index=0)
    cb = session.view_by_id(view_index=1)

    # Filter by stable IDs when needed
    images = session.images(image_ids=[img0.image_id, img1.image_id])
    color_blendings = session.color_blendings(
        color_blending_ids=[cb.color_blending_id]
    )

Changing image properties
-------------------------

Properties specific to individual images can be accessed through image objects:

.. code-block:: python

    import numpy as np
    from carta.constants import Colormap, ColormapSet, Scaling, Polarization

    # change the channel and polarization
    img.set_channel(10)
    img.set_polarization(Polarization.Q)

    # or select the channel nearest to a velocity or a frequency
    img.set_channel(velocity="5 km/s")
    img.set_channel(frequency="230.538 GHz")
    axis = img.spectral_axis  # the value of each channel, and its unit
    # various commands for handling spatial and spectral matching are also available

    # pan and zoom
    y, x = img.shape[-2:]
    img.set_center(x/2, y/2)
    img.set_zoom_level(4)

    # label the axes with offsets from a source position
    img.set_offset_coordinates(True, "16h00m00s", "-30d00m00s")

    # show a scale bar, with a round length which follows the zoom level or with a given one
    img.add_scale_bar()
    img.add_scale_bar("100 au", distance="101 pc", corner="top-right")

    # change colormap
    img.raster.set_colormap(Colormap.VIRIDIS)
    # more advanced options
    img.raster.set_colormap(Colormap.VIRIDIS, invert=True)
    img.raster.set_scaling(Scaling.LOG, alpha=100)
    img.raster.set_clip(min=-0.5, max=30)
    # or use only the pixels of a region, such as one with faint emission
    img.raster.set_clip(rank=99.9, region=img.regions.add_rectangle((x/2, y/2), (50, 50)))

    # add contours
    levels = np.arange(5, 5 * 5, 4)
    img.contours.configure(levels)
    img.contours.apply()
    # use a constant colour
    img.contours.set_color("red")
    # or use a colourmap
    img.contours.set_colormap(Colormap.REDS)

``apply`` waits until everything is drawn, and returns the number of vertices of each level, which is 0 for a level which no pixel reaches. ``plot`` sets the levels and the style and applies them in one step. ``image.vectors`` draws the vector overlay in the same way:

.. code-block:: python

    vertices = img.contours.plot(levels=[3, 5, 10], color="white", timeout=60)
    print([level for level, count in vertices.items() if count == 0])

    # polarization vectors, for an image with Stokes Q and U
    img.vectors.plot(pixel_averaging=4, threshold=0.5, color="red")

    # do other work while the contours of a large image are drawn
    job = img.contours.plot(levels=[3, 5, 10], wait=False)
    print(job.progress)
    job.wait()

Masking pixels by their value
-----------------------------

:obj:`carta.image.Image.set_mask` masks the pixels outside or inside a range of values. A masked pixel counts as NaN in the image and in everything which is calculated from it afterwards, such as statistics, spectra and moment images. The file does not change.

.. code-block:: python

    # keep only the pixels from 3 mJy/beam up
    img.set_mask(0.003)

    # keep the pixels from 0.5 to 2, also those of exactly 0.5 and 2
    img.set_mask(0.5, 2)

    # mask these pixels instead, also those of exactly 0.5 and 2
    img.set_mask(0.5, 2, hide="inside")

    # mask another polarization than the shown one
    img.set_mask(-0.005, 0.005, hide="inside", polarization=Polarization.V)

    img.masks         # the masks of all polarizations
    img.clear_mask()  # removes the mask of the current polarization

    # moment images made now use the mask; a saved file has NaN for the masked pixels
    img.save("masked.fits")
    img.save("all_pixels.fits", ignore_mask=True)

Both limits belong to the range, and a limit which is left out is no limit. The limits are compared with the pixels with all digits which the file has, not with the rounded numbers on the screen. For an image with 32-bit pixels, they are first rounded to 32 bits, so that the limit 0.3 includes the pixels which the file stores as 0.3.

Images with a time axis, or with axes in another order
-------------------------------------------------------

CARTA shows two axes of an image and steps through a third one, the channels. An image file can have more axes, such as time. The image then shows one place on each of them, the first one at the beginning.

.. code-block:: python

    img = session.open_image("data/fits/time_cube.fits")
    img.axes          # the name, length and use of each axis

    # show another time
    img.set_axis_index("time", 3)
    img.set_axis_index("time", time="2026-11-09T11:58")
    img.times()       # the times of the axis, in UTC

    # save only some of the times, or only the one which is shown
    img.save("first_five.fits", axis_ranges={"time": (0, 4)})
    img.save("now.fits", axis_ranges={"time": "current"})

Everything which is calculated afterwards is of the new time. The results say which one it was, for example ``img.statistics().axis_indices``.

The axes can also be used in another way when the image is opened. :obj:`carta.session.Session.file_axes` lists the axes of a file without opening it.

.. code-block:: python

    session.file_axes("data/fits/time_cube.fits")

    # step through the times: the spectral profile is now a light curve
    img = session.open_image("data/fits/time_cube.fits", axes={"channel": "time"})
    light_curve = img.spectral_profile(region)

    # frequency against time, at one pixel of the sky
    img = session.open_image(
        "data/fits/time_cube.fits",
        axes={"x": "frequency", "y": "time"},
        axis_indices={"ra": 256, "dec": 256},
    )

Changing session properties
---------------------------

Properties which affect the whole session can be set through the session object:

.. code-block:: python

    from carta.constants import CoordinateSystem, PaletteColor

    # set the size of the image view, then change some WCS overlay properties
    session.set_view_size(1000, 1000)
    session.wcs.global_.set_coordinate_system(CoordinateSystem.FK5)
    session.wcs.global_.set_color(PaletteColor.RED)
    session.wcs.ticks.set_color(PaletteColor.VIOLET)
    session.wcs.title.show()

Reading the current state
-------------------------

Each setter has a matching property, so a script can check what it set. A
property returns the value in effect, which can differ from the value that
was set, for example when the frontend could not match an image to the
spatial reference:

.. code-block:: python

    img.set_spatial_matching(True)
    print(img.spatial_matching)
    print(img.raster.colormap, img.raster.clip)
    print(img.contours.applied, img.contours.levels)

``describe()`` returns the state of an image, a color blending or the
session as one dictionary of plain JSON values, read in a few requests. The
keys are the names of the properties, and an enum member is given by its
name, such as ``"LOG"`` for ``Scaling.LOG``. A few large or repeated values,
such as the header, are left out; the docstrings list them:

.. code-block:: python

    import json

    state = img.describe()
    print(state["zoom_level"], state["raster"]["scaling"])

    # a summary of the session, or every image and color blending in full
    print(json.dumps(session.describe(), indent=2))
    details = session.describe(details=True)

Making color blended image
--------------------------

The session object provides two convenience methods which create a color blending image and apply a sensible default colormap set (``RGB`` for three layers or fewer, ``RAINBOW`` for more):

.. code-block:: python

    files = [
        "data/hdf5/first_file.hdf5",
        "data/fits/second_file.fits",
        "data/fits/third_file.fits",
    ]

    # Open the files and combine them into a new color blending image.
    # append=False closes any currently open images first. The first
    # opened image becomes the spatial reference, and the remaining
    # opened images are spatially matched to it.
    cb = session.open_as_color_blending(files, append=False)

    # Create a new color blending from the current spatial reference
    # and its currently spatially matched images.
    # Set the desired base image as the current spatial reference and
    # enable spatial matching for the other layers first.
    session.clear_spatial_reference()
    img0.make_spatial_reference()
    img1.set_spatial_matching(True)
    img2.set_spatial_matching(True)
    cb = session.create_color_blending()

    # Or select already-open images directly in the requested layer order.
    cb = session.create_color_blending(
        images=[img0, img1, img2]
    )

.. note::
    ``session.open_as_color_blending(files)`` follows the same ``append``
    rule as ``session.open_image``: with ``append=False`` it closes any
    currently open images before opening ``files``, and with ``append=True``
    it keeps them. Only the new images are combined. It makes the first
    opened image the spatial reference and spatially matches the remaining
    opened images to it before creating the color blending.

Manipulate properties of the color blending object and the underlying layers:

.. code-block:: python

    # Get layer objects
    layer1, layer2, layer3 = cb.layers()

    # Set colormap for the images in individual layers
    layer1.set_colormap(Colormap.REDS)
    layer2.set_colormap(Colormap.GREENS)
    layer3.set_colormap(Colormap.BLUES)

    # Inspect the colormap, inversion, and alpha of an individual layer
    print(layer1.colormap, layer1.colormap_inverted, layer1.alpha)

    # Or apply an existing colormap set
    cb.set_colormap_set(ColormapSet.RGB)

    # Print the current alpha values of all layers
    print(cb.alphas)

    # Set alpha for individual layers
    layer1.set_alpha(0.7)
    layer2.set_alpha(0.8)
    layer3.set_alpha(0.9)

    # Or set alpha for all layers at once
    cb.set_alphas([0.7, 0.8, 0.9])

    # Replace the image in a layer
    # For layer1, this also makes the new image the spatial reference.
    # layer1.set_image(new_image)

    # Remove the last layer (index = 2)
    cb.delete_layer(2)

    # Add the removed image back as a new layer
    # The layer to be added cannot be one of the current layers
    cb.add_layer(img2)

    # Layer objects can delete themselves from the color blending
    layer1, layer2, layer3 = cb.layers()
    layer3.delete()

    # Deleting the base layer promotes the next layer to the spatial
    # reference. The old base remains spatially matched but is removed
    # from the color blending layers.
    layer1.delete()

    # Append the old base as a new color blending layer if desired.
    cb.add_layer(img0)

    # Set center
    cb.set_center(100, 100)

    # Set zoom level
    cb.set_zoom_level(2)

    # Get the current view index of the color blending image
    print(cb.view_index)

    # Set the color blending object as the active view
    cb.make_active()

    # Set contour visibility
    # This will hide the contours (if any)
    cb.set_contour_visible(False)

    # Close the color blending object
    cb.close()

.. note::
    Layer indices are zero-based and refer to the current layer list. The
    base layer (index = 0) can be deleted: if other layers remain, the next
    layer becomes the new spatial reference; if it is the only layer, the
    color blending object is closed. The old base remains spatially matched
    to the new reference but is no longer part of the color blending until it
    is appended as a new color blending layer with
    :meth:`carta.color_blending.ColorBlending.add_layer`.

    An image can be replaced through :meth:`carta.color_blending.Layer.set_image`.
    Replacing the base layer first enables spatial matching for the new image
    and then makes it the spatial reference.

Making a channel map
--------------------

The channel map shows channels of the first visible image in a grid. ``session.channel_map`` sets the first channel, the step between the channels, the size of the grid and the labels of the channels, and ``session.export_png`` saves the whole grid:

.. code-block:: python

    from carta.constants import PaletteColor

    img = session.open_image("data/fits/cube.fits")
    cm = session.channel_map
    cm.enable()
    cm.set_grid(columns=4, rows=3)
    # start at a channel index, or at the channel nearest to a velocity or frequency
    cm.set_start_channel(velocity="-2 km/s")
    cm.set_channel_step(2)  # show every second channel; the animator has its own step
    print(cm.channels)  # the channels which are shown

    # label each channel with its velocity, in white
    cm.set_labels(velocity=True)
    cm.set_label_color(PaletteColor.WHITE)
    cm.set_label_font_size(16)

    session.export_png("channel_map.png")
    cm.disable()

Playing an animation
--------------------

``session.animator`` plays the channels, the polarizations or another axis of the active image, such as time, or the open images. :obj:`carta.animator.Animator.play` plays the range once and waits for its end, and :obj:`carta.animator.Animator.start` goes on until something stops it:

.. code-block:: python

    cube.make_active()
    session.animator.play(channels=(10, 40), frame_rate=10)
    session.export_png("last_channel.png")  # the image stays at channel 40

    session.animator.start("polarization", play_mode="bouncing")  # for an audience
    print(session.animator.state.polarization)
    session.animator.stop()

    session.animator.play("energy")  # an axis with a slider, by its name in image.axes

    # images of one field at different times, and a cube with a time axis: each time is one step
    session.set_time_series([first, second, time_cube])
    for step in session.time_series_steps:
        print(step.image.file_name, step.index, step.time)
    session.animator.play("time series")
    session.set_time_series([])  # end the time series

Contours, vector overlays, moment and PV images and workspaces are refused while an animation plays, so stop it first, also before an export. :obj:`carta.animator.Animator` lists what works. To save a file for each channel instead, use :obj:`carta.image.Image.export_channels`.

Statistics, spectra and histograms
----------------------------------

``image.statistics`` returns the statistics of a region, or of the whole image, and ``image.spectral_profile`` the spectral profile. ``image.spatial_profile`` returns the values along a line or polyline region, and ``image.histogram`` the histogram of the pixel values of a region or of the whole image. They use the channel and the polarization which the image shows, or those which you give. CARTA computes them in the backend; no widget needs to be open, and the image does not move to another channel. These methods wait for the result by default; with ``wait=False`` they return a job (see :obj:`carta.jobs.Job`).

.. code-block:: python

    from carta.constants import Polarization, SpectralType, SpectralUnit, Statistic

    cube = session.open_image("data/fits/cube.fits")

    # the noise in a region without emission, for contours at 3, 5 and 10 sigma
    noise = cube.regions.add_rectangle((20, 20), (30, 30))
    rms = noise.statistics()[Statistic.RMS]
    cube.contours.configure(levels=[3 * rms, 5 * rms, 10 * rms])
    cube.contours.apply()

    # the integrated spectrum of the source, in velocity
    cube.set_spectral_coordinate(SpectralType.VRAD, SpectralUnit.KMS)
    source = cube.regions.add_ellipse((128, 128), (20, 20))
    spectrum = source.spectral_profile(Statistic.SUM)
    print(spectrum.x_unit, spectrum.y_unit)
    table = spectrum.to_astropy()  # an astropy QTable with channel, x and y

    # a cut through the source, and the histogram of the whole image
    cut = cube.regions.add_line((100, 128), (156, 128)).spatial_profile()
    print(cut.x_unit, cut.y)  # offsets from the centre of the line, from its end (negative) to its start
    histogram = cube.histogram(bins=100)
    print(histogram.bin_centers, histogram.counts)

    # another channel, with the median and the quartiles
    stats = cube.statistics(channel=20, quantiles=True)
    print(stats[Statistic.MEDIAN])

    # another polarization than the image shows, also a computed one
    polarized = session.open_image("data/fits/iquv.fits", append=True)
    print(polarized.statistics(polarization=Polarization.PLINEAR)[Statistic.MAX])

    # one pixel
    print(cube.pixel_value(128, 128).value)

The rms of the whole image includes the emission, so measure the noise in a region without emission. ``image.pixel_value`` sends one request for each pixel, so it is meant for a few pixels; read the file with astropy for more. The statistics do not include the positions of the minimum and maximum, which the GUI shows.

Photometry
----------

``region.photometry`` measures the brightness of the source in a region. You choose the method:

* ``"point source"`` is for a source which is not larger than the beam. It fits the brightness of a source with the shape of the beam of each image, at one position in the region, and gives errors.
* ``"aperture"`` is the sum in the region, for an extended source or for an image without a beam. It takes out the background, which is a ring around the region by default if an image has no beam, and gives errors. *background* can also be another region, or 0, and *gain* adds the noise of the photons.
* ``"mean"`` and ``"maximum"`` are those of the pixels in the region. They give no errors.

One image gives one value:

.. code-block:: python

    source = img.regions.add_ellipse(("17:45:40.0", "-29:00:28"), ('1"', '1"'))
    phot = source.photometry(method="point source")
    print(phot[0].value, phot[0].error, phot.unit)

    # a star in an image of a camera, with a sky around it
    phot = source.photometry(method="aperture", background="ring", ring=(2, 3), gain=6.2)

    # what can make the result misleading, such as an aperture outside of the image
    for note in phot.notes:
        print(note)

    # show it to the user in the photometry widget
    phot.show()

The images of a time series, or a cube with a time axis, give a value for each time: a light curve. The region has the same place on the sky in each image.

.. code-block:: python

    session.set_time_series([first, second, time_cube])
    source = first.regions.add_ellipse(("17:45:40.0", "-29:00:28"), ('1"', '1"'))
    curve = source.photometry(method="point source")

    import matplotlib.pyplot as plt
    plt.errorbar(curve.times, curve.values, curve.uncertainties, fmt="o")
    plt.ylabel(f"Flux density ({curve.unit})")

    # images which are not the time series
    curve = source.photometry(method="aperture", images=[first, second])

    # where each point comes from, and why it has no value
    for point in curve:
        print(point.time, point.value, point.error, point.file_name, point.index, point.problem)

    # an astropy table with units and times
    curve.to_astropy().write("photometry.ecsv")

A faint source can have a value below 0, because of the noise; keep such values for averages and fits. The errors are from the noise in each image, and do not include the uncertainty of the flux calibration. All points have the polarization which the image of the region shows, or the one which you give. ``curve.show_light_curve()`` shows the user how the brightness changes in a light curve widget, if the images are the time series.

PV previews
-----------

``image.pv.preview`` shows a PV preview along a line or polyline, as the Preview button of the PV generator does: a fast PV image in a floating viewer, which follows the line when it moves. Use it to choose a cut, then make the PV image with ``image.pv.generate``.

.. code-block:: python

    line = cube.regions.add_line((100, 128), (156, 128))
    with cube.pv.preview(line, xy_rebin=2) as preview:  # stopped when the block ends
        print(preview.size)
        count = preview.update_count
        line.set_endpoints(end=(156, 140))
        preview.wait_for_update(timeout=30, after=count)  # until a new preview image is shown
        session.screenshot("preview.png", whole_window=True)  # the viewer is a floating window
    pv = cube.pv.generate(line)

With ``after``, ``wait_for_update`` waits until a new image comes, so give it a ``timeout``: a move to a line outside the image gives no new image.

Smoothing and fitting spectra
-----------------------------

A spectral profile can be smoothed and fitted with the code of the spectral profiler, so the results are the same as in the GUI. :obj:`carta.results.SpectralProfile.fit` fits Gaussian or Lorentzian components and a continuum; without initial values it detects the components, as the Auto detect button does:

.. code-block:: python

    from carta import Line

    spectrum = source.spectral_profile()  # in the spectral coordinate which the image shows, such as km/s
    smoothed = spectrum.smooth("hanning", width=5)
    fit = smoothed.fit(continuum="constant")
    for line in fit:
        print(line.center, line.fwhm, line.integral, line.integral_error, fit.units["integral"])
    print(fit.log)

    # two lines with initial values, the center of the first fixed
    fit = spectrum.fit([Line(5.2, 0.4, 2, fixed={"center"}), Line(8, 0.1, 3)], x_range=(0, 15))

:obj:`carta.session.Session.smooth_profile` and :obj:`carta.session.Session.fit_profile` work on any x and y values.

A fit is not shown in the CARTA window unless you ask for it. ``show`` opens a spectral profiler with the profile, and draws the fit in it as if the user had made it there:

.. code-block:: python

    fit = spectrum.fit()
    spectrum.show(fit)

Fitting Gaussians
-----------------

:obj:`carta.image.Image.fit_gaussians` fits 2D Gaussians to an image, or to a closed region of it, as the Image Fitting dialog of the GUI does. The backend chooses the initial values for a number of components; :obj:`carta.fitting.Gaussian` gives them yourself, and can keep parameters fixed. ``fit.initial_values`` has the initial values which were used:

.. code-block:: python

    from carta.constants import Statistic
    from carta import Gaussian

    image = session.open_image("data/fits/continuum.fits")
    fit = image.fit_gaussians(2, residual_image=True)
    for source in fit:
        print(source.center_world, source.fwhm_arcsec, source.integrated_flux, source.errors.integrated_flux)
    print(fit.residual_image.statistics()[Statistic.RMS])

    # initial values in pixels, with the size of the first component fixed
    box = image.regions.add_rectangle((128, 128), (60, 60))
    fit = box.fit_gaussians([
        Gaussian((120, 130), 0.5, (8, 6), "30deg", fixed={"fwhm"}),
        Gaussian((140, 125), 0.2, (5, 5)),
    ], fit_offset=True)

The centers and sizes are in pixels, and also in world coordinates and arcsec if the image has celestial coordinates. The integrated flux, for images in Jy/beam or Jy/pixel, is in ``fit.flux_unit``. The model and residual images are opened in the session, but do not become the active image.

``show`` draws the fitted components on the image, as ellipses with the size of the FWHM. They are annotations which you can change:

.. code-block:: python

    for ellipse in fit.show("Source"):
        ellipse.set_color("lime")

Searching for spectral lines
----------------------------

:obj:`carta.session.Session.search_lines` searches Splatalogue for the lines in a range of rest frequencies, as the Spectral Line Query widget does, and :obj:`carta.image.Image.search_lines` searches the frequency range of a cube. The browser which runs CARTA sends the query, so it must be able to reach Splatalogue.

.. code-block:: python

    lines = cube.search_lines(intensity_limit=-5)  # the channels of the cube, CDMS/JPL intensity above 10^-5
    for line in lines:
        print(line["species"], line["restFrequency"] or line["measuredFrequency"], line["resolvedQNs"])
    table = lines.to_astropy()  # an astropy QTable, with the frequencies in Hz

    # a range in rest frequencies, for a source at a radio velocity of 30 km/s
    shift = 1 - 30e3 / 299792458.0
    lines = session.search_lines((230.4e9 / shift, 230.6e9 / shift), max_rows=100)

The default range of an image is the frequencies of its channels, without a correction for the velocity of the source. Some lines, such as CO 2-1, have only a measured frequency.

Catalog overlays
----------------

``image.catalogs.load`` loads a VOTable or FITS table catalog onto an image, and :obj:`carta.catalog.Catalog.plot` draws its rows as markers, as the Plot button of the catalog widget does. No catalog widget is opened.

.. code-block:: python

    catalog = image.catalogs.load("catalogs/2mass.vot")
    print([column.name for column in catalog.columns])
    catalog.plot("RAJ2000", "DEJ2000", filters={"Jmag": "<12"})  # the filter syntax of the catalog widget
    print(catalog.num_drawn)
    catalog.set_style(color="yellow", shape="cross", size=12, thickness=2)
    catalog.set_style(size=5, size_unit="arcsec")  # a fixed size on the sky
    catalog.set_style(size_column="Jmag")  # sizes scaled from a column
    session.export_png("sources.png")
    catalog.close()  # also removes its markers

A filter of a number can be ``"<12"``, ``">=3"``, ``"==2"`` or ``"!=2"``, or a range. Two dots leave out both ends of the range, and three dots include them: ``"11..13"`` is more than 11 and less than 13, and ``"11...13"`` is from 11 to 13. A filter of a text column is a text which the values contain.

Without columns, ``catalog.plot()`` uses the position columns which CARTA chooses from their names and units. If it cannot choose, the error lists the columns.

``image.catalogs.add`` makes a catalog from a table in Python: a dictionary of columns, an astropy table, a pandas data frame or a numpy structured array. No file is needed, and a workspace saves the rows. The user can then filter, sort and select the rows, and make plots of them. The rows do not need to have positions.

.. code-block:: python

    table = image.catalogs.add(
        {"ID": [7, 8, 9], "RA": [275.21, 275.19, 275.2], "DEC": [-16.18, -16.17, -16.16], "Flux": [1.2, 0.4, 3.1]},
        "My sources",
        units={"RA": "deg", "DEC": "deg", "Flux": "Jy"},
    )
    table.show_table()
    table.plot("RA", "DEC")  # markers on the image
    table.show_scatter_plot("RA", "Flux")
    table.show_histogram("Flux", bins=10)

A row which is selected in the table, in a plot or on the image is selected in all of them. ``select`` does it from Python, and ``read_rows`` gives the rows which the user has selected. This also works for catalogs from files and queries.

.. code-block:: python

    table.select([0, 2])
    start = session.changes().latest
    for change in session.changes(start, source="user", timeout=60):  # wait until the user does something
        if change.event == "catalogSelectionChanged":
            print(table.read_rows(selected=True, columns=["ID", "Flux"]).columns)

``save`` writes a table from Python, or the result of an online query, to a VOTable on the server, and ``to_astropy`` gives it as an astropy table.

.. code-block:: python

    table.save("results/my-sources.vot")
    table.save("results/selected.vot", "selected", overwrite=True)
    print(table.to_astropy())

``image.catalogs.query`` queries SIMBAD or VizieR for the sources in a circle, as the Online Catalog Query dialog does, and loads them as catalogs. The browser which runs CARTA sends the query to the mirror chosen in the Online Catalog Query preferences.

.. code-block:: python

    [simbad] = image.catalogs.query("simbad", object_name="M17", radius="3arcmin")
    simbad.plot("ra", "dec", filters={"otype": "*"})

    tables = session.search_vizier_tables(object_name="M17", radius="3arcmin", keywords="2MASS")
    print([(table.name, table.description) for table in tables])
    for catalog in image.catalogs.query("vizier", center=(275.2, -16.17), radius="3arcmin", tables=["II/246/out"]):
        catalog.plot("RAJ2000", "DEJ2000")

Saving image files
------------------

:obj:`carta.image.Image.save` writes an image, or a part of it, to a new file on the computer where the backend runs, like the Save dialog of the GUI. This also saves images which a script made, such as moment and PV images, so that they can be read with astropy:

.. code-block:: python

    from carta.constants import FileType, Moment

    moments = cube.moments.generate([Moment.INTEGRATED])
    moments[Moment.INTEGRATED].save("results/mom0.fits", file_type=FileType.FITS)

    # a sub-cube: some channels of a region
    box = cube.regions.add_rectangle((128, 128), (64, 64))
    cube.save("results/cutout.fits", region=box, channels=range(10, 20))

A generated image is saved as a CASA image unless *file_type* is given. An existing file is replaced only with ``overwrite=True``.

Saving or displaying an image
-----------------------------

``Session.export_png`` exports the image view, and ``Session.screenshot`` takes a picture of the CARTA window.

Without a path, :obj:`carta.session.Session.export_png` returns the data of the PNG file, which can be displayed in a Jupyter notebook:

.. code-block:: python

    from IPython.display import Image

    picture = Image(data=session.export_png(background="white"))
    display(picture)

Or an image can be saved to a PNG with :obj:`carta.session.Session.export_png`. It can set the resolution scale, the size in pixels or centimetres, and the DPI written into the file:

.. code-block:: python

    session.export_png("my_img.png", background="white")
    session.export_png("my_img.png", background="black", overwrite=True)  # an existing file is only replaced when you ask for it

    # Twice the resolution of the view
    session.export_png("my_img_2x.png", scale=2)

    # 8.5 cm wide at 300 dpi, for one journal column
    result = session.export_png("figure.png", width_cm=8.5, dpi=300, scale=2)
    print(result.width, result.height)

For a figure in a journal, :obj:`carta.wcs_overlay.SessionWCSOverlay.set_publication_style` draws the whole WCS overlay in black, and the export puts it on a white background. The style is kept when more images are opened:

.. code-block:: python

    session.wcs.set_publication_style()
    session.export_png("figure.png", background="white", width_cm=8.5, dpi=300)

    # white on black
    session.wcs.set_publication_style(PaletteColor.WHITE)
    session.export_png("figure_dark.png", background="black")

The size of the image does not depend on the computer: a headless :obj:`carta.browser.Chrome` browser has a fixed window size and a device pixel ratio of 1, and uses the light color scheme. In a session attached to your own browser, the view is not resized, so use ``scale`` instead of a size.

For a paper, a PDF or SVG file is often better than a PNG file: the axes, labels, contours, regions and catalogs are vector graphics, which stay sharp at every size. Only the image itself has pixels, which *scale* makes finer:

.. code-block:: python

    session.export_pdf("figure.pdf", background="white", scale=2)
    session.export_svg("figure.svg", background="white", scale=2)

Set the size in the document which uses the file, for example with ``\includegraphics[width=\columnwidth]{figure}`` in LaTeX. A figure with very many contours or sources makes a large file; use a PNG file for it.

To export one image per channel, for example for an animation:

.. code-block:: python

    image.export_channels("frames/channel_{channel:03d}.png", channels=range(10, 20))

The view is prepared once for all channels. Afterwards the image shows its channel again, and the view which was active before is active again.

Before an export, carta-python waits until the frontend has drawn everything in the view: the image tiles of the shown channel, contours, vector overlays, catalogs on the shown images, and the canvas itself. While the view keeps redrawing, for example during an animation, the canvas is never finished, so the export waits the whole time. If something is still not drawn after ``Session.DRAW_TIMEOUT`` seconds (60 by default), the export warns that the image may be incomplete; with ``strict=True`` it raises :obj:`carta.util.CartaTimeout` instead.

Screenshots
-----------

:obj:`carta.session.Session.screenshot` takes a picture of the image viewer, or of the whole window, as a person sees it, for example to check that the contours, the labels and the colorbar look right. It works in every kind of session. Use ``export_png`` for figures.

.. code-block:: python

    png = session.screenshot("view.png", max_width=800)
    whole = session.screenshot(whole_window=True, format="jpeg")

:obj:`carta.session.Session.show_widget` opens a widget, or brings it to the front, before a picture of the whole window. :obj:`carta.session.Session.widgets` lists the open widgets.

.. code-block:: python

    widget = session.show_widget("spatial-profiler")
    session.screenshot("window.png", whole_window=True)
    widget.close()

Workspaces
----------

A workspace keeps the images, regions, contours, overlays, layout and other settings of a session. A script can save one for a person to open in the GUI, or open one which a person saved:

.. code-block:: python

    left_out = session.save_workspace("figure 1")
    for issue in left_out:
        print(issue)  # for example an image which was made by a script and not saved to a file

    print([info.name for info in session.list_workspaces()])

    result = session.load_workspace("figure 1")  # replaces everything in the session
    for issue in result.issues:
        print(issue.outcome, issue)  # items which could not be restored, such as a missing file

    session.save_workspace("figure 1", overwrite=True)  # a stored workspace is only replaced when you ask for it
    session.delete_workspace("figure 1")

On a server with the CARTA controller, ``session.share_workspace("figure 1")`` returns a link with which other users of the server can open the stored workspace. They also need to be allowed to read the image files. CARTA cannot stop sharing a workspace, except by deleting it.

If a workspace cannot be saved, opened or deleted, the ``code`` of the :obj:`carta.util.CartaActionFailed` says why, such as ``"ERROR_NOT_FOUND"`` or ``"ERROR_NO_PERMISSION"``.

A workspace can also be kept in a file, for example to reproduce a figure from version control, or to open it on another server. This also works if the server does not accept changes to stored workspaces:

.. code-block:: python

    session.export_workspace("figure1.json")
    session.import_workspace("figure1.json")

The paths of the images are relative to the top-level folder of the backend, so the same files must be there when the workspace is opened. A workspace keeps the size of the browser window, and a headless browser may have another size, so its views can look a little different from the saved ones.

Working in the user's window
----------------------------

A script or an agent can work in a window which a person uses at the same time. The window then shows a sign at the top right, with the name which :obj:`carta.session.Session.introduce` gives, the last actions, and a button with which the user can stop the script. After that, every request raises :obj:`carta.util.CartaStoppedByUser`.

:obj:`carta.session.Session.changes` tells what changed, and whether the user or a script did it. It can also wait, for example until the user has drawn a region:

.. code-block:: python

    session.introduce("My script")
    start = session.changes().latest
    print("Please draw a region around the source.")
    for change in session.changes(start, source="user", timeout=60):
        if change.event == "regionCreated":
            region = session.view_by_id(image_id=change.image_id).regions.get(change.region_id)
            print(region.statistics())

:obj:`carta.session.Session.added` lists what scripts have added to the session, and :obj:`carta.session.Session.remove_added` removes it, but nothing which the user has changed or needs:

.. code-block:: python

    result = session.remove_added()
    for item in result.kept:
        print(item.kind, item.name, item.kept_because)

It does not put back settings, such as the channel or the colormap.

Images of sky surveys
---------------------

:obj:`carta.session.Session.open_hips_image` gets an image of a sky survey (HiPS) from the CDS and adds it to the open images, for example to draw your contours on an optical image:

.. code-block:: python

    optical = session.open_hips_image("CDS/P/DSS2/red", object_name="M 51", width=600, height=600, fov="15arcmin")
    optical = session.open_hips_image("CDS/P/DSS2/red", center=(202.47, 47.2), width=600, height=600, fov=0.25)

The backend sends the query, so it must be able to reach the internet.

Layouts, theme and preferences
------------------------------

:obj:`carta.session.Session.apply_layout` changes the widgets of the window to one of the layouts, which :obj:`carta.session.Session.layouts` lists:

.. code-block:: python

    session.apply_layout("Cube View")

The following methods change what CARTA has **stored for the user**. The change stays after the session, and the user sees it in their next session:

.. code-block:: python

    session.save_layout("My layout")
    session.set_theme("dark")
    session.preferences.set("regionLineWidth", 4)

To change a preference for one script only, use ``session_only=True``. This works for most preferences which set how new images, contours, regions and overlays look, but not for the theme:

.. code-block:: python

    session.preferences.set("contourNumLevels", 8, session_only=True)

Three preferences set how CARTA shows numbers. They change what the window shows, but not the values which carta-python returns or the files which CARTA saves:

.. code-block:: python

    session.preferences.set("numberNotation", "scientific")  # or "automatic", "decimal"
    session.preferences.set("numberDigits", 4)               # 2 to 12, or 0 for as many as a value needs
    session.preferences.set("extraCoordinateDigits", 2)      # 0 to 4 more digits of coordinates

``session.preferences.all()`` returns every preference with its value, and says which of them allow this. :obj:`carta.preferences.Preferences.reset` goes back to the defaults of CARTA. Some preferences are a permission or a consent of the user, such as running code snippets or sending usage data. A script can read them, but only the user can change them, in the Preferences dialog.

Running JavaScript
------------------

:obj:`carta.session.Session.execute_js` runs JavaScript in the CARTA window, as the Code Snippet dialog does, for a feature which carta-python does not have. The user must first enable code snippets in the preferences of CARTA. The code can use ``await``, and what it returns comes back as JSON data:

.. code-block:: python

    name = session.execute_js("return app.activeFrame.filename;")

The objects of the frontend, such as ``app``, can change in any version of CARTA, so use the methods of carta-python where there are any.

Alerts
------

CARTA reports many problems, such as a file which cannot be opened, in an alert dialog or a notification. :obj:`carta.session.Session.alerts` returns them, so that a script can check them:

.. code-block:: python

    for alert in session.alerts():
        if alert.level == "error":
            print(alert.time, alert.text)

Each call returns the alerts since the previous call. The frontend keeps this "previous call" pointer for the session, so it is shared by every script which uses the session, and ``session.alerts(after_id=...)`` moves it too. A headless browser which carta-python starts does not show alert dialogs, because nobody could close them. An alert which asks a question is then answered at once: "No" for most questions, but "Yes" for the question whether to keep waiting for a slow channel map update. In a session which a person also uses, turn the dialogs off only while the script runs:

.. code-block:: python

    with session.alerts_hidden():
        session.open_image("cube.fits", append=True)
    print(session.alerts())

Closing images
--------------

.. code-block:: python

    # Close all views open in the session
    for item in session.views():
        item.close()
    
Closing the session
-------------------

This will shut down the browser and backend if they were started by the wrapper.

.. code-block:: python

    session.close()

You can also use the session in a ``with`` statement. When the block ends, also because of an exception, ``session.close()`` is called. As above, this shuts down only the browser and backend that the wrapper started: a session from ``Session.attach`` or ``Session.interact`` is left running, and with ``Session.start_and_interact`` the CARTA tab in your browser is left without a backend.

.. code-block:: python

    with Session.start_and_create(Chrome()) as session:
        session.open_image("image.fits")
