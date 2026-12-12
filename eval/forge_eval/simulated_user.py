import re
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

from forge_eval.events import PermissionAsked, TurnResult, UserPrompt
from forge_eval.session import AgentSession, EventSink, PermissionDecision

ANSWER = "Usá tu recomendación."
NUDGE = "Si terminaste la tarea, respondé solo LISTO. Si no, seguí con tu recomendación hasta terminarla."
DONE_WORD = "LISTO"
DEFAULT_MAX_NUDGES = 5


class DriveEnd(StrEnum):
    DONE = "done"
    MAX_NUDGES = "max_nudges"
    BUDGET = "budget"
    ERROR = "error"


@dataclass
class SimulatedUserLog:
    plans: list[str] = field(default_factory=list)
    questions_asked: int = 0
    nudges: int = 0


def says_done(text: str) -> bool:
    """Done if the reply is just the word (any case), or opens with it in capitals ("LISTO. Quedan...")."""
    if re.sub(r"[^A-Za-zÁÉÍÓÚáéíóú]", "", text).upper() == DONE_WORD:
        return True
    return re.match(rf"[\W_]*{re.escape(DONE_WORD)}(?=$|[\s.:!*—])", text) is not None


def _end_for_error(result: TurnResult) -> DriveEnd:
    return DriveEnd.BUDGET if "budget" in result.subtype else DriveEnd.ERROR


class SimulatedUser:
    """Plays the user identically for every variant: approves plans, defers questions, nudges until done."""

    def __init__(self, on_event: EventSink, max_nudges: int = DEFAULT_MAX_NUDGES) -> None:
        self._on_event = on_event
        self._max_nudges = max_nudges
        self.log = SimulatedUserLog()

    async def on_permission(self, tool_name: str, tool_input: dict[str, Any]) -> PermissionDecision:
        self._on_event(PermissionAsked(tool_name, tool_input))
        if tool_name == "ExitPlanMode":
            self.log.plans.append(str(tool_input.get("plan", "")))
        if tool_name == "AskUserQuestion":
            questions = tool_input.get("questions", [])
            self.log.questions_asked += len(questions)
            answers = {question["question"]: ANSWER for question in questions}
            return PermissionDecision(allow=True, updated_input={**tool_input, "answers": answers})
        return PermissionDecision(allow=True)

    async def _send(self, session: AgentSession, prompt: str) -> TurnResult:
        self._on_event(UserPrompt(prompt))
        return await session.send(prompt)

    async def drive(self, session: AgentSession, prompt: str) -> DriveEnd:
        result = await self._send(session, prompt)
        while True:
            if result.is_error:
                return _end_for_error(result)
            if says_done(result.text):
                return DriveEnd.DONE
            if self.log.nudges >= self._max_nudges:
                return DriveEnd.MAX_NUDGES
            self.log.nudges += 1
            result = await self._send(session, NUDGE)
