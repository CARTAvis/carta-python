A first tour
============

This page goes from the installation to a first figure, and then shows one short example for each thing which carta-python can do. The examples use small sample files, so you can copy them as they are. They run one after another in the same Python session. The tests of carta-python run them against a real CARTA.

What you need
-------------

* CARTA 7.0 or later. The examples start it on your own computer. If you use CARTA on a server, see :ref:`controller-logins`.
* Python 3.11 or later.
* Google Chrome.

Install carta-python with the parts for a browser and for astropy:

.. code-block:: shell

    pip install "carta-python[browser,astropy]"

A version before the final release needs ``--pre``:

.. code-block:: shell

    pip install --pre "carta-python[browser,astropy]"

Save :download:`make_sample_files.py <tour/make_sample_files.py>` and make the sample files in a new folder. They need less than 4 MB:

.. code-block:: shell

    python make_sample_files.py carta-tour
    cd carta-tour

Start CARTA
-----------

Start Python or a Jupyter notebook in the folder of the sample files. This starts CARTA and opens it in a Chrome window, where you can see what each example does:

.. startup

.. code-block:: python

    import os

    from carta import Chrome, Session

    session = Session.start_and_create(Chrome(headless=False), params=[os.getcwd()])

``params=[os.getcwd()]`` tells CARTA to look for files in the present folder. If CARTA is not found, give its path, for example ``executable_path="/path/to/carta"``.

Is CARTA already open on this computer, in the desktop app or in your browser? Then connect to that window instead:

.. startup

.. code-block:: python

    session = Session.attach()

If several windows are open, the error lists them with their images and session IDs. Choose one with ``Session.attach(session_id)``. A CARTA which was started from the command line must have the option ``--enable-scripting``.

For a CARTA on another computer, the menu *File > Server > Copy Python connection* copies this line with the right values. Anyone who has it can control the session:

.. startup

.. code-block:: python

    session = Session.interact("http://HOSTNAME:3002/?token=SECURITY_TOKEN", 123456)

.. warning::

    Some examples close the images which are open. Do not run the tour in a window with your own work.

The first figure
----------------

Open a cube, make its moment 0 map (the integrated line), draw contours at multiples of the noise, and export the figure:

.. code-block:: python

    from carta.constants import Colormap, Moment, PanelMode, Statistic

    cube = session.open_image("cube.fits", append=False)
    mom0 = cube.moments.generate([Moment.INTEGRATED])[Moment.INTEGRATED]
    mom0.make_active()
    session.set_viewer_mode(PanelMode.SINGLE)  # show one image at a time
    session.set_view_size(700, 600)

    # the noise in a corner without emission
    corner = mom0.regions.add_rectangle(center=(18, 110), size=(30, 30))
    rms = corner.statistics()[Statistic.RMS]
    corner.delete()

    mom0.raster.set_colormap(Colormap.INFERNO)
    mom0.contours.plot(levels=[3 * rms, 10 * rms, 30 * rms], color="white")
    session.wcs.set_publication_style()
    session.export_png("first-figure.png", background="white", scale=2)

.. figure:: images/tour-first-figure.png
   :alt: A moment 0 map with white contours, black axes, a colorbar and the beam.
   :align: center
   :width: 60%

   ``first-figure.png``. The file is in the folder in which Python runs.

The images which you open are on the computer where CARTA runs. The files of ``export_png`` are written where Python runs. Here both are your own computer.

A file which exists is not replaced. To run an example again, add ``overwrite=True``, for example ``session.export_png("first-figure.png", overwrite=True)``.

One example for each area
-------------------------

Change the view
~~~~~~~~~~~~~~~

.. code-block:: python

    from carta.constants import ClipRule, Scaling

    cube.make_active()
    cube.set_channel(20)
    cube.set_channel(velocity="2 km/s")  # the nearest channel
    cube.set_center(64, 64)
    cube.set_zoom_level(6)
    cube.zoom_to_fit()  # the whole image again
    cube.raster.set_colormap(Colormap.VIRIDIS)
    cube.raster.set_scaling(Scaling.SQRT)
    cube.raster.set_clip(rank=99.5)
    cube.raster.set_clip(rule=ClipRule.AUTO)  # chooses the scaling as well
    print(cube.channel, cube.zoom_level)

Regions and statistics
~~~~~~~~~~~~~~~~~~~~~~

.. code-block:: python

    source = cube.regions.add_ellipse(center=(64, 64), semi_axes=(25, 25))
    background = cube.regions.add_annulus(center=(64, 64), semi_axes=(40, 40), inner_semi_axes=(30, 30))
    stats = source.statistics(channel=20)
    print(stats[Statistic.MEAN], stats[Statistic.MAX])
    print(cube.histogram(bins=50).counts)

A region which you draw or select in the CARTA window can be used in the same way:

.. code-block:: python

    cube.regions.select([source])  # as a click on the region does
    for region in cube.regions.selected:
        print(region.name, region.region_type, region.center)

Spectra and line fits
~~~~~~~~~~~~~~~~~~~~~

.. code-block:: python

    from carta.constants import SpectralType, SpectralUnit

    cube.set_spectral_coordinate(SpectralType.VRAD, SpectralUnit.KMS)  # velocities instead of frequencies
    spectrum = source.spectral_profile(Statistic.MEAN)
    fit = spectrum.smooth("hanning", width=3).fit()
    for line in fit:
        print(line.center, line.fwhm, fit.units)
    widget = spectrum.show(fit)  # the profile and the fit, in a new spectral profiler beside the image
    widget = widget.move(position=(100, 100), size=(600, 350))
    widget.close()
    table = spectrum.to_astropy()  # an astropy table, for your own plots

Position-velocity images
~~~~~~~~~~~~~~~~~~~~~~~~

.. code-block:: python

    cut = cube.regions.add_line(start=(24, 44), end=(104, 84))
    pv = cube.pv.generate(cut, width=3)
    pv.make_active()
    session.export_png("pv.png", background="white")

Fit sources in an image
~~~~~~~~~~~~~~~~~~~~~~~

.. code-block:: python

    continuum = session.open_image("continuum.fits", append=True)
    fit = continuum.fit_gaussians(2)
    for component in fit:
        print(component.center_world, component.fwhm_arcsec, component.integrated_flux)
    fit.show()  # an ellipse for each component

Compare images
~~~~~~~~~~~~~~

Two images side by side, matched on the sky, and the same two as one image in red and blue:

.. code-block:: python

    mom0.make_spatial_reference()
    continuum.set_spatial_matching(True)
    session.set_viewer_mode(PanelMode.MULTIPLE)
    session.set_viewer_grid(rows=1, columns=2)

    blending = session.create_color_blending([mom0, continuum])
    blending.make_active()
    session.set_viewer_mode(PanelMode.SINGLE)
    session.export_png("two-colors.png", background="white")
    blending.close()

Channel maps
~~~~~~~~~~~~

.. code-block:: python

    cube.make_active()
    cube.set_zoom_level(1.4)  # the whole image in each panel
    channel_map = session.channel_map
    channel_map.enable()
    channel_map.set_grid(columns=4, rows=3)
    channel_map.set_start_channel(9)
    channel_map.set_channel_step(2)
    channel_map.set_labels(velocity=True)
    session.export_png("channels.png", background="white")
    channel_map.disable()

Animations
~~~~~~~~~~

.. code-block:: python

    session.animator.play("channel", channels=(5, 35), frame_rate=10)
    session.animator.start("channel", play_mode="bouncing")  # until you stop it
    session.animator.stop()

Polarization vectors
~~~~~~~~~~~~~~~~~~~~

.. code-block:: python

    polarization = session.open_image("polarization.fits", append=True)
    polarization.vectors.plot(pixel_averaging=4, threshold=0.1, color="white")

Catalogs
~~~~~~~~

.. code-block:: python

    catalog = continuum.catalogs.load("sources.vot")
    continuum.make_active()
    catalog.plot("RA", "DEC", filters={"Mag": "<13.5"})
    catalog.set_style(color="yellow", shape="cross", size=15)
    print(catalog.num_drawn)

    # A table from Python, which the user can sort, filter and select
    table = continuum.catalogs.add({"Name": ["A", "B"], "Flux": [1.2, 0.8]}, "Fluxes", units={"Flux": "Jy"})
    table.show_table().close()
    table.select([1])
    print(table.read_rows(selected=True).columns)

Labels and scale bars
~~~~~~~~~~~~~~~~~~~~~

.. code-block:: python

    continuum.regions.add_text(center=(64, 100), text="Two sources")
    continuum.add_scale_bar("10arcsec")

Save images and regions
~~~~~~~~~~~~~~~~~~~~~~~

These files are written where CARTA runs:

.. code-block:: python

    from carta.constants import FileType

    mom0.save("mom0.fits", file_type=FileType.FITS, overwrite=True)
    cube.save("part.fits", channels=range(10, 30), file_type=FileType.FITS, overwrite=True)

Keep your work
~~~~~~~~~~~~~~

A workspace keeps the images, the regions and the settings. Another person can open it in the CARTA window or in a script:

.. code-block:: python

    session.export_workspace("tour.json")  # a file where Python runs
    session.import_workspace("tour.json")  # replaces everything in the session

Importing a workspace opens the images again, so get new objects for them:

.. code-block:: python

    images = {image.file_name: image for image in session.images()}
    cube = images["cube.fits"]

Layouts and preferences
~~~~~~~~~~~~~~~~~~~~~~~

.. code-block:: python

    session.apply_layout("Cube View")
    session.preferences.set("regionLineWidth", 4, session_only=True)  # for this session only
    session.screenshot("window.png", whole_window=True)
    session.apply_layout("Default")

Without ``session_only=True``, a preference changes for the user, also after the session. The same holds for ``session.set_theme("dark")`` and ``session.save_layout("My layout")``.

Data from the internet
~~~~~~~~~~~~~~~~~~~~~~

These examples ask services on the internet, which can be slow or out of service. The first one opens an image of a sky survey, the second one gets sources from SIMBAD, and the last one gets the spectral lines in the range of the cube from Splatalogue:

.. online

.. code-block:: python

    m51 = session.open_hips_image("CDS/P/DSS2/red", center=(202.47, 47.2), width=600, height=600, fov="15arcmin")

    [simbad] = m51.catalogs.query("simbad", center=(202.47, 47.2), radius="5arcmin")
    simbad.plot("ra", "dec")

    for line in cube.search_lines(intensity_limit=-5):
        print(line["species"], line["resolvedQNs"])

When something goes wrong
-------------------------

Every error of carta-python is a ``CartaScriptingException``. The message says what is wrong. For a wrong value, it says what is allowed, and ``parameter`` has the name of the parameter:

.. code-block:: python

    from carta import CartaValidationFailed

    try:
        cube.set_channel(1000)
    except CartaValidationFailed as error:
        print(error)

Work which takes long, such as moment images, waits until it is done. With ``wait=False`` you get a job, which you can follow or cancel:

.. code-block:: python

    job = cube.moments.generate([Moment.INTEGRATED], wait=False)
    print(job.status, job.progress)
    images = job.wait(timeout=60)

Close the session at the end. This also stops the CARTA which the tour started:

.. startup

.. code-block:: python

    session.close()

Where to go next
----------------

* :doc:`quickstart` explains each of these areas, and the other ways to connect.
* :doc:`cookbook` has complete scripts for standard figures.
* :doc:`agents` tells an AI assistant how to use carta-python.
* :doc:`carta` lists every class and method.
* :doc:`migration` is for scripts which were written for carta-python 1.x.
