"""Live tests of images with more axes than CARTA shows at once, or with axes in another order.

Each pixel says where it is: its value has one digit for each axis (see :obj:`STEP`).
"""

import json
from datetime import datetime, timedelta, timezone

import pytest

from carta.constants import Moment, PanelMode, Polarization, SpectralType
from carta.util import CartaActionFailed, CartaValidationFailed

np = pytest.importorskip("numpy")
fits = pytest.importorskip("astropy.io.fits")

pytestmark = pytest.mark.live

SIZE = {"RA": 7, "DEC": 6, "FREQ": 5, "STOKES": 4, "TIME": 3}
STEP = {"RA": 1, "DEC": 10, "FREQ": 100, "STOKES": 1000, "TIME": 10000}
CARDS = {
    "RA": ("RA---SIN", 150, -1e-4, "deg"),
    "DEC": ("DEC--SIN", 2, 1e-4, "deg"),
    "FREQ": ("FREQ", 1.4e9, 1e6, "Hz"),
    "STOKES": ("STOKES", 1, 1, ""),
    "TIME": ("TIME", 0, 3600, "s"),
}
MJD = 61353
"""The start of the times, 2026-11-09."""
START = datetime(2026, 11, 9, tzinfo=timezone.utc)
CUBE = ("RA", "DEC", "FREQ", "STOKES", "TIME")


def pixels(axes):
    """The value of each pixel, with the axes in the order of numpy."""
    shape = [SIZE[axis] for axis in axes]
    return np.sum([index * STEP[axis] for axis, index in zip(axes, np.indices(shape))], axis=0).T.astype("f4")


@pytest.fixture
def write(live_data, request):
    """Write a FITS image with some axes, in this order."""

    def func(name, axes, **cards):
        header = fits.Header()
        for i, axis in enumerate(axes, 1):
            kind, value, step, unit = CARDS[axis]
            header[f"CTYPE{i}"], header[f"CRVAL{i}"], header[f"CDELT{i}"] = kind, value, step
            header[f"CRPIX{i}"], header[f"CUNIT{i}"] = 1, unit
        header.update({"BUNIT": "Jy/beam", "SPECSYS": "LSRK", "RESTFRQ": 1.4e9, "TIMESYS": "UTC", **cards})
        path = live_data / name
        request.addfinalizer(lambda: path.unlink(missing_ok=True))
        fits.writeto(path, pixels(axes), header, overwrite=True)
        return name

    return func


@pytest.fixture
def cube(write):
    return write("saved_five_axes.fits", CUBE, MJDREFI=MJD)


@pytest.fixture(autouse=True)
def needs_axes(session):
    """Skip the tests if the backend does not know the axes."""
    try:
        session.file_axes("image.fits")
    except CartaActionFailed as e:
        if e.reason == "unsupported_image":
            pytest.skip("this backend does not choose axes")
        raise


# FIVE AXES


def test_axes_of_a_cube_with_times(session, cube):
    names = ["ra", "dec", "frequency", "polarization", "time"]
    roles = ["x", "y", "channel", "polarization", None]
    axes = session.file_axes(cube)
    assert [axis.name for axis in axes] == names
    assert [axis.role for axis in axes] == roles
    assert [axis.length for axis in axes] == list(SIZE.values())
    image = session.open_image(cube)
    assert image.axes == axes
    assert image.shape == (4, 5, 6, 7)
    assert image.times() == tuple(START + timedelta(hours=i) for i in range(3))
    assert image.axis_values("time") == (0, 3600, 7200)


def test_another_time_changes_everything_that_is_calculated(session, cube):
    image = session.open_image(cube)
    assert image.pixel_value(3, 2, channel=4, polarization=Polarization.Q).value == 1423
    assert image.set_axis_index("time", 2) == 2
    assert image.axes[-1].index == 2
    value = image.pixel_value(3, 2, channel=4, polarization=Polarization.Q)
    assert (value.value, value.axis_indices) == (21423, {"time": 2})

    region = image.regions.add_point((3, 2))
    profile = image.spectral_profile(region)
    assert list(profile.y) == [20023, 20123, 20223, 20323, 20423]
    assert profile.axis_indices == {"time": 2}

    [moment] = image.moments.generate([Moment.MAX]).values()
    assert moment.pixel_value(3, 2).value == 20423

    # Each time has its own pixels, also when it was shown before.
    image.make_active()
    image.set_axis_index("time", 0)
    assert image.pixel_value(3, 2, channel=0, polarization=Polarization.I).value == 23
    assert list(image.spectral_profile(region).y) == [23, 123, 223, 323, 423]


def test_choose_a_time_by_its_date_or_value(session, cube):
    image = session.open_image(cube, axis_indices={"time": 1})
    assert image.axes[-1].index == 1
    assert image.set_axis_index("time", time="2026-11-09T01:50") == 2
    assert image.set_axis_index("TIME", value="1.1 h") == 1
    assert image.set_axis_index("time", value=0) == 0
    with pytest.raises(CartaValidationFailed, match="outside of the axis 'time'"):
        image.set_axis_index("time", time="2026-11-10")
    with pytest.raises(CartaValidationFailed, match="from 0 to 2") as error:
        image.set_axis_index("time", 3)
    assert error.value.parameter == "index"
    with pytest.raises(CartaValidationFailed, match="uses it for the channels") as error:
        image.set_axis_index("frequency", 1)
    assert error.value.parameter == "axis"
    assert image.axes[-1].index == 0


@pytest.mark.parametrize(
    "ranges, times", [(None, [0, 1, 2]), ({"time": (1, 2)}, [1, 2]), ({"time": range(0, 3, 2)}, [0, 2]), ("now", [1])]
)
def test_save_some_of_the_times(session, cube, live_data, request, ranges, times):
    path = live_data / "saved_times.fits"
    request.addfinalizer(lambda: path.unlink(missing_ok=True))
    image = session.open_image(cube, axis_indices={"time": 1})
    image.save(path.name, axis_ranges={"time": "current"} if ranges == "now" else ranges, overwrite=True)
    saved, header = fits.getdata(path, header=True)
    assert saved.shape == (len(times), 4, 5, 6, 7)
    assert np.array_equal(saved, pixels(CUBE)[times])
    # The first pixel that is left has its own time.
    first = header["CRVAL5"] + (1 - header["CRPIX5"]) * header["CDELT5"]
    assert first == pytest.approx(3600 * times[0])


def test_times_as_channels(session, cube):
    image = session.open_image(cube, axes={"channel": "time"}, axis_indices={"frequency": 3})
    assert [axis.role for axis in image.axes] == ["x", "y", None, "polarization", "channel"]
    assert image.shape == (4, 3, 6, 7)
    image.set_channel(2)
    assert image.pixel_value(1, 5).value == 20351
    light_curve = image.spectral_profile(image.regions.add_point((1, 5)))
    assert list(light_curve.y) == [351, 10351, 20351]
    assert light_curve.axis_indices == {"frequency": 3}
    image.set_axis_index("frequency", value="1.4 GHz")
    assert image.pixel_value(1, 5, channel=1).value == 10051
    with pytest.raises(CartaValidationFailed):
        image.set_channel(frequency="1.4 GHz")


# OTHER ORDERS


def test_frequency_against_time(session, cube):
    axes = {"x": "frequency", "y": "time"}
    image = session.open_image(cube, axes=axes, axis_indices={"ra": 4, "dec": 5})
    assert (image.width, image.height, image.depth) == (5, 3, 1)
    assert image.pixel_value(2, 1, polarization=Polarization.U).value == 12254
    assert image.statistics().axis_indices == {"ra": 4, "dec": 5}
    image.set_axis_index("ra", 0)
    assert image.pixel_value(2, 1, polarization=Polarization.I).value == 10250


def test_time_against_frequency(session, cube):
    # The first shown axis comes after the second one in the file.
    image = session.open_image(cube, axes={"x": "time", "y": "frequency"})
    assert (image.width, image.height) == (3, 5)
    assert image.pixel_value(1, 2).value == 10200


@pytest.mark.parametrize("order", [("FREQ", "RA", "DEC"), ("RA", "FREQ", "DEC"), ("DEC", "RA", "FREQ")])
def test_cubes_in_another_order(session, write, order):
    name = write("saved_order.fits", order)
    image = session.open_image(name, axes={"x": "ra", "y": "dec", "channel": "frequency"})
    assert image.shape == (5, 6, 7)
    assert image.pixel_value(3, 2, channel=4).value == 423
    assert list(image.spectral_profile(image.regions.add_point((3, 2))).y) == [23, 123, 223, 323, 423]
    axis = image.spectral_axis
    assert axis.spectral_type == SpectralType.FREQ
    assert axis.values == pytest.approx([1.4, 1.401, 1.402, 1.403, 1.404])
    [x, y] = image.to_world_coordinate_points([(0, 0)])[0]
    assert x and y


def test_a_choice_that_cannot_be_made_closes_nothing(session, cube):
    image = session.open_image(cube)
    with pytest.raises(CartaValidationFailed, match="The axes are: ra, dec, frequency, polarization, time") as error:
        session.open_image(cube, append=False, axes={"x": "energy"})
    assert error.value.parameter == "axes"
    assert session.images() == [image]


# TIMES


def test_times_without_a_start(session, write):
    image = session.open_image(write("saved_no_start.fits", ("RA", "DEC", "TIME")))
    assert image.axes[-1].role == "channel"
    assert image.axis_values("time") == (0, 3600, 7200)
    with pytest.raises(CartaValidationFailed, match="does not say when the times"):
        image.times()

    fixed = session.open_image(write("saved_no_start_4.fits", ("RA", "DEC", "FREQ", "TIME")))
    assert fixed.set_axis_index("time", value="2 h") == 2
    assert fixed.pixel_value(3, 2, channel=1).value == 20123
    with pytest.raises(CartaValidationFailed, match="does not say when the times"):
        fixed.set_axis_index("time", time="2026-11-09")


# ZARR

XRADIO_DIMENSIONS = ["time", "frequency", "polarization", "l", "m"]
UNEVEN_TIMES = [0, 60, 7200]


def write_array(folder, name, values, dimensions, **attributes):
    """Write an array of a Zarr store without compression, in one chunk."""
    values = np.asarray(values)
    data_type = {"f": f"float{values.itemsize * 8}", "U": None}[values.dtype.kind] or {
        "name": "fixed_length_utf32",
        "configuration": {"length_bytes": values.itemsize},
    }
    chunk = folder / name / "c" / "/".join("0" * values.ndim)
    chunk.parent.mkdir(parents=True)
    chunk.write_bytes(values.tobytes())
    metadata = {
        "zarr_format": 3,
        "node_type": "array",
        "shape": values.shape,
        "data_type": data_type,
        "chunk_grid": {"name": "regular", "configuration": {"chunk_shape": values.shape}},
        "chunk_key_encoding": {"name": "default", "configuration": {"separator": "/"}},
        "fill_value": "" if values.dtype.kind == "U" else 0.0,
        "codecs": [{"name": "bytes", "configuration": {"endian": "little"}}],
        "attributes": attributes,
        "dimension_names": dimensions,
    }
    (folder / name / "zarr.json").write_text(json.dumps(metadata))


@pytest.fixture(scope="module")
def xradio_image(live_data):
    """An image of the XRADIO schema with uneven times, and another beam for each time."""
    degree, arcsec = np.pi / 180, np.pi / 180 / 3600
    folder = live_data / "saved_times.zarr"
    folder.mkdir()
    direction = {"data": [150 * degree, 2 * degree], "attrs": {"frame": "icrs", "units": "rad"}}
    pole = {"data": [180 * degree, 0.0], "attrs": {"frame": "native_projection", "units": "rad"}}
    system = {
        "projection": "SIN",
        "projection_parameters": [0.0, 0.0],
        "reference_direction": direction,
        "native_pole_direction": pole,
        "pixel_coordinate_transformation_matrix": [[1.0, 0.0], [0.0, 1.0]],
    }
    attributes = {
        "schema_version": "0.0.2",
        "type": "image_dataset",
        "coordinate_system_info": system,
        "data_groups": {"base": {"sky": "SKY"}},
    }
    (folder / "zarr.json").write_text(
        json.dumps({"zarr_format": 3, "node_type": "group", "attributes": attributes}),
    )
    hertz = {"data": 1.4e9, "attrs": {"units": "Hz"}}
    write_array(folder, "l", (3.0 - np.arange(7)) * arcsec, ["l"])
    write_array(folder, "m", (np.arange(6) - 2.0) * arcsec, ["m"])
    write_array(
        folder,
        "frequency",
        1.4e9 + 1e6 * np.arange(5),
        ["frequency"],
        units="Hz",
        frame="lsrk",
        rest_frequency=hertz,
        reference_frequency=hertz,
    )
    write_array(folder, "velocity", -299792458 * 1e6 / 1.4e9 * np.arange(5), ["frequency"], units="m/s")
    write_array(folder, "polarization", np.array(["I", "Q", "U", "V"]), ["polarization"])
    times = START.timestamp() + np.array(UNEVEN_TIMES, float)
    write_array(folder, "time", times, ["time"], units="s", scale="utc", format="unix")
    write_array(folder, "beam_params_label", np.array(["major", "minor", "pa"]), ["beam_params_label"])
    beams = np.zeros((3, 5, 4, 3))
    beams[..., 0] = (np.arange(3) + 3)[:, None, None] * arcsec
    beams[..., 1] = 2 * arcsec
    dimensions = ["time", "frequency", "polarization", "beam_params_label"]
    write_array(folder, "BEAM", beams, dimensions, units="rad")
    order = ("TIME", "FREQ", "STOKES", "RA", "DEC")
    grid = np.indices([SIZE[axis] for axis in order])
    values = np.sum([index * STEP[axis] for axis, index in zip(order, grid)], axis=0)
    write_array(
        folder, "SKY", values.astype("f4"), XRADIO_DIMENSIONS, type="sky", units="Jy/beam", beam_fit_params="BEAM"
    )
    return folder.name


def test_uneven_times(session, xradio_image):
    image = session.open_image(xradio_image)
    assert [axis.name for axis in image.axes] == ["ra", "dec", "frequency", "polarization", "time"]
    expected = [START + timedelta(seconds=seconds) for seconds in UNEVEN_TIMES]
    for found, time in zip(image.times(), expected, strict=True):
        assert abs(found - time) < timedelta(milliseconds=1)
    # The middle of the axis is near the second time, and not between the others.
    assert image.set_axis_index("time", time=START + timedelta(minutes=50)) == 1
    assert image.set_axis_index("time", time=START + timedelta(minutes=70)) == 2
    assert image.pixel_value(3, 2, channel=1, polarization=Polarization.V).value == 23123


def test_each_time_has_its_own_beam(session, xradio_image):
    image = session.open_image(xradio_image)
    sizes = []
    for index in range(3):
        image.set_axis_index("time", index)
        sizes.append(image.restoring_beam.major)
    assert sizes == pytest.approx([3, 4, 5])


# ANIMATIONS


@pytest.fixture
def quick(session):
    """Play with the highest frame rate, and keep the settings of the animator."""
    state = session.animator.state
    yield {"frame_rate": 15}
    settings = {"step": state.step, "frame_rate": state.frame_rate, "play_mode": state.play_mode}
    session.open_image("cube.fits")
    session.animator.start("channel", **settings)
    session.animator.stop()


def test_play_an_axis_with_a_slider(session, cube, quick):
    axes = {"x": "ra", "y": "dec", "channel": None}
    image = session.open_image(cube, axes=axes, axis_indices={"frequency": 4, "time": 1})
    state = session.animator.play("frequency", timeout=30, **quick)
    assert (state.playing, state.mode, state.axis_indices) == (False, "frequency", {"frequency": 4, "time": 1})
    assert image.pixel_value(3, 2).value == 10423
    state = session.animator.play("FREQ", play_mode="backward", timeout=30, **quick)
    assert state.axis_indices["frequency"] == 0
    assert image.pixel_value(3, 2).value == 10023
    state = session.animator.play("frequency", play_mode="bouncing", step=2, timeout=30, **quick)
    assert state.axis_indices["frequency"] == 0


def test_play_the_times_of_an_image(session, cube, quick):
    image = session.open_image(cube)
    state = session.animator.play("time", timeout=30, **quick)
    assert (state.mode, state.axis_indices) == ("time series", {"time": 2})
    assert image.pixel_value(3, 2).value == 20023
    job = session.animator.start("time", **quick)
    assert session.animator.playing
    session.animator.stop()
    job.wait(timeout=10)


@pytest.mark.parametrize(
    "mode, hint", [("ra", "it is shown"), ("spectral", "the channels"), ("energy", "There is no axis")]
)
def test_play_an_axis_without_a_slider(session, cube, mode, hint):
    session.open_image(cube)
    with pytest.raises(CartaValidationFailed, match=hint) as error:
        session.animator.play(mode)
    assert error.value.parameter == "mode"


@pytest.mark.parametrize("mode", [PanelMode.SINGLE, PanelMode.MULTIPLE])
def test_play_a_time_series_of_images_and_a_cube(session, write, live_data, request, quick, mode):
    # The times of the cube lie around that of the second image: first, cube 0, cube 1, second, cube 2.
    images = {}
    for name, value, minutes in (("first", 7001, -60), ("second", 7002, 90)):
        path = live_data / f"saved_{name}.fits"
        request.addfinalizer(lambda path=path: path.unlink(missing_ok=True))
        header = fits.Header({"MJD-OBS": MJD + minutes / 1440, "TIMESYS": "UTC"})
        fits.writeto(path, np.full((6, 7), value, "f4"), header, overwrite=True)
        images[name] = session.open_image(path.name, append=True)
    images["cube"] = session.open_image(
        write("saved_times.fits", ("RA", "DEC", "FREQ", "TIME"), MJDREFI=MJD), append=True
    )
    names = {image.image_id: name for name, image in images.items()}
    # The order in the list does not matter.
    session.set_time_series([images["cube"], images["second"], images["first"]])
    request.addfinalizer(lambda: session.set_time_series([]))
    assert session.time_series == [images["first"], images["cube"], images["second"]]
    steps = session.time_series_steps
    assert [(names[step.image.image_id], step.index) for step in steps] == [
        ("first", None),
        ("cube", 0),
        ("cube", 1),
        ("second", None),
        ("cube", 2),
    ]
    for step, minutes in zip(steps, (-60, 0, 60, 90, 120), strict=True):
        assert abs(step.time - START - timedelta(minutes=minutes)) < timedelta(milliseconds=1)
    session.set_viewer_mode(mode)
    request.addfinalizer(lambda: session.set_viewer_mode(PanelMode.MULTIPLE))
    with pytest.raises(CartaValidationFailed, match="belongs to a time series"):
        session.animator.play("time")

    def end(**settings):
        state = session.animator.play("time series", timeout=30, **quick, **settings)
        image = images[names[state.image_id]]
        return names[image.image_id], state.axis_indices, image.pixel_value(0, 0).value

    assert end() == ("cube", {"time": 2}, 20000)
    assert end(play_mode="backward") == ("first", {}, 7001)

    # One round, as they are shown from the first image on
    order = [("first", None), ("cube", 0), ("cube", 1), ("second", None), ("cube", 2)]
    job = session.animator.start("time series", step=1, frame_rate=2, play_mode="forward")
    shown = []
    while shown.count(order[0]) < 2 or shown[-1] != order[0]:
        state = session.animator.state
        place = (names[state.image_id], state.axis_indices.get("time"))
        if not shown or shown[-1] != place:
            shown.append(place)
    session.animator.stop()
    job.wait(timeout=10)
    shown = shown[shown.index(order[0]) : -1]
    assert shown == order


def test_time_series_of_images_without_times(session, write, cube):
    dated = session.open_image(cube)
    session.set_time_series([dated])
    for name in ("image.fits", write("saved_no_start.fits", ("RA", "DEC", "FREQ", "TIME"))):
        image = session.open_image(name, append=True)
        with pytest.raises(CartaValidationFailed, match=name) as error:
            session.set_time_series([dated, image])
        assert error.value.parameter == "images"
        assert session.time_series == [dated]
    session.set_time_series([])
    assert session.time_series == []
