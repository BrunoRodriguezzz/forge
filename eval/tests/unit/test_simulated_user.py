from pathlib import Path

import anyio

from forge_eval.events import PermissionAsked, UserPrompt
from forge_eval.session import SessionConfig
from forge_eval.simulated_user import ANSWER, NUDGE, DriveEnd, SimulatedUser, says_done
from tests.unit.fakes import FakeSession, reply, turn

CONFIG = SessionConfig(Path("."), Path("."), "opus", 1.0)


def _drive(steps, max_nudges: int = 5):
    events = []
    user = SimulatedUser(events.append, max_nudges)
    session = FakeSession(CONFIG, user.on_permission, events.append, steps)
    end = anyio.run(user.drive, session, "hacé la tarea")
    return end, user, session, events


def test_says_done_tolerates_punctuation_and_markdown():
    assert says_done("LISTO")
    assert says_done("**Listo.**")
    assert not says_done("Listo, pero falta correr los tests")
    assert not says_done("")


def test_says_done_accepts_a_reply_that_opens_with_the_word_in_capitals():
    assert says_done("LISTO. Quedan pendientes dos sugerencias del revisor.")
    assert says_done("**LISTO** — tests en verde.")
    assert not says_done("Listo, pero falta correr los tests")
    assert not says_done("LISTOS los cambios, falta revisar")
    assert not says_done("Todavía no está LISTO")
    assert not says_done("LISTO? No, falta correr los tests")
    assert not says_done("¿LISTO? todavía no")


def test_always_nudges_after_the_first_reply_and_stops_on_done():
    end, user, session, _ = _drive([reply("Implementé todo."), reply("LISTO")])
    assert end is DriveEnd.DONE
    assert session.prompts == ["hacé la tarea", NUDGE]
    assert user.log.nudges == 1


def test_nudges_the_same_way_when_the_agent_pauses_mid_task():
    end, user, session, _ = _drive([reply("¿Querés la opción A o B?"), reply("Hice la mitad, ¿sigo?"), reply("LISTO")])
    assert end is DriveEnd.DONE
    assert session.prompts[1:] == [NUDGE, NUDGE]
    assert user.log.nudges == 2


def test_gives_up_after_max_nudges():
    end, user, session, _ = _drive([reply("sigo")] * 4, max_nudges=3)
    assert end is DriveEnd.MAX_NUDGES
    assert user.log.nudges == 3
    assert len(session.prompts) == 4


def test_error_results_end_the_drive():
    async def budget(session, prompt):
        return turn("", is_error=True, subtype="error_max_budget_usd")

    async def failure(session, prompt):
        return turn("", is_error=True, subtype="error_during_execution")

    assert _drive([budget])[0] is DriveEnd.BUDGET
    assert _drive([failure])[0] is DriveEnd.ERROR


def test_approves_plans_and_keeps_their_text():
    events = []
    user = SimulatedUser(events.append)
    decision = anyio.run(user.on_permission, "ExitPlanMode", {"plan": "# Plan"})
    assert decision.allow and decision.updated_input is None
    assert user.log.plans == ["# Plan"]
    assert events == [PermissionAsked("ExitPlanMode", {"plan": "# Plan"})]


def test_answers_every_question_with_the_same_deferral():
    user = SimulatedUser(lambda event: None)
    tool_input = {"questions": [{"question": "¿A o B?", "options": []}, {"question": "¿Python?", "options": []}]}
    decision = anyio.run(user.on_permission, "AskUserQuestion", tool_input)
    assert decision.allow
    assert decision.updated_input["answers"] == {"¿A o B?": ANSWER, "¿Python?": ANSWER}
    assert decision.updated_input["questions"] == tool_input["questions"]
    assert user.log.questions_asked == 2


def test_approves_every_other_tool():
    user = SimulatedUser(lambda event: None)
    for name in ("Edit", "Write", "Bash", "Agent"):
        assert anyio.run(user.on_permission, name, {}).allow


def test_logs_every_prompt_it_sends():
    _, _, _, events = _drive([reply("ok"), reply("LISTO")])
    assert [event for event in events if isinstance(event, UserPrompt)] == [UserPrompt("hacé la tarea"), UserPrompt(NUDGE)]
