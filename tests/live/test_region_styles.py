"""Live tests of the styles of regions and annotations, and of what CARTA refuses."""

import pytest

from carta.constants import AnnotationFont, CoordinateType, FileType, PointShape
from carta.util import CartaValidationFailed

pytestmark = pytest.mark.live


def test_line_style(session):
    region = session.open_image("image.fits").regions.add_rectangle((20, 20), (10, 10))
    region.set_line_style(10, 50)
    assert (region.line_width, region.dash_length) == (10, 50)
    with pytest.raises(CartaValidationFailed, match="from 0.5 to 10") as e:
        region.set_line_style(line_width=10.5, dash_length=1)
    # Nothing changes when one of the values is refused.
    assert e.value.parameter == "line_width" and (region.line_width, region.dash_length) == (10, 50)


def test_annotation_styles(session):
    regions = session.open_image("image.fits").regions
    text = regions.add_text((20, 20), (10, 10), "text")
    text.set_font(AnnotationFont.TIMES, 100)
    assert (text.font, text.font_size) == (AnnotationFont.TIMES, 100)
    point = regions.add_point((20, 20), annotation=True)
    point.set_point_style(PointShape.CROSS, 50)
    assert (point.point_shape, point.point_width) == (PointShape.CROSS, 50)
    vector = regions.add_line((5, 5), (20, 20), annotation=True)
    with pytest.raises(CartaValidationFailed) as e:
        text.set_font(font_size=101)
    assert e.value.parameter == "font_size" and text.font_size == 100
    assert vector is not None


def test_crosshairs(session):
    point = session.open_image("image.fits").regions.add_point((20, 20), annotation=True)
    width = point.point_width
    point.set_point_style(PointShape.CROSSHAIR)
    # The usual width of a crosshair, because that of the other shapes is too small for it
    assert (point.point_shape, point.point_width, point.point_gap) == (PointShape.CROSSHAIR, 80, 33)
    point.set_point_style(PointShape.CROSSHAIR_LOWER_LEFT, 200, 90, line_width=3)
    assert (point.point_shape, point.point_width, point.point_gap) == (PointShape.CROSSHAIR_LOWER_LEFT, 200, 90)
    assert point.line_width == 3
    # Another crosshair keeps the width.
    point.set_point_style(PointShape.CROSSHAIR_UPPER_RIGHT)
    assert point.point_width == 200
    for refused in ({"point_gap": 9}, {"point_gap": 91}, {"point_width": 201}, {"line_width": 11}):
        with pytest.raises(CartaValidationFailed) as e:
            point.set_point_style(PointShape.CIRCLE, **refused)
        assert [e.value.parameter] == list(refused)
    assert (point.point_shape, point.point_width, point.point_gap) == (PointShape.CROSSHAIR_UPPER_RIGHT, 200, 90)
    point.set_point_style(PointShape.CIRCLE)
    assert point.point_width == width


@pytest.mark.parametrize("coordinates", list(CoordinateType))
@pytest.mark.parametrize("file_type, name", [(FileType.CRTF, "crosshairs.crtf"), (FileType.DS9_REG, "crosshairs.reg")])
def test_crosshairs_in_a_region_file(session, live_data, request, file_type, name, coordinates):
    request.addfinalizer(lambda: (live_data / name).unlink(missing_ok=True))
    image = session.open_image("image.fits")
    shapes = [shape for shape in PointShape if shape.name.startswith("CROSSHAIR")]
    assert len(shapes) == 5
    styles = []
    for i, shape in enumerate(shapes):
        point = image.regions.add_point((10 + i, 20), annotation=True)
        point.set_point_style(shape, 60 + i, 40 + i, 2 + i)
        styles.append((shape, 60 + i, 40 + i, 2 + i))
    image.regions.export_to(name, coordinates, file_type)
    image.regions.clear()
    image.regions.import_from(name)
    points = sorted(image.regions.list(), key=lambda point: point.center[0])
    assert [(p.point_shape, p.point_width, p.point_gap, p.line_width) for p in points] == styles
    for i, point in enumerate(points):
        assert point.center == pytest.approx((10 + i, 20), abs=1e-3)


def test_compass_and_ruler(session):
    regions = session.open_image("image.fits").regions
    compass = regions.add_compass((20, 20), 10)
    compass.set_label_offsets((1, 50), (-50, 4))
    assert compass.label_offsets == ((1, 50), (-50, 4))
    compass.set_labels(east_label="East")
    assert compass.labels[1] == "East"
    with pytest.raises(CartaValidationFailed) as e:
        compass.set_label_offsets((1, 2), (51, 4))
    assert e.value.parameter == "east_offset" and compass.label_offsets == ((1, 50), (-50, 4))
    ruler = regions.add_ruler((5, 5), (20, 20))
    ruler.set_text_offset(offset_y=7)
    assert ruler.text_offset == (0, 7)
    ruler.set_auxiliary_lines_style(False, 50)
    assert (ruler.auxiliary_lines_visible, ruler.auxiliary_lines_dash_length) == (False, 50)
    with pytest.raises(CartaValidationFailed) as e:
        ruler.set_text_offset(1, 51)
    assert e.value.parameter == "offset_y" and ruler.text_offset == (0, 7)
