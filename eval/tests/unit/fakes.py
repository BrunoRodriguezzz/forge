from collections.abc import Awaitable, Callable
from contextlib import asynccontextmanager
from pathlib import Path

import anyio

from forge_eval.events import ToolUse, TurnResult
from forge_eval.session import EventSink, PermissionHandler, SessionConfig

Step = Callable[["FakeSession", str], Awaitable[TurnResult]]


def turn(text: str, cost: float = 0.1, is_error: bool = False, subtype: str = "success", num_turns: int = 1) -> TurnResult:
    return TurnResult(is_error, subtype, cost, text, "completed", num_turns)


class FakeSession:
    """Plays a scripted agent: each send() runs the next step."""

    def __init__(self, config: SessionConfig, on_permission: PermissionHandler, on_event: EventSink, steps: list[Step]) -> None:
        self.config = config
        self.on_permission = on_permission
        self.on_event = on_event
        self._steps = list(steps)
        self.prompts: list[str] = []

    async def send(self, prompt: str) -> TurnResult:
        self.prompts.append(prompt)
        result = await self._steps.pop(0)(self, prompt)
        self.on_event(result)
        return result

    async def use_tool(self, tool_id: str, name: str, tool_input: dict) -> None:
        self.on_event(ToolUse(tool_id, name, tool_input, None))
        await self.on_permission(name, tool_input)

    def write(self, relative: str, content: str) -> None:
        path: Path = self.config.cwd / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content)


def reply(text: str, cost: float = 0.1) -> Step:
    async def step(session: FakeSession, prompt: str) -> TurnResult:
        return turn(text, cost)

    return step


def fake_factory(steps: list[Step], created: list[FakeSession] | None = None):
    @asynccontextmanager
    async def factory(config: SessionConfig, on_permission: PermissionHandler, on_event: EventSink):
        session = FakeSession(config, on_permission, on_event, steps)
        if created is not None:
            created.append(session)
        yield session

    return factory


def hang() -> Step:
    async def step(session: FakeSession, prompt: str) -> TurnResult:
        await anyio.sleep_forever()

    return step


def crash(message: str) -> Step:
    async def step(session: FakeSession, prompt: str) -> TurnResult:
        raise RuntimeError(message)

    return step
