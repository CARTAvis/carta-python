"""Calls which type checkers check in the CI, so that the type annotations of the API stay usable in scripts.

Pyright checks this file with ``uv run pyright``; it is never run. ``assert_type`` fails the check if a type is not
the one given. Each ``# pyright: ignore[...]`` marks a call which must be reported: the check also fails if it is not.
"""

from typing import Any, Literal, assert_type

import carta
from carta import auth
from carta.auth import LoginStatus
from carta.browser import Chrome
from carta.jobs import Job, ScriptingJob
from carta.fitting import FittedGaussian, Gaussian, ImageFit
from carta.lines import LineList
from carta.catalog import Catalog, CatalogColumn, CatalogQuery, VizierTable
from carta.generation import PvPreview
from carta.profiles import FittedLine, Line, ProfileFit
from carta.results import LightCurve, LightCurvePoint, RegionStatistics, SpectralProfile
from carta.token import BackendToken
from carta.units import AngularSize
from carta.color_blending import ColorBlending, Layer
from carta.constants import (
    BeamType,
    ColorbarPosition,
    CoordinateSystem,
    FontFamily,
    FontStyle,
    Moment,
    NumberFormat,
    Auto,
    Colormap,
    ContourDashMode,
    Overlay,
    PaletteColor,
    Polarization,
    Scaling,
    SmoothingMode,
    SpatialAxis,
    Statistic,
    VectorOverlaySource,
)
from carta.export import ExportResult
from carta.generation import GenerationJob
from carta.image import Image
from carta.session import Session
from carta.spectral import SpectralAxis
from carta.alerts import Alert
from carta.workspace import WorkspaceInfo, WorkspaceIssue, WorkspaceLoadResult
from carta.channel_map import ChannelMapLabels
from astropy.coordinates import SkyCoord

from carta.region import EllipticalRegion, PointAnnotation, PolygonRegion, RectangularRegion, Region
from carta.units import WorldValue
from carta.scale_bar import ScaleBar
from carta.wcs_overlay import ImageWCSOverlay, OverlayComponent, Title


class MySession(Session):
    pass


# Browsers, tokens and logins
chrome = Chrome(headless=False, window_size=(1280, 800), color_scheme="dark")
assert_type(chrome.new_session_from_url("http://localhost:3002"), Session)
assert_type(BackendToken.split_token_from_url("http://localhost:3002/?token=abc"), tuple[str, BackendToken | None])
assert_type(auth.status(), list[LoginStatus])
assert_type(AngularSize.from_string("2arcsec").arcsec, float)


def show_progress(progress: float) -> None:
    print(f"{progress:.0%}")


def show_job(job: Job) -> None:
    print(job.progress)


def wait_for(job: Job) -> None:
    job.wait(on_progress=show_progress)
    job.wait(on_progress=show_job)  # pyright: ignore[reportArgumentType]


with Chrome() as browser:
    assert_type(browser, Chrome)


# Sessions
session = Session.start_and_create(Chrome(), params=["--port", 3010])
assert_type(session, Session)
assert_type(MySession.create(Chrome(), "http://localhost:3002"), MySession)
assert_type(MySession.attach(), MySession)
assert_type(Session.attach(123456, "settings"), Session)
assert_type(MySession.from_env(), MySession)
assert_type(Session.list_local_sessions()[0].images, tuple[str, ...] | None)
with MySession.interact("http://localhost:3002", 1) as s:
    assert_type(s, MySession)
assert_type(session.ls(), list[str])
assert_type(session.images(), list[Image])
assert_type(session.active_view, Image | ColorBlending | None)
assert_type(session.view_by_id(image_id=1), Image)
assert_type(session.view_by_id(color_blending_id=1), ColorBlending)
assert_type(session.export_png("figure.png", dpi=300, background="white"), ExportResult)
assert_type(session.export_pdf("figure.pdf", scale=2), ExportResult)
assert_type(session.export_svg("figure.svg", background="white"), ExportResult)
assert_type(session.alerts(), list[Alert])
assert_type(session.alerts()[0].text, str)
session.set_alerts_shown(False)
with session.alerts_hidden():
    pass
assert_type(session.read_only, bool)
assert_type(session.list_workspaces(), list[WorkspaceInfo])
assert_type(session.save_workspace("figure"), list[WorkspaceIssue])
assert_type(session.export_workspace(), dict[str, Any])
assert_type(session.load_workspace("figure"), WorkspaceLoadResult)
assert_type(session.load_workspace("figure", wait=False), ScriptingJob)
assert_type(session.import_workspace("figure.json").issues, list[WorkspaceIssue])
assert_type(session.screenshot(whole_window=True), bytes)
assert_type(session.wcs.title, Title)
session.set_viewer_grid(2, 2)

# Images
image = session.open_image("image.fits")
assert_type(image, Image)
assert_type(image.shape, tuple[int, ...])
assert_type(image.width, int)
assert_type(image.polarizations, tuple[Polarization, ...])
assert_type(image.set_channel(velocity="5 km/s"), int)
assert_type(image.spectral_axis, SpectralAxis | None)
assert_type(image.to_angular_size_points([(1.0, 2.0)]), list[tuple[float, float]])
assert_type(image.wcs.beam, ImageWCSOverlay.ImageBeam)
image.set_center("12h30m00s", "-30d00m00s")
image.set_center(10, 20)
image.zoom_to_size("2arcmin", SpatialAxis.X)

# Raster, contours, vector overlay
assert_type(image.raster.colormap, Colormap | None)
assert_type(image.raster.clip, tuple[float, float])
image.raster.set_colormap(Colormap.VIRIDIS, invert=True)
image.raster.set_scaling(Scaling.LOG, alpha=1000)
image.raster.set_bias_and_contrast(bias=Auto.AUTO, contrast=1.2)
assert_type(session.raster.pixel_grid_color, PaletteColor | str)
assert_type(image.contours.levels, list[float])
image.contours.plot(levels=[1, 2, 3], smoothing_mode=SmoothingMode.GAUSSIAN_BLUR, dash_mode=ContourDashMode.DASHED)
assert_type(image.contours.plot(levels=[1, 2, 3]), dict[float, int])
assert_type(image.contours.apply(wait=False), ScriptingJob)
assert_type(image.vectors.intensity_range, tuple[float | Auto, float | Auto])
image.vectors.plot(angular_source=VectorOverlaySource.CURRENT, rotation_offset="10deg", color="#ff0000")
assert_type(image.vectors.apply(wait=False), ScriptingJob)

# WCS overlay
session.wcs.set_publication_style()
session.wcs.global_.set_coordinate_system(CoordinateSystem.GALACTIC)
assert_type(session.wcs.global_.coordinate_system, CoordinateSystem)
assert_type(session.wcs.get(Overlay.GRID), OverlayComponent)
assert_type(session.wcs.title.font, tuple[FontFamily, FontStyle])
session.wcs.title.set_font(FontFamily.ARIAL, FontStyle.BOLD)
assert_type(session.wcs.numbers.format, tuple[NumberFormat | None, NumberFormat | None])
assert_type(session.wcs.colorbar.border.width, float)
assert_type(session.wcs.colorbar.position, ColorbarPosition)
assert_type(session.wcs.beam.color(), tuple[PaletteColor | str, ...])
session.wcs.beam.set_color("#ffffff", image_ids=[image.image_id])
assert_type(image.wcs.beam.type, BeamType)

# Channel map and scale bars
assert_type(session.channel_map.set_start_channel(velocity="5 km/s"), int)
assert_type(session.channel_map.labels, ChannelMapLabels)
assert_type(session.channel_map.channels, tuple[int, ...])
assert_type(session.channel_map.channel_step, int)
assert_type(image.moments.generate([Moment.INTEGRATED]), dict[Moment, Image])
assert_type(image.moments.generate([Moment.INTEGRATED], wait=False), GenerationJob)
assert_type(image.moments.images(), list[Image])
assert_type(session.channel_map.set_channel_step(2), None)
bar = image.add_scale_bar("10arcsec", corner="top-left")
assert_type(bar, ScaleBar)
assert_type(bar.length, str | None)
assert_type(image.scale_bar, ScaleBar | None)

# Regions
rectangle = image.regions.add_rectangle((10, 10), ("2arcsec", "3arcsec"), rotation="30deg")
assert_type(image.statistics(), RegionStatistics)
assert_type(image.statistics(rectangle, wait=False), ScriptingJob)
assert_type(rectangle.statistics()[Statistic.RMS], float | None)
assert_type(image.histogram(bins=10).counts, Any)
assert_type(rectangle.histogram(wait=False), ScriptingJob)
assert_type(image.spatial_profile(rectangle).x_unit, str)
assert_type(image.save("cut.fits", region=rectangle, channels=range(2, 5)), str)
assert_type(image.save("cut.fits", wait=False), ScriptingJob)
assert_type(image.pixel_value(10, 20).value, float | None)
assert_type(image.fit_gaussians(), ImageFit)
catalog = image.catalogs.load("sources.vot")
assert_type(catalog, Catalog)
assert_type(image.catalogs.load("sources.vot", wait=False), ScriptingJob)
assert_type(catalog.plot("RA", "DEC", filters={"Jmag": "<12"}), Catalog)
assert_type(catalog.columns[0], CatalogColumn)
assert_type(image.catalogs.list(), list[Catalog])
line = image.regions.add_line((10, 10), (20, 20))
assert_type(image.pv.preview(line, xy_rebin=2), PvPreview)
assert_type(image.pv.preview(line, wait=False), ScriptingJob)
assert_type(image.pv.previews(), list[PvPreview])
assert_type(image.pv.preview(line).size, tuple[int, int] | None)
assert_type(image.pv.preview(line).update_count, int)
assert_type(image.catalogs.query("simbad", object_name="M17", radius="3arcmin"), CatalogQuery)
assert_type(image.catalogs.query("vizier", center=(1, 2), radius=0.1, tables=["II/246/out"], wait=False), ScriptingJob)
assert_type(session.search_vizier_tables(object_name="M17", radius="3arcmin")[0], VizierTable)
assert_type(image.search_lines(), LineList)
assert_type(image.search_lines(("230.5 GHz", 230.6e9), max_rows=10, wait=False), ScriptingJob)
assert_type(session.search_lines((230.5e9, 230.6e9), intensity_limit=-5)[0], dict[str, Any])
assert_type(image.fit_gaussians([Gaussian((10, 20), 1, (4, 3), "30deg", fixed={"center"})], wait=False), ScriptingJob)
assert_type(rectangle.fit_gaussians(2, model_image=True)[0], FittedGaussian)
assert_type(rectangle.fit_gaussians().model_image, Image | None)
assert_type(image.spectral_profile(rectangle, Statistic.SUM), SpectralProfile)
assert_type(rectangle.spectral_profile(wait=False), ScriptingJob)
assert_type(rectangle.light_curve("point source", background="fit", position="region center"), LightCurve)
assert_type(rectangle.light_curve(method="region", statistic=Statistic.MAX, images=[image])[0], LightCurvePoint)
assert_type(rectangle.light_curve("aperture", background=rectangle, gain=2), LightCurve)
assert_type(rectangle.light_curve("aperture", background="ring", ring=(2, 3)), LightCurve)
assert_type(image.light_curve(rectangle, "region", wait=False), ScriptingJob)
rectangle.light_curve()  # type: ignore[call-overload]
spectrum = rectangle.spectral_profile()
assert_type(spectrum.smooth("boxcar", width=3), SpectralProfile)
assert_type(spectrum.fit([Line(5, 0.4, 2, fixed={"center"})], continuum="linear"), ProfileFit)
assert_type(session.fit_profile([1, 2, 3], [0.1, 0.5, 0.2])[0], FittedLine)
assert_type(session.smooth_profile([1, 2, 3], [0.1, None, 0.2], "hanning"), tuple[Any, Any])
assert_type(rectangle, RectangularRegion)
assert_type(rectangle.wcs_size, tuple[str, str])
assert_type(rectangle.wcs_center, tuple[WorldValue, WorldValue])
assert_type(rectangle.as_polygon(), PolygonRegion)
ellipse = image.regions.add_ellipse(("12h30m00s", "-30d00m00s"), (2, 3), annotation=True)
assert_type(ellipse, EllipticalRegion)
assert_type(ellipse.semi_axes, tuple[float, float])
polygon = image.regions.add_polygon([(1, 1), (5, 1), (3, 4)])
assert_type(polygon.wcs_vertices, list[tuple[WorldValue, WorldValue]])
line = image.regions.add_line((1, 1), (5, 5))
assert_type(image.pv.generate(line), Image | None)
assert_type(image.pv.generate(line, wait=False), GenerationJob)
assert_type(line.wcs_length, str)
assert_type(image.regions.list(), list[Region])
assert_type(image.regions.add_point((1, 1)), Region)
assert_type(image.regions.add_point((1, 1), annotation=True), PointAnnotation)
assert_type(image.to_world_coordinate_points([(1.0, 2.0)], output="strings"), list[tuple[str, str]])
assert_type(image.to_world_coordinate_points([(1.0, 2.0)], output="skycoord"), list[SkyCoord])

# Color blending
blending = session.create_color_blending([image, session.open_image("other.fits")])
assert_type(blending.layers(), list[Layer])
assert_type(blending.alphas, list[float])

# Enums
assert_type(Colormap.VIRIDIS, Literal[Colormap.VIRIDIS])
assert_type(PaletteColor.COBALT, Literal[PaletteColor.COBALT])
assert_type(Overlay.BEAM, Literal[Overlay.BEAM])

# Mistakes which must be reported
Chrome(color_scheme="blue")  # pyright: ignore[reportArgumentType]
session.open_image(42)  # pyright: ignore[reportArgumentType]
image.set_zoom_level("big")  # pyright: ignore[reportArgumentType]
session.export_png("figure.png", 2)  # pyright: ignore[reportCallIssue]
session.open_images(path for path in ["a.fits", "b.fits"])  # pyright: ignore[reportArgumentType]
image.raster.set_colormap(Scaling.LOG)  # pyright: ignore[reportArgumentType]
image.from_world_coordinate_points([(1.0, 2.0)])  # pyright: ignore[reportArgumentType]
print(Colormap.NOT_A_COLORMAP)  # pyright: ignore[reportAttributeAccessIssue]
session.wcs.title.set_font(FontStyle.BOLD, FontFamily.ARIAL)  # pyright: ignore[reportArgumentType]
image.add_scale_bar("10arcsec", corner="middle")  # pyright: ignore[reportArgumentType]
image.regions.add_rectangle((10, 10), 2)  # pyright: ignore[reportArgumentType]
image.regions.add_rectangle((10, "-30d00m00s"), (2, 3))  # pyright: ignore[reportArgumentType]
image.regions.add_rectangle((10, 10), (2, "3arcsec"))  # pyright: ignore[reportArgumentType]
image.to_world_coordinate_points([(1.0, 2.0)], output="degrees")  # pyright: ignore[reportCallIssue, reportArgumentType]
assert_type(carta.capabilities(), list[dict])
