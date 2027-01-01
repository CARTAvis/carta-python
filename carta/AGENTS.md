# carta-python guide for AI agents

carta-python controls the CARTA image viewer from Python: it opens images, changes how they are shown, makes
derived images, reads analysis results and exports figures. This guide tells an agent how to use it without guessing.
`carta.agent_guide()` returns the path of this file in the installed package.

Read the state before you change it, change as little as the task needs, and check the result.

## Connect

For a CARTA window which is open on this computer, use `Session.attach()`. If several are open, the error lists them with
their images: ask the user which one, unless the task makes it clear. `Session.list_local_sessions()` gives the same list.

For a CARTA on another computer or behind a controller, ask the user for *File > Server > Copy Python connection* in the
CARTA window. It copies the two lines which connect to it, with `Session.interact`.
The text can contain an access token: do not repeat it, and do not write it to a file.
If `CARTA_PYTHON_URL` and `CARTA_PYTHON_SESSION_ID` are set in the environment, use `Session.from_env()`.

Prefer attaching to a CARTA window that is already open. Starting a new CARTA for each short script is slow with
large cubes, and a script that fails before it closes the session can leave processes behind.

```python
from carta import Session

session = Session.attach()  # or Session.attach(session_id) if several windows are open
session.introduce("NAME OF THE AGENT")  # the CARTA window shows it to the user
```

For a script that runs on its own, start a backend and a headless browser, and close them at the end:

```python
from carta import Chrome, Session

with Session.start_and_create(Chrome()) as session:
    ...  # the browser and the backend stop when the block ends
```

`Session.create(Chrome(), url, token)` starts only the headless browser, for a backend or a controller that is
already running. A headless Chrome has a fixed window size, so exported images are the same on every computer.

## Work in a session that a person uses

When you attach to a window that a person is using, the images, regions and settings belong to them.

- Read the state first: `session.describe()` lists the open images, the active view, the selected regions, the widgets
  and the viewer settings. `image.describe()` also lists the regions and annotations of the image.
- "The region I selected" or "this circle" is `image.regions.selected`. If it is empty or has several, ask.
- Images which are spatially matched have the same regions: a region or a label which you add to one is on the others too.
  Delete what you made with `region.delete()` or `session.remove_added(["region"])`. `image.regions.clear()` also deletes
  what the user drew.
- Do not change settings of the whole window, such as the publication style, the viewer mode or the layout, unless the
  task needs it. The cookbook scripts do, because they make a figure in a session of their own.
- When the user says that they changed or drew something, `session.changes(since, source="user")` tells what.
  `session.changes().latest` gives the number to start from, and `timeout=60` waits for the user.
- To put things back later, `session.remove_added()` removes the regions, overlays, images, catalogs and widgets which
  scripts added, and leaves what the user has changed. For settings, note the values which you change (`image.describe()`) and the objects which you make.
- Open images with `session.open_image(path, append=True)`. Without `append`, `open_image` refuses to run in such a
  session if images are open, because `append=False` closes them.
- Before larger changes, save a workspace (`session.save_workspace("before script")`) or export one
  (`session.export_workspace("before.json")`), so that the person can go back.
- Turn the alert dialogs off only while your code runs: `with session.alerts_hidden(): ...`. Read what went wrong
  with `session.alerts()`.

## Paths

- `open_image`, `Image.save`, `ls`, `cd` and workspace names use paths on the computer where the backend runs,
  relative to its top-level folder, or to the current folder of the file browser (`session.pwd()`).
- `export_png`, `screenshot(path)`, `export_workspace(path)` and `import_workspace(path)` read and write files on the
  computer where Python runs.

## The object model

- `Session`: one CARTA window. `session.images()` lists the open images; `session.active_view` is the active image.
  Session-wide settings: `session.wcs` (the WCS overlay: grid, labels, colorbar, beam, title), `session.raster`,
  `session.channel_map`, `session.animator`, `session.set_viewer_mode`, `session.set_viewer_grid`.
- `Image`: one open image. Its parts are `image.raster` (colormap, scaling, clip), `image.contours`,
  `image.vectors`, `image.regions` (regions and annotations), `image.wcs` (its title, colorbar and beam),
  `image.moments` and `image.pv` (derived images), and `image.catalogs` (catalog overlays).
- `Region`: a region or annotation of an image, from `image.regions.add_rectangle(...)`, `add_ellipse`,
  `add_polygon`, `add_line`, `add_point` and others.
- `ColorBlending`: a blended view of several images, from `session.create_color_blending(images)`.
- Long work (moment and PV images, statistics, profiles, histograms, fits, line searches, catalogs, contours, vector overlays, saving, opening workspaces) runs as a job. The
  methods wait by default and return the result; with `wait=False` they return a `carta.jobs.Job` with `wait()`,
  `cancel()`, `status` and `progress`. `timeout=` limits the wait.

## Task index

| Task | Calls |
| --- | --- |
| Open a cube | `session.open_image("cube.fits", append=True)` |
| Go to a channel or velocity | `image.set_channel(10)`, `image.set_channel(velocity="5 km/s")` |
| Show velocity instead of frequency | `image.set_spectral_coordinate(SpectralType.VRAD, SpectralUnit.KMS)` |
| The whole image in the view | `image.zoom_to_fit()` |
| The regions which the user selected | `image.regions.selected`; `image.regions.select([region])` shows the user which one you mean |
| Write a label | `image.regions.add_text((x, y), text="S1: 5.8 Jy")`; the box fits the text. The size is in screen pixels, so the label does not grow with the zoom |
| Mark a source without covering it | `point = image.regions.add_point((x, y), annotation=True)`, `point.set_point_style(PointShape.CROSSHAIR)`; `CROSSHAIR_UPPER_RIGHT` and the other corners have two lines. `point_width`, `point_gap` and `line_width` change it |
| What the user did | `start = session.changes().latest`, then `session.changes(start, source="user", timeout=60)`; each change has `event`, `region_id` and `details` |
| Remove what scripts added | `session.added()` lists it, `session.remove_added()` removes it |
| Colormap and scaling | `image.raster.set_colormap(Colormap.INFERNO)`, `image.raster.set_scaling(Scaling.SQRT)`, `image.raster.set_clip(rank=99.5)` |
| Moment 0 map | `image.moments.generate([Moment.INTEGRATED], channels=(10, 40))` returns `{Moment.INTEGRATED: Image}` |
| PV diagram | `line = image.regions.add_line(start, end)`, `image.pv.generate(line, width=3)` |
| Statistics of a channel or polarization | `image.statistics(channel=10, polarization=Polarization.Q)`; `quantiles=True` adds the median and quartiles |
| Hide faint pixels, also in all calculations | `image.set_mask(3 * rms)` for the current polarization; `image.clear_mask()` removes it. `image.masks` says which masks the image has |
| Another time, or place on another axis, of an image with more axes | `image.axes` lists the axes; `image.set_axis_index("time", 3)` or `image.set_axis_index("time", time="2026-11-09T11:58")`; `image.times()` |
| Brightness of a source, also with time (a light curve) | `phot = region.photometry(method="point source")` (or `"aperture"`, the sum in the region without the background, for an extended source or an image without a beam, or `"mean"` or `"maximum"` of its pixels; there is no default) measures the image and gives one value, `phot[0].value`, or uses the time series, the times of the image, or `images=[...]`. A point source is found in the region by itself, at one position for all times; `position="region center"` uses the center. An aperture can have `background="ring"`, a region or 0, and a `gain`. `phot.times`, `phot.values`, `phot.uncertainties`, `phot.unit`, `phot.notes`, `phot[0].problem`. `phot.show()` shows it to the user in the photometry widget, and `phot.show_light_curve()` as a light curve |
| Use the axes in another way, such as frequency against time | `session.file_axes(path)` gives the names; `session.open_image(path, axes={"channel": "time"})` makes the times the channels; `axes={"x": "frequency", "y": "time"}` shows a waterfall plot |
| Noise level | `image.regions.add_rectangle(center, size).statistics()[Statistic.RMS]` on a region without emission |
| Contours at n sigma | `image.contours.plot(levels=[3 * rms, 5 * rms, 10 * rms], color="white")` returns the number of vertices of each level |
| Polarization vectors | `image.vectors.plot(pixel_averaging=4, threshold=0.5)` |
| Spectrum of a source | `region.spectral_profile(Statistic.FLUX_DENSITY)`, or `image.spectral_profile()` for the whole image, returns a `SpectralProfile` with `x`, `y` and units |
| Smooth or fit a spectrum | `spectrum.smooth("hanning", width=5)`, `spectrum.fit(continuum="constant")` (detects the lines) or `spectrum.fit([Line(center, amplitude, fwhm)])`; `fit[0].integral`, `fit.residual`, `fit.log`. `spectrum.show(fit)` shows it to the user in the spectral profiler |
| Cut along a line | `line.spatial_profile()` |
| Histogram | `image.histogram(bins=100)` |
| One pixel value | `image.pixel_value(x, y)` (slow: use astropy for many pixels) |
| Fit Gaussians to sources | `fit = image.fit_gaussians(2)` or `region.fit_gaussians([Gaussian(center, amplitude, fwhm, angle)])`; `fit[0].center_world`, `fit[0].fwhm_arcsec`, `fit[0].pa` (on the sky; `angle` is the one in the image), `fit[0].integrated_flux`, `fit[0].errors`. Its `show()` draws an ellipse for each component |
| Identify spectral lines | `cube.search_lines(intensity_limit=-5)` (the range of the channels) or `session.search_lines(("230.5 GHz", "230.6 GHz"))`; each line is a dict with `species`, `restFrequency` (in Hz, not the MHz of the GUI), `resolvedQNs` and more |
| Mark sources from a catalog | `catalog = image.catalogs.load("sources.vot")`, `catalog.plot("RA", "DEC", filters={"Jmag": "<12"})` (without columns, CARTA chooses them; the range `"11..13"` leaves out both ends, and `"11...13"` has them), `catalog.set_style(color="yellow", shape="cross")` |
| Show a table to the user, who can sort, filter and select it | `table = image.catalogs.add({"ID": ids, "Flux": fluxes}, "My sources", units={"Flux": "Jy"})` (also an astropy table or a pandas data frame; positions are not needed), `table.show_table()`, `table.show_scatter_plot("ID", "Flux")`, `table.show_histogram("Flux")` |
| Use the rows which the user selected | `table.read_rows(selected=True).columns`; to wait for them, the event `catalogSelectionChanged` of `session.changes(start, source="user", timeout=60)`; `table.select([0, 2])` selects rows |
| Keep a catalog from a query or a table | `cat.save("sources.vot")` on the server (`rows="filtered"` or `"selected"`), or `cat.to_astropy()` in Python |
| Sources from SIMBAD or VizieR | `[cat] = image.catalogs.query("simbad", object_name="M17", radius="3arcmin")`, `session.search_vizier_tables(...)`, then `cat.plot(...)` |
| Try PV cuts quickly | `with image.pv.preview(line) as preview:` `count = preview.update_count`, move the line, `preview.wait_for_update(timeout=30, after=count)`, `session.screenshot(whole_window=True)`; then `image.pv.generate(line)` |
| Channel map | `session.channel_map.enable()`, then `set_grid(columns=4, rows=3)` and `set_start_channel(...)` (enabling first keeps the start channel) |
| Another layout, or the dark theme | `session.apply_layout("Cube View")`, `session.set_theme("dark")` (stored for the user) |
| An image of a sky survey | `session.open_hips_image("CDS/P/DSS2/red", object_name="M 51", width=600, height=600, fov="15arcmin")` |
| Play the channels | `session.animator.play(channels=(10, 40), frame_rate=10)` plays once and waits; `session.animator.start()` goes on until `session.animator.stop()`. `session.animator.play("time")` plays another axis of `image.axes` |
| Several images side by side | `session.set_viewer_mode(PanelMode.MULTIPLE)`, `session.set_viewer_grid(rows=1, columns=2)` |
| Match images on the sky | `first.make_spatial_reference()`, `other.set_spatial_matching(True)` |
| RGB image | `blending = session.create_color_blending([r, g, b])`, `blending.set_colormap_set(ColormapSet.RGB)` |
| Figure for a journal | `session.wcs.set_publication_style()`, `session.export_png("fig.png", background="white", width_cm=8.5, dpi=300, scale=2)`, or `session.export_pdf("fig.pdf", background="white", scale=2)` with sharp lines and text at every size |
| Save a derived image as FITS | `mom0.save("mom0.fits", file_type=FileType.FITS)` |
| Play images by their times | `session.set_time_series([image1, image2, cube])`, in any order, then `session.animator.play("time series")`. `session.time_series` gives the images, and `session.time_series_steps` the times in their order |
| Open or close a widget | `widget = session.show_widget("spatial-profiler")`, `session.widgets()`, `widget.close()`. A new widget does not cover the image; `widget = widget.move((x, y), (width, height))` puts it elsewhere. Types: `region-list`, `log`, `spatial-profiler`, `spectral-profiler`, `stats`, `histogram`, `animator`, `channel-map-control`, `render-config`, `stokes`, `layer-list`, `catalog-overlay` (the table of a loaded catalog), `spectral-line-query`, `cursor-info`, `pv-generator`, `photometry`, `light-curve` |
| Look at the window | `session.screenshot("view.png", max_width=800)` |
| Save the state for a person | `session.save_workspace("figure 1")` |
| Give others a link to it | `session.share_workspace("figure 1")`, only with the CARTA controller. Ask first |

The enums are in `carta.constants`, for example `from carta.constants import Colormap, Moment, Statistic`.
`Gaussian` is in `carta.fitting`, and `Line` (initial values of a spectral line fit) in `carta.profiles`.
`carta.capabilities()` lists every public class, function, method, property, attribute (such as `image.raster`) and
result field, with the parameters and the values which they accept; search it before you guess a name.

`carta.capabilities("contour levels")` returns only the entries which have these words.

## Ask the user first

Ask before you do one of these, unless the user asked for it in this conversation:

- share a workspace, because CARTA cannot take that back;
- replace a file, a workspace or a layout (`overwrite=True`), or delete one;
- delete regions which you did not make, or close images or catalogs which you did not open;
- apply a layout, load or import a workspace, or open an image with `append=False`, because these replace what is open;
- change what CARTA has stored for the user (see below);
- run JavaScript with `session.execute_js`.

A layer, region or image which you made yourself in this conversation can be deleted without a question.

## Units and coordinates

- Pixel coordinates are `(x, y)` numbers, starting at 0.
- World coordinates are strings with units, such as `("17:59:59.9", "-22:00:01")` or `("270deg", "-22deg")`, and
  sizes are strings such as `"2arcsec"`. Astropy quantities and `SkyCoord` are accepted too.
- Velocities and frequencies are numbers in km/s and Hz, strings with a unit (`"5 km/s"`, `"230.5 GHz"`), or astropy
  quantities.
- Turn on strict units with `carta.set_strict_units(True)`, so that a plain number is refused for a parameter with a
  fixed unit, such as a rotation in degrees, and the unit must be written (`"30deg"`). Pixel positions and pixel
  sizes are still plain numbers.

## Contour levels in units of the noise

Measure the rms in a region without emission, not in the whole image: the rms of the whole image includes the
emission and is too high. Then set the levels as multiples of it:

```python
from carta.constants import Statistic

box = mom0.regions.add_rectangle((20, 20), (30, 30))  # a corner without emission
rms = box.statistics()[Statistic.RMS]
box.delete()
mom0.contours.plot(levels=[n * rms for n in (3, 5, 10, 20)], color="white")
```

The statistics are computed for the channel that the image shows. Give `channel=` for another one; the image does not
move to it.

## Check the result

- Read the state with `session.describe()` or `image.describe()`. They return plain dictionaries.
- Take a small screenshot only for a visual check: `session.screenshot(max_width=800)` returns PNG bytes, and
  `whole_window=True` includes the widgets and dialogs.
- Export figures with `session.export_png`, which waits until everything is drawn. It warns if the view is not
  complete after `Session.DRAW_TIMEOUT` seconds; `strict=True` raises instead.

## Not supported, and what to do instead

- Plots: CARTA cannot show a plot or a text which a script made, except as annotations on an image. Make the plot with
  matplotlib and give the user the file. Scatter plots and histograms of a table are possible, see `image.catalogs.add`.
- Undo: there is none for settings, such as the channel. Put back the values which you noted.
- Whether another person can open the images of a shared workspace depends on their rights on the server. Do not promise it.
- Pixel data: carta-python does not send image arrays. Read the file with astropy, or save a derived image with
  `image.save(...)` first. `image.pixel_value(x, y)` reads single pixels.
- A feature which this guide does not list may not be available from scripts. Do not invent methods, such as
  `image.get_spectrum`; search `carta.capabilities()`, or tell the user.
- `session.execute_js(code)` runs JavaScript in the CARTA window, but only if the user has enabled code snippets in the
  preferences. Do not enable them yourself. The objects of the frontend are not documented and can change.

## What a script changes for the user

`session.preferences.set`, `session.set_theme`, `session.save_layout`, `session.delete_layout` and the pixel grid methods
change what CARTA has stored for the user, also after the session. Use them only if the user asked for it. For a
preference of one script, use `session.preferences.set(name, value, session_only=True)`.

## Common errors

- `CartaStoppedByUser`: the user pressed Stop in the CARTA window. Do not try again and do not connect again. Say what is
  done and what is not, and ask how to go on.
- `CartaValidationFailed`: a parameter is wrong. The message says which values are allowed. If CARTA refused it, the
  `parameter` attribute has its name. Correct it; the same call fails again. In an attached session, `open_image` without `append` raises it when images are open. A parameter which
  takes several values needs a list or a tuple, even for one value: `session.open_images(["a.fits"])`. A string is
  refused, and so is a set where the order matters.
- `CartaActionFailed`: the frontend refused the request, but not because of a parameter. Its `reason` attribute says why,
  such as `image_busy`, `animation_running` or `workspace_loading`; then try again later. Its `code` is more general,
  such as `ERROR_NOT_FOUND` or `ERROR_UNSUPPORTED`.
- `CartaJobFailed`: a job failed; its `reason` attribute says why, such as `image_closed`, `connection_lost` or
  `file_exists`. With `request_failed`, the backend could not do the work, and `code` says why, such as
  `ERROR_OUT_OF_MEMORY`.
- Warnings in the log, such as `The moment images job 3: ...`: the work was done, but not all of it, or not exactly as
  asked. `job.notes` has them too.
- `CartaJobTimeout`: a job did not finish within `timeout`. The job keeps running; it is the `job` attribute.
- `CartaUnsupportedVersion`: the CARTA version is older than carta-python needs. Pass
  `version_mismatch_action="warn"` to connect anyway.
- `CartaRequestFailed` with `code` `ERROR_CANCELLED`: the CARTA page has gone without an answer, and may have done what
  the script asked for. Look at the state before you try again.
- `CartaRequestFailed` with status 401 or 403: the token is wrong or the controller login expired.

## MCP server

`carta-python mcp` starts an MCP server, so that an agent can use the open CARTA window with tools, without writing
scripts. The tool `connect` finds the window, and `call_method` reaches most of the methods which this guide
describes. A call which would remove work of the user, run code or change stored settings is refused, or needs the OK of the
user first. The page "MCP server" of the documentation says how to add the server to a program.

## Cookbook

Complete scripts for standard figures are in the documentation, in the cookbook: a moment 0 map with contours and the
beam, a channel map, a PV diagram with contours, an RGB color blending, the spectrum of a region, and two images
matched side by side. The tests run them, so they stay correct.
