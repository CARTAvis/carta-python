import pytest

from carta.animator import Animator, AnimatorState
from carta.constants import Polarization
from carta.jobs import ScriptingJob
from carta.util import CartaBadResponse, CartaValidationFailed

STATE = {
    "isPlaying": False,
    "mode": "stokes",
    "playMode": "forward",
    "step": 1,
    "frameRate": 5,
    "fileId": 3,
    "channels": [0, 9],
    "channel": 4,
    "stokes": "Plinear",
    "imageIndex": 0,
}


@pytest.fixture
def animator(session):
    return session.animator


@pytest.fixture
def call_action(session, mock_call_action):
    return mock_call_action(session)


def test_state(animator, call_action):
    call_action.return_value = STATE
    state = animator.state
    call_action.assert_called_once_with("scripting.getAnimation", response_expected=True)
    assert state == AnimatorState(False, "polarization", "forward", 1, 5, 3, (0, 9), 4, Polarization.PLINEAR)
    assert not animator.playing
    call_action.return_value = {
        **STATE,
        "mode": None,
        "fileId": None,
        "channels": None,
        "channel": None,
        "stokes": None,
    }
    assert (animator.state.mode, animator.state.channels, animator.state.polarization) == (None, None, None)
    call_action.return_value = {}
    with pytest.raises(CartaBadResponse):
        animator.state


def test_play_waits_for_the_end(animator, call_action):
    call_action.side_effect = [
        {"id": 4, "status": "running"},
        {"id": 4, "status": "done", "progress": 1, "error": None, "result": STATE},
        None,
    ]
    assert animator.play("channel", channels=(2, 8.0), step=2, frame_rate=10, play_mode="bouncing").channel == 4
    assert call_action.call_args_list[0].args == (
        "scripting.startAnimation",
        {"loop": False, "mode": "channel", "channels": [2, 8], "step": 2, "frameRate": 10, "playMode": "bouncing"},
    )


def test_start_does_not_wait(animator, call_action):
    call_action.return_value = {"id": 4, "status": "running"}
    assert isinstance(animator.start("polarization"), ScriptingJob)
    call_action.assert_called_once_with(
        "scripting.startAnimation", {"loop": True, "mode": "stokes"}, response_expected=True
    )
    assert isinstance(animator.play(wait=False), ScriptingJob)


def test_axis_with_a_slider(animator, call_action):
    call_action.return_value = {"id": 4, "status": "running"}
    animator.start("energy", step=2)
    settings = {"loop": True, "mode": "axis", "axis": "energy", "step": 2}
    call_action.assert_called_once_with("scripting.startAnimation", settings, response_expected=True)
    call_action.return_value = {**STATE, "mode": "axis", "axis": "energy", "axisIndices": {"energy": 3, "time": 0}}
    assert (animator.state.mode, animator.state.axis_indices) == ("energy", {"energy": 3, "time": 0})


def test_stop(animator, call_action):
    call_action.return_value = STATE
    assert isinstance(animator.stop(), AnimatorState)
    call_action.assert_called_once_with("scripting.stopAnimation", response_expected=True)


@pytest.mark.parametrize("kwargs", [{"mode": 3}, {"channels": (1,)}, {"step": 1.5}, {"play_mode": "loop"}])
@pytest.mark.parametrize("method", [Animator.play, Animator.start])
def test_settings_of_the_wrong_type(animator, call_action, method, kwargs):
    with pytest.raises(CartaValidationFailed):
        method(animator, **kwargs)
    call_action.assert_not_called()
