"""The methods which the MCP tool ``call_method`` may call, and the conversion between JSON and the objects of carta-python.

Every public method and property is listed here by hand, as allowed or as refused, so that a new one is refused until somebody has decided. The tests check that none is missing. This module does not need the MCP SDK.
"""

from __future__ import annotations

import dataclasses
import datetime
import enum
import functools
import inspect
import math
import os
import re
from typing import Any

from ._capabilities import _doc_section, _FORWARDED, _plain, _resolve, _validators, capabilities
from .catalog import Catalog
from .color_blending import ColorBlending
from .image import Image
from .region import Region
from .util import CartaValidationFailed
from .validation import Constant, IterableOf, LocalPath, Union
from .view import View

MAX_NUMBERS = 1000
"""The largest number of numbers in a list of a result."""
MAX_ITEMS = 50
"""The largest number of other items in a list of a result."""
MAX_CHARACTERS = 100_000
"""The largest size of a whole result, in characters. An assistant cannot use more."""
MAX_TEXT = 20_000
"""The largest size of one text in a result, in characters."""

# By the class which defines them. Mixins are classes too.
_ALLOWED_TEXT = {
    "Session": """
        set_viewer_mode set_viewer_grid
        resolve_file_path pwd ls cd open_image file_axes open_complex_image open_lel_image open_images open_hypercube
        open_as_color_blending views images color_blendings view_by_id set_time_series create_color_blending
        clear_spatial_reference clear_spectral_reference clear_raster_scaling_reference previous_page
        next_page describe set_cursor search_vizier_tables search_lines widgets show_widget changes added
        remove_added open_hips_image layouts apply_layout list_workspaces alerts
        set_view_size carta_version active_view time_series time_series_steps spatial_reference spectral_reference
        raster_scaling_reference viewer_mode viewer_grid cursor theme read_only view_size device_pixel_ratio
        """,
    "Image": """
        describe make_spatial_reference set_spatial_matching make_spectral_reference set_spectral_matching
        set_cube_matching make_raster_scaling_reference set_raster_scaling_matching set_offset_coordinates add_scale_bar
        set_mask clear_mask set_axis_index axis_values times set_channel find_channel set_polarization
        set_spectral_system set_spectral_coordinate set_rest_frequency reset_rest_frequency export_channels
        from_world_coordinate_points to_world_coordinate_points from_angular_size from_angular_size_points
        to_angular_size_points save statistics spectral_profile spatial_profile photometry histogram pixel_value
        search_lines fit_gaussians close
        file_name directory header shape width height depth num_polarizations ndim polarizations unit restoring_beam
        rest_frequency is_spatial_reference spatial_matching is_spectral_reference spectral_matching
        is_raster_scaling_reference raster_scaling_matching offset_coordinates offset_center scale_bar mask masks axes
        channel polarization valid_wcs is_pv spectral_systems_supported spectral_coordinate_types_supported
        spectral_system spectral_coordinate spectral_axis
        """,
    "View": """
        make_active set_center zoom_to_size zoom_to_fit set_zoom_level view_index is_active center zoom_level view_bounds
        """,
    "DerivedImages": "images close_all",
    "MomentImages": "generate",
    "PvImages": "generate",
    "AnnularRegion": "set_inner_semi_axes set_axes inner_semi_axes wcs_inner_semi_axes",
    "HasRotationMixin": "set_rotation rotate rotation",
    "HasSemiAxesMixin": "set_semi_axes set_size semi_axes wcs_semi_axes size wcs_size",
    "HasSizeMixin": "scale set_line_style set_size line_width dash_length size wcs_size",
    "Region": """
        set_center translate set_control_point set_control_points set_name set_color lock unlock center_view export_to delete
        statistics spectral_profile spatial_profile photometry histogram fit_gaussians
        region_type center wcs_center control_points name color
        """,
    "CompassAnnotation": """
        set_size set_labels set_point_length set_label_offsets set_arrowheads_visible
        labels point_length label_offsets arrowheads_visible
        """,
    "HasFontMixin": "set_font font_size font_style font",
    "HasPointerMixin": "set_pointer_style pointer_width pointer_length",
    "EllipticalRegion": "as_polygon",
    "LineRegion": "as_polyline",
    "HasEndpointsMixin": "set_endpoints set_length endpoints wcs_endpoints length wcs_length",
    "PointAnnotation": "set_point_style point_shape point_width point_gap line_width",
    "HasVerticesMixin": "set_vertex set_vertices set_size set_center rotate center vertices wcs_vertices",
    "RectangularRegion": "set_corners as_polygon corners wcs_corners",
    "RegionSet": """
        owner list select get import_from export_to add_region add_point add_rectangle add_rectangle_from_corners add_ellipse
        add_annulus add_ellipse_from_size add_ellipse_from_corners add_polygon add_line add_polyline add_vector add_text
        add_compass add_ruler clear selected
        """,
    "RulerAnnotation": """
        set_auxiliary_lines_style set_text_offset auxiliary_lines_visible auxiliary_lines_dash_length text_offset
        """,
    "TextAnnotation": "set_text fit_to_text set_position text position is_cut_off",
    "Raster": """
        set_colormap set_scaling set_clip set_bias_and_contrast set_visible show hide
        colormap colormap_inverted num_steps scaling alpha gamma clip clip_rank clip_rule clip_region bias contrast visible
        """,
    "SessionRaster": "pixel_grid_visible pixel_grid_color",
    "Contours": """
        configure set_dash_mode set_thickness set_color set_colormap set_bias_and_contrast apply plot clear set_visible
        show hide applied levels smoothing_mode smoothing_factor dash_mode thickness color colormap bias contrast visible
        """,
    "VectorOverlay": """
        configure set_thickness set_intensity_range set_length_range set_rotation_offset set_color set_colormap
        set_bias_and_contrast apply plot clear set_visible show hide applied angular_source intensity_source
        pixel_averaging fractional_intensity threshold threshold_option debiasing intensity_range length_range
        rotation_offset thickness color colormap bias contrast visible
        """,
    "HasCustomColor": "set_color set_custom_color custom_color",
    "HasColor": "set_color color",
    "HasVisibility": "set_visible show hide visible",
    "HasWidth": "set_width width",
    "Beam": "position type color visible width set_position set_type set_color set_visible show hide set_width",
    "Colorbar": "set_interactive set_offset set_position interactive offset position",
    "ColorbarLabel": "text set_text",
    "HasCustomText": "set_custom_text custom_text",
    "HasFont": "set_font set_font_size font font_size",
    "HasRotation": "set_rotation rotation",
    "HasCustomPrecision": "set_precision set_custom_precision precision custom_precision",
    "ColorbarTicks": "set_density set_length density length",
    "Global": """
        set_tolerance set_coordinate_system set_labelling tolerance coordinate_system effective_coordinate_system labelling
        """,
    "Grid": "set_gap set_custom_gap gap custom_gap",
    "ImageWCSOverlay.ImageBeam": "set_width set_position set_type position type",
    "ImageWCSOverlay.ImageColorbar.ImageColorbarLabel": "set_text text",
    "ImageWCSOverlay.ImageTitle": "set_text text",
    "Labels": "set_text text",
    "Numbers": "set_format set_custom_format format custom_format",
    "SessionWCSOverlay": "set_publication_style global_settings",
    "Ticks": """
        set_density set_custom_density set_draw_on_all_edges set_minor_length set_major_length
        density custom_density draw_on_all_edges minor_length major_length
        """,
    "Title": "text set_text",
    "Animator": "play start stop state playing",
    "ChannelMap": """
        set_enabled enable disable set_start_channel set_channel_step set_grid set_labels set_label_font
        set_label_font_size set_label_color set_custom_label_color enabled image start_channel channels channel_step
        columns rows labels label_font label_font_size label_color custom_label_color
        """,
    "ColorBlending": """
        set_alphas add_layer delete_layer set_layer_image set_colormap_set describe set_raster_visible
        set_contour_visible set_vector_overlay_visible close
        file_name alphas depth raster_visible contour_visible vector_overlay_visible
        """,
    "Catalog": """
        describe plot set_style read_rows save select show_table show_scatter_plot show_histogram close
        name num_rows columns filters num_matching_rows num_drawn style shape selected_rows
        """,
    "ImageCatalogs": "list load add query",
    "ScaleBar": "delete length label",
    "Preferences": "all get",
}

_REFUSED_TEXT = {
    "It would connect to another CARTA. Use the tool connect.": {
        "Session": "attach from_env list_local_sessions interact start_and_interact create start_and_create close",
    },
    "It runs code or calls the internals of CARTA.": {
        "Session": "call_action get_value execute_js",
        "BasePathMixin": "call_action get_value macro",
        "ColorbarComponent": "call_action get_value",
    },
    "Use the tool change_preferences.": {"Session": "set_theme", "Preferences": "set reset"},
    "It would be stored as a preference of the user. Use change_preferences with pixelGridVisible or pixelGridColor.": {
        "SessionRaster": "set_pixel_grid_visible show_pixel_grid hide_pixel_grid set_pixel_grid_color set_pixel_grid",
    },
    "It changes settings, layouts or workspaces which stay after this session.": {
        "Session": "save_layout delete_layout delete_workspace default_timeout",
    },
    "It would give others access to the work of the user.": {"Session": "share_workspace"},
    "Use the tool take_screenshot or export_figure.": {
        "Session": "screenshot export_png export_svg export_pdf",
    },
    "Use the tools save_workspace and open_workspace.": {
        "Session": "save_workspace load_workspace export_workspace import_workspace"
    },
    "It hides messages from the user.": {"Session": "set_alerts_shown alerts_hidden"},
    "The server gives the name of the program itself.": {"Session": "introduce"},
    "It works only in Python.": {
        "Session": "smooth_profile fit_profile",
        "Image": "new",
        "View": "view_class",
        "Region": "region_class",
        "PvImages": "preview previews",
        "SessionWCSOverlay": "get palette_to_rgb",
        "ColorBlending": "layers",
        "Catalog": "to_astropy",
    },
}

NOT_REACHABLE = {
    "carta.generation.GenerationJob",
    "carta.generation.PvPreview",
    "carta.jobs.ScriptingJob",
    "carta.jobs.Job",
    "carta.color_blending.Layer",
    "carta.widgets.Widget",
}
"""Classes whose objects ``call_method`` never has. This is also so for all classes of the modules below."""
NOT_REACHABLE_MODULES = ("results", "fitting", "profiles", "lines", "export", "units", "browser", "backend", "token")

ALLOWED = {name: frozenset(text.split()) for name, text in _ALLOWED_TEXT.items()}
REFUSED = {
    (class_name, method): reason
    for reason, classes in _REFUSED_TEXT.items()
    for class_name, text in classes.items()
    for method in text.split()
}

SENDS_ONLINE = {
    ("Session", "search_vizier_tables"),
    ("Session", "search_lines"),
    ("Session", "open_hips_image"),
    ("Image", "search_lines"),
    ("ImageCatalogs", "query"),
}
"""Methods which send names, positions or frequencies to a service on the internet."""

PARTS = {
    "raster", "contours", "vectors", "regions", "wcs", "moments", "pv", "catalogs", "channel_map", "animator",
    "preferences", "scale_bar", "global_", "title", "grid", "border", "ticks", "axes", "numbers", "labels", "colorbar",
    "beam", "label", "gradient",
}  # fmt: skip
"""The attributes which ``part`` can name."""


class MethodRefused(Exception):
    """``call_method`` does not call this method. The message says why."""


def part_of(target: Any, part: str | None) -> Any:
    """The object with a dotted path such as ``"wcs.beam"`` below *target*."""
    for name in (part or "").split(".") if part else ():
        # The name comes from the outside, so it is checked before anything is read.
        if name not in PARTS:
            raise MethodRefused(f"There is no part {name!r}. Use search_capabilities to find the part.")
        try:
            target = getattr(target, name)
        except AttributeError:
            raise MethodRefused(f"This object has no part {name!r}. Use search_capabilities to find it.") from None
        if target is None:
            raise MethodRefused(f"This object has no {name} now.")
    return target


def _defining_class(cls: type, name: str) -> type | None:
    return next((base for base in cls.__mro__ if name in vars(base)), None)


def check_method(target: Any, name: str) -> tuple[str, str]:
    """Check that ``call_method`` may use a method or a property, and return the class which defines it and the name."""
    owner = None if name.startswith("_") else _defining_class(type(target), name)
    if owner is None:
        raise MethodRefused(f"{type(target).__name__} has no method {name!r}. Use search_capabilities to find it.")
    key = (owner.__qualname__, name)
    if key in REFUSED:
        raise MethodRefused(f"{name} cannot be called here. {REFUSED[key]}")
    if name not in ALLOWED.get(owner.__qualname__, ()) or not owner.__module__.startswith("carta."):
        raise MethodRefused(f"{name} cannot be called here.")
    return key


def member(clazz: type[enum.Enum], text: Any) -> Any:
    """The member of an enum for a name such as ``"viridis"``, ``"VIRIDIS"`` or ``"Colormap.VIRIDIS"``, or its value.

    Anything else is returned as it is, so that the method refuses it and lists the accepted values.
    """
    if not isinstance(text, str):
        return text
    wanted = re.sub(r"[\s-]+", "_", text.strip().removeprefix(f"{clazz.__name__}.")).casefold()
    for item in clazz:
        if item.name.casefold() == wanted or (
            isinstance(item.value, str) and item.value.casefold() == text.strip().casefold()
        ):
            return item
    return text


def _convert(validator: Any, value: Any) -> Any:
    if isinstance(validator, Constant):
        return member(validator.clazz, value)
    if isinstance(validator, Union):
        for option in validator.options:
            converted = _convert(option, value)
            if converted is not value:
                return converted
    elif isinstance(validator, IterableOf) and isinstance(value, list):
        converted = [_convert(validator.param, item) for item in value]
        if any(new is not old for new, old in zip(converted, value)):
            return converted
    return value


def _takes_local_path(validator: Any) -> bool:
    return isinstance(validator, LocalPath) or (
        isinstance(validator, Union) and any(_takes_local_path(option) for option in validator.options)
    )


def _with_objects(value: Any, objects: Any) -> Any:
    """Replace ``{"image_id": 1}``, ``{"region_id": 2}`` and ``{"catalog_id": 3}`` by the objects."""
    if isinstance(value, dict):
        if value and set(value) <= {"image_id", "region_id", "catalog_id"}:
            return objects(**value)
        return {key: _with_objects(item, objects) for key, item in value.items()}
    if isinstance(value, list):
        return [_with_objects(item, objects) for item in value]
    return value


def check_local_path(path: str, name: str = "path") -> str:
    """Refuse a path which depends on the folder in which the server runs, because the user does not know that folder."""
    path = os.path.expanduser(path)
    if not os.path.isabs(path):
        raise CartaValidationFailed(
            f"Give {name} as a full path, such as /Users/name/Desktop/figure.png, not {path!r}."
        )
    return path


def arguments_for(
    function: Any, path: str, arguments: dict[str, Any], objects: Any, local_paths: list[str] | None = None
) -> dict[str, Any]:
    """Convert the arguments of a call from JSON. *local_paths* gets the paths on the computer where this runs."""
    validators = _validators(function)
    if path in _FORWARDED:
        validators = {**_validators(_resolve(_FORWARDED[path])), **validators}
    converted = {}
    for name, value in arguments.items():
        validator = validators.get(name)
        value = _with_objects(value, objects)
        if isinstance(value, str) and _takes_local_path(validator):
            value = check_local_path(value, name)
            if local_paths is not None:
                local_paths.append(value)
        converted[name] = _convert(validator, value)
    return converted


def takes_wait(function: Any) -> bool:
    """Whether a method can return a job, for its progress and to cancel it."""
    return "wait" in inspect.signature(function).parameters


class Plain:
    """Convert results to plain JSON values, and cut long lists.

    Attributes
    ----------
    cut : list of string
        What was cut, in words.
    """

    def __init__(self, max_numbers: int = MAX_NUMBERS, max_items: int = MAX_ITEMS) -> None:
        self.max_numbers = max_numbers
        self.max_items = max_items
        self.cut: list[str] = []
        self._left = MAX_CHARACTERS

    def _text(self, text: str, path: str) -> str:
        most = min(MAX_TEXT, max(self._left, 0))
        self._left -= min(len(text), most)
        if len(text) > most:
            self.cut.append(f"{path} has {len(text)} characters; only the first {most} are here")
        return text[:most]

    def _is_full(self, done: int, total: int, path: str) -> bool:
        """Whether there is no room for the items of a list after the first *done*."""
        if self._left > 0:
            return False
        self.cut.append(f"The result is too long: {path} has only {done} of its {total} items here")
        return True

    def __call__(self, value: Any, path: str = "result") -> Any:
        """Return a value as a JSON value. *path* is its place in the result, for the notes about cut lists."""
        if isinstance(value, str) and not isinstance(value, enum.Enum):
            return self._text(value, path)
        self._left -= 8  # about the size of a number
        if value is None or isinstance(value, bool):
            return value
        if isinstance(value, enum.Enum):
            return value.name
        if hasattr(value, "tolist") and not isinstance(value, type):
            value = value.tolist()  # numpy
        if isinstance(value, int):
            return value
        if isinstance(value, float):
            return float(f"{value:.10g}") if math.isfinite(value) else None
        if isinstance(value, (datetime.datetime, datetime.date)):
            return value.isoformat()
        if isinstance(value, Image):
            return {"image_id": value.image_id}
        if isinstance(value, ColorBlending):
            return {"color_blending_id": value.color_blending_id}
        if isinstance(value, Region):
            return {"region_id": value.region_id}
        if isinstance(value, Catalog):
            return {"catalog_id": value.catalog_id}
        if isinstance(value, dict):
            items = list(value.items())
            if len(items) > 4 * self.max_items:
                self.cut.append(f"{path} has {len(items)} entries; only the first {4 * self.max_items} are here")
                items = items[: 4 * self.max_items]
            entries: dict[str, Any] = {}
            for key, item in items:
                if self._is_full(len(entries), len(items), path):
                    break
                name = str(key.name if isinstance(key, enum.Enum) else key)
                self._left -= len(name)
                entries[name] = self(item, f"{path}.{key}")
            return entries
        if isinstance(value, (list, tuple, set, frozenset, range)):
            values = list(value)
            are_numbers = all(item is None or isinstance(item, (int, float)) for item in values)
            limit = self.max_numbers if are_numbers else self.max_items
            if len(values) > limit:
                self.cut.append(f"{path} has {len(values)} items; only the first {limit} are here")
                values = values[:limit]
            converted: list[Any] = []
            for item in values:
                if self._is_full(len(converted), len(values), path):
                    break
                converted.append(self(item, f"{path}[]"))
            return converted
        if hasattr(value, "to_dict"):
            return self(value.to_dict(), path)
        if dataclasses.is_dataclass(value) and not isinstance(value, type):
            fields = {f.name: getattr(value, f.name) for f in dataclasses.fields(value) if not f.name.startswith("_")}
            return self(fields, path)
        if isinstance(value, View) or not hasattr(value, "__iter__"):
            return str(value)
        return self(list(value), path)


def _places() -> dict[str, list[tuple[str, str | None]]]:
    """Where the objects of each class are: the ``object`` and the ``part`` of ``call_method``, by the path of the class."""
    from .session import Session

    session = Session(0, None)
    places: dict[str, list[tuple[str, str | None]]] = {}

    def add(kind, part, target, *above):
        cls = type(target)
        places.setdefault(f"{cls.__module__}.{cls.__qualname__}", []).append((kind, part))
        for name, child in vars(target).items():
            # A part can refer to the object which it belongs to.
            is_new = not any(child is other for other in (target, *above))
            if name in PARTS and is_new and type(child).__module__.startswith("carta."):
                add(kind, f"{part}.{name}" if part else name, child, target, *above)

    add("session", None, session)
    add("image", None, Image(session, 0))
    places["carta.color_blending.ColorBlending"] = [("color_blending", None)]
    places["carta.catalog.Catalog"] = [("catalog", None)]
    places["carta.scale_bar.ScaleBar"] = [("image", "scale_bar")]
    return places


def _member_names(validator: Any) -> list[str] | None:
    """The names of the members which a parameter accepts, if it takes an enum."""
    if isinstance(validator, Constant):
        return [item.name for item in validator.clazz if item in validator.options]
    if isinstance(validator, Union):
        return next((names for option in validator.options if (names := _member_names(option))), None)
    return None


def _parameter_entries(function: Any, path: str, entry: dict[str, Any]) -> list[dict[str, Any]]:
    """What an AI program needs to know about the parameters of a method: more than the manifest, in fewer words."""
    if path in _FORWARDED:
        validators = {**_validators(_resolve(_FORWARDED[path])), **_validators(function)}
    else:
        validators = _validators(function)
    documented = _doc_section(function.__doc__, "Parameters")
    parameters = []
    for parameter in entry["parameters"]:
        name = parameter["name"]
        if name in ("wait", "timeout"):
            continue
        meaning = _plain(documented.get(name, ("", ""))[1]).replace("carta.constants.", "")
        result = {"name": name, "meaning": meaning}
        choices = _member_names(validators.get(name)) or parameter.get("choices")
        if choices:
            result["choices"] = choices
        elif "description" in parameter:
            result["accepts"] = parameter["description"]
        if parameter["required"]:
            result["required"] = True
        elif parameter.get("default") is not None:
            result["default"] = parameter["default"]
        parameters.append(result)
    return parameters


@functools.cache
def _entries() -> list[dict[str, Any]]:
    """Every method and property which ``call_method`` can use, with the place of its object."""
    places = _places()
    found: list[dict[str, Any]] = []
    regions: dict[tuple[str, str | None], dict[str, Any]] = {}
    for entry in capabilities():
        path, name = entry["object"], entry["name"]
        if entry["kind"] not in ("method", "property") or "deprecated" in entry:
            continue
        class_name = path.split(".", 2)[2]
        is_region = path.startswith("carta.region.") and class_name != "RegionSet"
        owner = _defining_class(_resolve(path), name)
        if owner is None or name not in ALLOWED.get(owner.__qualname__, ()):
            continue
        for kind, part in [("region", None)] if is_region else places.get(path, []):
            result: dict[str, Any] = {"object": kind}
            if part is not None:
                result["part"] = part
            result |= {"method": name, "summary": entry["summary"]}
            if is_region:
                # The classes of regions have most methods in common, so each method is listed once.
                key = (name, entry["summary"])
                if key in regions:
                    if "only_for" in regions[key]:
                        regions[key]["only_for"].append(class_name)
                    continue
                regions[key] = result
                if class_name != "Region":
                    result["only_for"] = [class_name]
            if entry["kind"] == "property":
                result["is_value"] = True
            else:
                result["parameters"] = _parameter_entries(getattr(_resolve(path), name), f"{path}.{name}", entry)
            if (owner.__qualname__, name) in SENDS_ONLINE:
                result["sends_online"] = True
            found.append(result)
    return found


def preferences_with(words: str, preferences: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    """The preferences which have all the words in their name or label, as the frontend gives them, for the result of a search."""
    found = []
    for name, item in preferences.items():
        # "regionLineWidth" has the words region, line and width.
        spaced = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", name)
        text = f"{name} {spaced} {item.get('label') or ''}"
        if not has_words(f"{text} preference", words):
            continue
        entry = {"name": name, "value": item["value"]}
        entry |= {key: item[key] for key in ("label", "accepts") if item.get(key)}
        if item["isSessionOnly"]:
            entry["is_for_this_session"] = True
        if item["scope"] != "session":
            entry["can_change"] = "only the user" if item["scope"] == "none" else "only with permanent=true"
        found.append(entry)
    return found


def _place_text(entry: dict[str, Any]) -> str:
    return " ".join([entry["object"], entry.get("part", ""), entry["method"]]).lower()


def _words(text: str) -> str:
    """A text for comparing: small letters, one space between the words, and one spelling of color."""
    return re.sub(r"[^a-z0-9]+", " ", text.lower()).replace("colour", "color").strip()


def has_words(text: str, words: str) -> bool:
    """Whether a text has all the words, or longer words with them."""
    text = _words(text)
    return all(word in text for word in _words(words).split())


def search(words: str) -> list[dict[str, Any]]:
    """The methods and properties which ``call_method`` can use and which have all the words, the best first. Do not change them."""
    wanted = _words(words).split()
    found = []
    for entry in _entries():
        place = _words(_place_text(entry))
        names = " ".join(p["name"] for p in entry.get("parameters", ()))
        text = f"{place} {_words(entry['summary'] + ' ' + names)}"
        if all(word in text for word in wanted):
            found.append((-sum(word in place for word in wanted), "is_value" in entry, len(place), entry))
    return [entry for *_, entry in sorted(found, key=lambda item: item[:3])]


def short_name(entry: dict[str, Any]) -> str:
    """The object, the part and the method of a search result, such as ``"image wcs.beam set_color"``."""
    return " ".join(part for part in (entry["object"], entry.get("part"), entry["method"]) if part)


def check_arguments(function: Any, arguments: dict[str, Any]) -> None:
    """Refuse unknown and missing arguments, with a list of the right ones."""
    parameters = {
        name: p
        for name, p in inspect.signature(function).parameters.items()
        if name not in ("self", "cls", "wait", "timeout") and not name.startswith("_")
    }
    unknown = [name for name in arguments if name not in parameters]
    missing = [name for name, p in parameters.items() if p.default is p.empty and name not in arguments]
    if not unknown and not missing:
        return
    problems = []
    if unknown:
        problems.append(f"There is no argument {', '.join(unknown)}.")
    if missing:
        problems.append(f"{', '.join(missing)} is needed.")
    names = [f"{name} (needed)" if p.default is p.empty else name for name, p in parameters.items()]
    problems.append(f"The arguments are: {', '.join(names)}." if names else "This method takes no arguments.")
    raise CartaValidationFailed(" ".join(problems))


REMOVES = {
    ("Region", "delete"): "region",
    ("Image", "close"): "image",
    ("ColorBlending", "close"): "color blending",
    ("Catalog", "close"): "catalog",
}
"""Methods which remove their object, with its kind in :obj:`carta.session.Session.added`."""
REMOVES_SEVERAL = {("RegionSet", "clear"): "region", ("DerivedImages", "close_all"): "image"}
"""Methods of a part which remove all objects of a kind."""
REMOVES_LINES = {("Contours", "clear"): "contours", ("VectorOverlay", "clear"): "vector overlay"}
"""Methods which remove the lines of an image."""
REMOVES_UNKNOWN = {("Session", "apply_layout"): "the layout of the widgets", ("ScaleBar", "delete"): "the scale bar"}
"""Methods which remove something of which CARTA does not say who made it."""


def _removed(session: Any, key: tuple[str, str], target: Any, arguments: dict[str, Any]) -> tuple[str, list[Any]]:
    """What a call would remove: the kind and the IDs."""
    if key in REMOVES:
        kind = REMOVES[key]
        return kind, [getattr(target, f"{kind.replace(' ', '_')}_id")]
    # Such as Region.as_polygon, which can replace the region
    if isinstance(target, Region) and arguments.get("delete"):
        return "region", [target.region_id]
    if key == ("RegionSet", "clear"):
        return "region", [region.region_id for region in target.list()]
    if key in REMOVES_SEVERAL:
        return "image", [image.image_id for image in target.images()]
    if key in REMOVES_LINES:
        return REMOVES_LINES[key], [target.image.image_id] if target.applied else []
    if key[0] == "Session" and arguments.get("append") is False:
        return "image", [image.image_id for image in session.images()]
    return "", []


def check_removal(session: Any, method: str, target: Any, arguments: dict[str, Any]) -> None:
    """Refuse to remove what the user has made or changed. What only scripts have made can be removed.

    The defaults of the arguments count too. Every tool which can remove something uses this check.
    """
    function = getattr(type(target), method)
    arguments = {
        **{name: p.default for name, p in inspect.signature(function).parameters.items() if p.default is not p.empty},
        **arguments,
    }
    key = check_method(target, method)
    if key in REMOVES_UNKNOWN:
        users = REMOVES_UNKNOWN[key]
    else:
        kind, ids = _removed(session, key, target, arguments)
        if not ids:
            return
        added = {(item.kind, item.id) for item in session.added() if item.kept_because is None}
        ids = [str(id) for id in ids if (kind, id) not in added]
        if not ids:
            return
        users = f"{kind} {', '.join(ids)}"
    raise MethodRefused(
        f"This would remove what the user has made, opened or changed: {users}. "
        "Ask the user first. Then give remove_work_of_user=true."
    )
