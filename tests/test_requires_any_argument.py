import inspect

import pytest

from carta.constants import RegionType as RT
from carta.region import Region
from carta.util import CartaValidationFailed
from carta.validation import requires_any_argument, validate, Number, all_optional


SESSION_AND_IMAGE_SETTERS = [
    (lambda session, image: image.raster, "set_scaling"),
    (lambda session, image: image.raster, "set_clip"),
    (lambda session, image: image.raster, "set_bias_and_contrast"),
    (lambda session, image: session.raster, "set_pixel_grid"),
    (lambda session, image: image.contours, "configure"),
    (lambda session, image: image.contours, "set_bias_and_contrast"),
    (lambda session, image: image.contours, "plot"),
    (lambda session, image: image.vectors, "configure"),
    (lambda session, image: image.vectors, "set_intensity_range"),
    (lambda session, image: image.vectors, "set_bias_and_contrast"),
    (lambda session, image: image.vectors, "plot"),
    (lambda session, image: session.wcs.numbers, "set_format"),
    (lambda session, image: session.wcs.labels, "set_text"),
    (lambda session, image: session.wcs.ticks, "set_density"),
    (lambda session, image: session.wcs.grid, "set_gap"),
    (lambda session, image: session.wcs.beam, "set_position"),
    (lambda session, image: image.wcs.beam, "set_position"),
]

REGION_SETTERS = [
    (RT.LINE, "set_line_style"),
    (RT.LINE, "set_endpoints"),
    (RT.ANNTEXT, "set_font"),
    (RT.ANNVECTOR, "set_pointer_style"),
    (RT.RECTANGLE, "set_corners"),
    (RT.ANNPOINT, "set_point_style"),
    (RT.ANNCOMPASS, "set_labels"),
    (RT.ANNCOMPASS, "set_label_offsets"),
    (RT.ANNCOMPASS, "set_arrowheads_visible"),
    (RT.ANNRULER, "set_auxiliary_lines_style"),
    (RT.ANNRULER, "set_text_offset"),
]


@pytest.fixture
def no_requests(mocker, session):
    call_action = mocker.patch.object(session, "call_action")
    get_value = mocker.patch.object(session, "get_value")
    yield
    call_action.assert_not_called()
    get_value.assert_not_called()


@pytest.mark.parametrize("get_object,method_name", SESSION_AND_IMAGE_SETTERS)
def test_setter_without_arguments_raises(session, image, no_requests, get_object, method_name):
    obj = get_object(session, image)
    with pytest.raises(CartaValidationFailed, match=rf"{method_name}\(\) was called without any of its parameters"):
        getattr(obj, method_name)()


@pytest.mark.parametrize("get_object,method_name", SESSION_AND_IMAGE_SETTERS)
def test_setter_with_explicit_none_arguments_raises(session, image, no_requests, get_object, method_name):
    obj = get_object(session, image)
    method = getattr(obj, method_name)
    names = list(inspect.signature(method).parameters)
    assert names
    with pytest.raises(CartaValidationFailed, match="was called without any of its parameters"):
        method(**{name: None for name in names if name != "image_ids"})


@pytest.mark.parametrize("region_type,method_name", REGION_SETTERS)
def test_region_setter_without_arguments_raises(image, no_requests, region_type, method_name):
    reg = Region.region_class(region_type)(image.regions, 0)
    with pytest.raises(CartaValidationFailed, match=rf"{method_name}\(\) was called without any of its parameters"):
        getattr(reg, method_name)()


def test_session_beam_set_position_ignores_image_ids(session, no_requests):
    with pytest.raises(CartaValidationFailed, match="Pass at least one of: position_x, position_y."):
        session.wcs.beam.set_position(image_ids=[0])


class Example:
    @requires_any_argument()
    @validate(*all_optional(Number(), Number()))
    def set_values(self, first=None, second=None):
        """Set values.

        Parameters
        ----------
        first : {0}
            The first value.
        second : {1}
            The second value.
        """
        return first, second


def test_requires_any_argument_message_names_class_and_parameters():
    with pytest.raises(CartaValidationFailed) as error:
        Example().set_values()
    assert str(error.value) == (
        "Example.set_values() was called without any of its parameters, so it would change nothing. "
        "Pass at least one of: first, second."
    )


def test_requires_any_argument_passes_through_when_one_argument_is_given():
    assert Example().set_values(second=2) == (None, 2)
    assert Example().set_values(0) == (0, None)


def test_requires_any_argument_keeps_validation_and_docstring():
    with pytest.raises(CartaValidationFailed, match="Invalid function parameter"):
        Example().set_values("not a number")
    assert "first : *a finite number or* ``None``" in Example.set_values.__doc__


def test_requires_any_argument_leaves_wrong_arguments_to_python():
    with pytest.raises(TypeError):
        Example().set_values(1, 2, 3)
