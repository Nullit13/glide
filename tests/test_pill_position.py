from glide.config import Settings
from glide.models import AgentState
from glide.security.consent import ConsentGate
from glide.ui.pill import Pill
from tests.test_ui import qapp  # noqa: F401


def center(pill):
    return pill.x() + pill.width() // 2


def test_the_bar_stays_put_even_if_the_system_nudges_it(qapp):
    pill = Pill(Settings(), ConsentGate())
    pill.present()
    home = center(pill)
    pill.set_session(True)
    for turn in range(30):
        pill.move(pill.x() + 1, pill.y())  # what rounding on a scaled display does
        pill._on_state(AgentState.ACTING)
        pill._on_log("Click " + "x" * (turn % 7), "action")
        pill._on_state(AgentState.LISTENING)
    assert center(pill) == home
    pill.close()


def test_dragging_the_bar_moves_its_home(qapp):
    pill = Pill(Settings(), ConsentGate())
    pill.present()
    pill._dragging = True
    pill.move(pill.x() - 200, pill.y() + 50)
    dropped = center(pill), pill.y()
    pill.set_session(True)
    assert (center(pill), pill.y()) == dropped
    pill.close()
