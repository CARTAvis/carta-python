import inspect

import pytest

from carta.animator import Animator
from carta import _refusals
from carta._refusals import python_parameter
from carta.catalog import Catalog, ImageCatalogs
from carta.channel_map import ChannelMap
from carta.generation import MomentImages, PvImages
from carta.image import Image
from carta.raster import Raster
from carta.region import AnnularRegion, RegionSet, CompassAnnotation, RulerAnnotation
from carta.results import Photometry
from carta.session import Session
from carta.token import BackendToken
from carta.protocol import Protocol
from carta.widgets import Widget
from carta.util import CartaActionFailed, CartaJobFailed, CartaStoppedByUser, CartaValidationFailed

# The method of carta-python which calls each action of the table
METHODS = {
    "startPv": PvImages.generate,
    "setAnnulusAxes": AnnularRegion.set_axes,
    "startPvPreview": PvImages.preview,
    "startImageFitting": Image.fit_gaussians,
    "startSaveFile": Image.save,
    "startLineSearch": Session.search_lines,
    "startLoadCatalog": ImageCatalogs.load,
    "addCatalogTable": ImageCatalogs.add,
    "showCatalogPlot": Catalog.show_histogram,
    "saveCatalog": Catalog.save,
    "startQueryCatalog": ImageCatalogs.query,
    "startSearchVizierTables": Session.search_vizier_tables,
    "setCatalogStyle": Catalog.set_style,
    "setOffsetCoordinates": Image.set_offset_coordinates,
    "setRegionStyle": (
        CompassAnnotation.set_label_offsets,
        RulerAnnotation.set_auxiliary_lines_style,
        RulerAnnotation.set_text_offset,
    ),
    "setClip": Raster.set_clip,
    "setMask": Image.set_mask,
    "openImageWithAxes": Session.open_image,
    "getFileAxes": Session.file_axes,
    "setTimeSeries": Session.set_time_series,
    "startPhotometry": Image.photometry,
    # The images are those which were measured.
    "showPhotometry": (Photometry.show, Image.photometry),
    "showLightCurve": (Photometry.show_light_curve, Image.photometry),
    "startAnimation": (Animator.play, Animator.start),
    "setScaleBar": Image.add_scale_bar,
    "setSpectralSystem": Image.set_spectral_system,
    "setSpectralCoordinate": Image.set_spectral_coordinate,
    "setChannelMap": ChannelMap.set_start_channel,
    "startHipsImage": Session.open_hips_image,
    "exportRegions": RegionSet.export_to,
    "selectRegions": RegionSet.select,
    "showWidget": Session.show_widget,
    "moveWidget": Widget.move,
    "smoothProfile": Session.smooth_profile,
    "fitProfile": Session.fit_profile,
}


def test_every_name_in_the_table_is_a_parameter():
    assert set(METHODS) == set(_refusals._BY_ACTION)
    for action, names in _refusals._BY_ACTION.items():
        methods = METHODS[action] if isinstance(METHODS[action], tuple) else (METHODS[action],)
        parameters = {name for method in methods for name in inspect.signature(method).parameters}
        assert set(names.values()) <= parameters, action
    assert set(_refusals._COMMON.values()) <= set(inspect.signature(MomentImages.generate).parameters)


@pytest.mark.parametrize(
    "action, parameter, expected",
    [
        ("scripting.startCatalogOverlay", "settings.xColumn", "x_column"),
        ("scripting.startMoments", "settings.regionId", "region"),
        ("scripting.startMoments", "settings.spectralRange.unit", "spectral_unit"),
        ("scripting.startPv", "settings.regionId", "line_region"),
        ("scripting.startPvPreview", "settings.xyRebin", "xy_rebin"),
        ("scripting.openImageWithAxes", "settings.axes.x", "axes"),
        ("scripting.openImageWithAxes", "settings.axisIndices.time", "axis_indices"),
        ("scripting.startSaveFile", "settings.axisRanges.time", "axis_ranges"),
        ("scripting.startHistogram", "regionId", "region"),
        ("scripting.fitProfile", "settings.components[0].center", "components"),
        ("scripting.fitProfile", "settings.continuum.order", "continuum"),
        ("scripting.fitProfile", "settings.continuum.slope", "slope"),
        ("scripting.setCatalogStyle", "style.sizeAxis", "size_column"),
        ("scripting.startCode", "code", "code"),
        ("scripting.setRegionStyle", "settings.lineWidth", "line_width"),
        ("scripting.setRegionStyle", "settings.northTextOffset.x", "north_offset"),
        ("scripting.setRegionStyle", "settings.textOffset.y", "offset_y"),
        ("", "settings.objectName", "object_name"),
    ],
)
def test_python_parameter(action, parameter, expected):
    assert python_parameter(parameter, action) == expected


def refuse(mocker, path, **response):
    post = mocker.patch("carta.protocol.requests.Session").return_value.post
    post.return_value.status_code = 200
    post.return_value.json.return_value = {"success": False, **response}
    Protocol("http://localhost:3000", BackendToken("token")).request_scripting_action(1, path)


def test_a_refused_parameter_is_a_failed_validation(mocker):
    with pytest.raises(CartaValidationFailed) as e:
        refuse(
            mocker,
            "scripting.startLineSearch",
            message="The frequency range must be at most 20000 MHz wide",
            code="ERROR_INVALID_REQUEST",
            reason="invalid_settings",
            parameter="settings.frequencyMax",
        )
    assert (e.value.parameter, e.value.reason) == ("frequency_range", "invalid_settings")
    assert e.value.frontend_message == "The frequency range must be at most 20000 MHz wide"
    assert str(e.value) == (
        "CARTA refused the parameter frequency_range: The frequency range must be at most 20000 MHz wide. "
        "CARTA gives these frequencies in MHz, not in Hz."
    )


@pytest.mark.parametrize("parameter", [{}, {"parameter": ""}])
def test_a_refusal_for_a_state_is_a_failed_action(mocker, parameter):
    with pytest.raises(CartaActionFailed) as e:
        refuse(
            mocker,
            "scripting.startMoments",
            message="Busy",
            code="ERROR_INVALID_REQUEST",
            reason="image_busy",
            **parameter,
        )
    assert (e.value.code, e.value.reason) == ("ERROR_INVALID_REQUEST", "image_busy")


def failed_job(session, mocker, **state):
    mocker.patch.object(
        session,
        "call_action",
        side_effect=[{"id": 4, "status": "running"}, {"id": 4, "status": "failed", "result": None, **state}, None],
    )
    return Session.execute_js(session, "return 1;", wait=False)


def test_a_job_which_fails_because_of_a_parameter(session, mocker):
    job = failed_job(
        session,
        mocker,
        error="SIMBAD does not know the object",
        code="ERROR_NOT_FOUND",
        reason="not_found",
        parameter="settings.objectName",
    )
    with pytest.raises(CartaValidationFailed, match="object_name: SIMBAD does not know the object") as e:
        job.wait()
    assert (e.value.parameter, e.value.reason, e.value.job) == ("object_name", "not_found", job)


def test_a_job_which_fails_for_another_reason(session, mocker):
    job = failed_job(session, mocker, error="closed", code="ERROR_CANCELLED", reason="image_closed", parameter=None)
    with pytest.raises(CartaJobFailed) as e:
        job.wait()
    assert (e.value.code, e.value.reason) == ("ERROR_CANCELLED", "image_closed")


def test_a_stop_of_the_user_is_no_failed_action(mocker):
    with pytest.raises(CartaStoppedByUser, match="Do not try again") as e:
        refuse(
            mocker,
            "scripting.startMoments",
            message="The user stopped scripts in CARTA",
            code="ERROR_NO_PERMISSION",
            reason="stopped_by_user",
        )
    assert not isinstance(e.value, CartaActionFailed)
