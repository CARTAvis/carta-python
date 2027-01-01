"""The names of the arguments which the frontend refuses.

The scripting interface of the frontend names the argument which is wrong as the frontend calls it, such as ``settings.xColumn``. This module gives the name of the parameter in carta-python, such as ``x_column``.
"""

from __future__ import annotations

import re

# By the argument of the frontend, without indices. The longest one which fits is used. An argument which is not here has the same name in snake case.
_COMMON = {
    "regionId": "region",
    "settings.regionId": "region",
    "settings.stokes": "polarization",
    "settings.shape": "region",
    "settings.spectralRange": "spectral_range",
    "settings.spectralRange.type": "spectral_type",
    "settings.spectralRange.unit": "spectral_unit",
    "settings.spectralRange.system": "spectral_system",
}

# By the action, for names which differ from the common ones
_BY_ACTION = {
    "startPv": {"settings.regionId": "line_region"},
    "startPvPreview": {"settings.regionId": "line_region", "settings.previewRegionId": "region"},
    "startImageFitting": {"settings.count": "components"},
    "startSaveFile": {
        "settings.directory": "path",
        "settings.filename": "path",
        "settings.stokes": "polarizations",
        "settings.restFreq": "rest_frequency",
    },
    "startLineSearch": {"settings.frequencyMin": "frequency_range", "settings.frequencyMax": "frequency_range"},
    "startLoadCatalog": {"settings.directory": "path", "settings.filename": "path"},
    "addCatalogTable": {"settings.columns": "table"},
    "showCatalogPlot": {"settings.numBins": "bins"},
    "saveCatalog": {"settings.filename": "path", "settings.directory": "path"},
    "startQueryCatalog": {"settings.radiusUnit": "radius"},
    "startSearchVizierTables": {"settings.radiusUnit": "radius"},
    "setCatalogStyle": {
        "style.canvasSizeUnit": "size_unit",
        "style.worldSizeUnit": "size_column_unit",
        "style.sizeAxis": "size_column",
        "style.sizeMinorAxis": "raw",
        "style.colorAxis": "color_column",
        "style.orientationAxis": "raw",
        "style.displayMode": "raw",
        "style.sourceRadiusType": "raw",
    },
    "setAnnulusAxes": {"outerSize": "semi_axes", "innerSize": "inner_semi_axes"},
    "setRegionStyle": {
        "settings.auxiliaryLineDashLength": "dash_length",
        "settings.eastTextOffset": "east_offset",
        "settings.northTextOffset": "north_offset",
        "settings.textOffset.x": "offset_x",
        "settings.textOffset.y": "offset_y",
    },
    "setOffsetCoordinates": {"settings.isShown": "enabled", "settings.center": "x"},
    "setClip": {"settings.percentile": "rank"},
    "setMask": {"settings.hides": "hide"},
    "setTimeSeries": {"fileIds": "images"},
    "startPhotometry": {
        "settings.fileIds": "images",
        "settings.isBackgroundFitted": "background",
        "settings.isPositionFitted": "position",
        "settings.nearbyRegionIds": "nearby",
        "settings.backgroundRing": "ring",
        "settings.backgroundRegionId": "background",
        "settings.backgroundStatistic": "background_statistic",
    },
    "showPhotometry": {
        "settings.fileIds": "images",
        "settings.isBackgroundFitted": "background",
        "settings.isPositionFitted": "position",
        "settings.nearbyRegionIds": "nearby",
        "settings.backgroundRing": "ring",
        "settings.backgroundRegionId": "background",
        "settings.backgroundStatistic": "background_statistic",
    },
    "showLightCurve": {
        "settings.fileIds": "images",
        "settings.isBackgroundFitted": "background",
        "settings.isPositionFitted": "position",
        "settings.nearbyRegionIds": "nearby",
        "settings.backgroundRing": "ring",
        "settings.backgroundRegionId": "background",
        "settings.backgroundStatistic": "background_statistic",
    },
    "startAnimation": {"settings.axis": "mode"},
    "startOpenImage": {"settings.file": "path", "settings.directory": "path"},
    "getFileAxes": {"directory": "path", "file": "path"},
    "setScaleBar": {
        "settings.isVisible": "length",
        "settings.unit": "length",
        "settings.lengthMode": "length",
        "settings.distanceUnit": "distance",
        "settings.customLabel": "label",
        "settings.width": "line_width",
    },
    "setSpectralSystem": {"system": "spectral_system"},
    "setSpectralCoordinate": {"type": "spectral_type", "unit": "spectral_unit"},
    "setChannelMap": {"settings.startChannel": "channel"},
    "startHipsImage": {"settings.rotationAngle": "rotation"},
    "exportRegions": {"settings.filename": "path", "settings.directory": "path"},
    "selectRegions": {"regionIds": "regions"},
    "showWidget": {"type": "widget_type"},
    "moveWidget": {
        "bounds.x": "position",
        "bounds.y": "position",
        "bounds.width": "size",
        "bounds.height": "size",
    },
    "smoothProfile": {
        "profile.x": "x",
        "profile.y": "y",
        "settings.boxcarSize": "width",
        "settings.hanningSize": "width",
        "settings.decimationWidth": "width",
        "settings.binWidth": "width",
        "settings.savitzkyGolaySize": "width",
        "settings.savitzkyGolayOrder": "order",
        "settings.gaussianSigma": "sigma",
    },
    "fitProfile": {
        "profile.x": "x",
        "profile.y": "y",
        "settings.continuum.yIntercept": "y_intercept",
        "settings.continuum.slope": "slope",
        "settings.continuum.fixedYIntercept": "fixed_continuum",
        "settings.continuum.fixedSlope": "fixed_continuum",
        "settings.autoDetect": "detect_continuum",
        "settings.range": "x_range",
    },
}

# What to add to the message of the frontend, because carta-python uses another unit
_UNITS = {("startLineSearch", "frequency_range"): "CARTA gives these frequencies in MHz, not in Hz."}


def python_parameter(parameter: str, action: str = "") -> str:
    """Return the name in carta-python of an argument which the frontend refused.

    Parameters
    ----------
    parameter : string
        The argument as the frontend names it, such as ``"settings.components[0].center"``.
    action : string, optional
        The path of the action, such as ``"scripting.fitProfile"``.

    Returns
    -------
    string
        The name of the parameter, such as ``"components"``.
    """
    if action.endswith(".setWcsOverlay"):
        # The section and the component of the colorbar are the object whose method was called, such as wcs.colorbar.border.
        section, _, name = parameter.removeprefix("settings.").partition(".")
        if section == "colorbar":
            name = re.sub(r"^(border|tick|number|label)(?=[A-Z])", "", name)
        return {"Len": "length", "majorLength": "length", "labelType": "labelling"}.get(
            name, _snake_case(name or section)
        )
    names = {**_COMMON, **_BY_ACTION.get(action.rpartition(".")[2], {})}
    parts = re.sub(r"\[[^\]]*\]", "", parameter).split(".")
    for end in range(len(parts), 0, -1):
        name = names.get(".".join(parts[:end]))
        if name:
            return name
    # The settings are an object of the frontend, and carta-python has a parameter for each of them.
    name = parts[1] if len(parts) > 1 and parts[0] in ("settings", "style", "options") else parts[0]
    return _snake_case(name)


def _snake_case(name):
    return re.sub(r"(?<=[a-z0-9])([A-Z])", r"_\1", name).lower()


def unit_note(name: str, action: str) -> str:
    """Return what to add to the message of the frontend about the units, or an empty string."""
    return _UNITS.get((action.rpartition(".")[2], name), "")
