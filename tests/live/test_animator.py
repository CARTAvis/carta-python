"""Live tests of the animator."""

import time

import pytest

from carta.constants import Polarization
from carta.jobs import JobStatus
from carta.util import CartaActionFailed, CartaJobCancelled, CartaValidationFailed

pytestmark = pytest.mark.live


@pytest.fixture
def animator(session):
    yield session.animator
    session.animator.stop()


def test_play_a_range_once(session, animator, tmp_path):
    cube = session.open_image("cube.fits")
    start = time.monotonic()
    state = animator.play("channel", channels=(2, 8), step=1, frame_rate=10, play_mode="forward", timeout=20)
    assert time.monotonic() - start > 0.4
    assert not state.playing and state.channel == cube.channel == 8
    # The export after the animation shows the last channel, as when the script sets it.
    after = session.export_png(tmp_path / "after.png")
    cube.set_channel(3)
    session.export_png(tmp_path / "other.png")
    cube.set_channel(8)
    session.export_png(tmp_path / "set.png")
    assert after.width > 0
    assert (tmp_path / "after.png").read_bytes() == (tmp_path / "set.png").read_bytes()
    assert (tmp_path / "after.png").read_bytes() != (tmp_path / "other.png").read_bytes()


@pytest.mark.parametrize("play_mode,end", [("backward", 2), ("bouncing", 2), ("blink", 8)])
def test_play_modes(session, animator, play_mode, end):
    cube = session.open_image("cube.fits")
    animator.play(channels=(2, 8), step=3, frame_rate=15, play_mode=play_mode, timeout=20)
    assert cube.channel == end


def test_start_and_stop(session, animator):
    cube = session.open_image("cube.fits")
    cube.set_channel(5)
    job = animator.start("channel", channels=(1, 14), step=1, frame_rate=10, play_mode="forward")
    seen = set()
    end = time.monotonic() + 5
    while len(seen) < 4 and time.monotonic() < end:
        state = animator.state
        assert state.playing
        seen.add(state.channel)
        time.sleep(0.05)
    assert len(seen) >= 4 and all(1 <= channel <= 14 for channel in seen)
    for refused in (animator.start, lambda: cube.contours.plot(levels=[0.2])):
        with pytest.raises(CartaActionFailed) as e:
            refused()
        assert e.value.reason == "animation_running"
    state = animator.stop()
    assert not state.playing and cube.channel == state.channel
    job.wait(timeout=5)
    assert job.status == JobStatus.DONE
    # Everything works again.
    cube.contours.plot(levels=[0.2], timeout=10)


def test_an_animation_which_is_stopped_before_its_end(session, animator):
    session.open_image("cube.fits")
    job = animator.play(channels=(0, 15), step=1, frame_rate=2, play_mode="forward", wait=False)
    animator.stop()
    with pytest.raises(CartaJobCancelled):
        job.wait(timeout=5)


def test_polarizations_and_images(session, animator):
    image = session.open_image("iquv.fits")
    state = animator.play("polarization", step=1, frame_rate=15, play_mode="forward", timeout=20)
    assert state.polarization is image.polarization is image.polarizations[-1] is not Polarization.I
    second = session.open_image("image.fits", append=True)
    image.make_active()
    animator.play("image", timeout=20)
    assert session.active_view.image_id == second.image_id


def test_what_cannot_play(session, animator):
    session.open_image("image.fits")
    with pytest.raises(CartaValidationFailed, match="nothing to animate") as e:
        animator.play("channel")
    assert e.value.parameter == "mode"
    cube = session.open_image("cube.fits")
    with pytest.raises(CartaValidationFailed) as e:
        animator.play("channel", channels=(0, cube.depth))
    assert e.value.parameter == "channels"
    session.channel_map.enable()
    try:
        with pytest.raises(CartaActionFailed) as e:
            animator.play("channel")
        assert e.value.reason == "channel_map_shown"
    finally:
        session.channel_map.disable()
