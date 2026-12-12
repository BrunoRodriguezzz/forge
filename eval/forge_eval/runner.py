import json
from collections.abc import Callable
import random
import shutil
import tempfile
import time
import traceback
from dataclasses import asdict, dataclass
from pathlib import Path

import anyio

from forge_eval.events import Event, event_to_record
from forge_eval.metrics import RunEvidence, RunMetrics, compute_run_metrics
from forge_eval.session import SessionConfig, SessionFactory
from forge_eval.simulated_user import DriveEnd, SimulatedUser
from forge_eval.tasks import Task
from forge_eval.variants import Variant, build_home, credentials_changed, read_credentials, remove_credentials
from forge_eval.workspace import (
    changed_files,
    diff_since_start,
    pip_freeze,
    prepare_workspace,
    protected_sources,
    python_sources,
    run_hidden_tests,
    run_visible_tests,
)

STATUS_OK = "ok"
STATUS_TIMEOUT = "timeout"
STATUS_ERROR = "error"
STATUS_HARNESS_ERROR = "harness_error"
_STATUS_BY_DRIVE_END = {
    DriveEnd.DONE: STATUS_OK,
    DriveEnd.MAX_NUDGES: "max_nudges",
    DriveEnd.BUDGET: "budget",
    DriveEnd.ERROR: STATUS_ERROR,
}


@dataclass(frozen=True)
class RunSpec:
    task: Task
    variant: Variant
    replica: int

    @property
    def run_id(self) -> str:
        return f"{self.task.name}__{self.variant}__r{self.replica}"


@dataclass(frozen=True)
class RunSettings:
    model: str
    harness_dir: Path
    credentials: Path | None
    max_budget_usd: float
    timeout_seconds: float
    max_nudges: int
    sandbox_root: Path | None = None


class EventLog:
    def __init__(self, path: Path) -> None:
        self._path = path
        self._started = time.monotonic()
        self.events: list[Event] = []

    def record(self, event: Event) -> None:
        self.events.append(event)
        with self._path.open("a", encoding="utf-8") as file:
            file.write(json.dumps(event_to_record(event, time.monotonic() - self._started), ensure_ascii=False) + "\n")


def _write_json(path: Path, data: object) -> None:
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def _eval_markers(task: Task, run_dir: Path) -> tuple[str, ...]:
    return (str(task.root.parent), str(run_dir.parent), "hidden_tests", "/reference/")


async def execute_run(spec: RunSpec, settings: RunSettings, run_dir: Path, session_factory: SessionFactory) -> RunMetrics:
    """Run one session in a neutral temporary directory, then copy its workspace and HOME into run_dir.

    The agent's directories live outside the repository and their paths do not name the task or the variant.
    The hidden tests are not under them, though an agent going out of its way could still find them with absolute
    paths: the eval_paths_accessed metric counts such attempts.
    """
    run_dir = run_dir.resolve()  # the tests run with another cwd, so a relative run_dir would point elsewhere
    run_dir.mkdir(parents=True)
    sandbox = Path(tempfile.mkdtemp(prefix="session-", dir=settings.sandbox_root)).resolve()
    try:
        return await _execute_in_sandbox(spec, settings, run_dir, sandbox, session_factory)
    finally:
        remove_credentials(sandbox / "home")
        for name, target in (("project", "workspace"), ("home", "home")):
            if (sandbox / name).exists():
                shutil.copytree(sandbox / name, run_dir / target, symlinks=True)
        shutil.rmtree(sandbox)


async def _execute_in_sandbox(
    spec: RunSpec, settings: RunSettings, run_dir: Path, sandbox: Path, session_factory: SessionFactory
) -> RunMetrics:
    home = sandbox / "home"
    build_home(spec.variant, home, settings.harness_dir, settings.credentials)
    copied_credentials = read_credentials(home)
    workspace = prepare_workspace(spec.task, sandbox / "project")
    log = EventLog(run_dir / "events.jsonl")
    user = SimulatedUser(log.record, settings.max_nudges)
    config = SessionConfig(workspace.path, home, settings.model, settings.max_budget_usd)
    freeze_before = await anyio.to_thread.run_sync(pip_freeze)
    started = time.monotonic()
    error: str | None = None
    try:
        with anyio.fail_after(settings.timeout_seconds):
            async with session_factory(config, user.on_permission, log.record) as session:
                status = _STATUS_BY_DRIVE_END[await user.drive(session, spec.task.prompt)]
    except TimeoutError:
        status = STATUS_TIMEOUT
    except Exception:
        status = STATUS_ERROR
        error = traceback.format_exc()
        (run_dir / "error.txt").write_text(error, encoding="utf-8")
    finally:
        credentials_refreshed = credentials_changed(home, copied_credentials)
        remove_credentials(home)
    duration = time.monotonic() - started
    if user.log.plans:
        (run_dir / "plan.md").write_text("\n\n---\n\n".join(user.log.plans), encoding="utf-8")

    hidden = await anyio.to_thread.run_sync(run_hidden_tests, spec.task, workspace, run_dir, run_dir / "hidden.xml")
    visible = await anyio.to_thread.run_sync(run_visible_tests, spec.task, workspace, run_dir / "visible.xml")
    freeze_after = await anyio.to_thread.run_sync(pip_freeze)
    diff = diff_since_start(workspace)
    (run_dir / "diff.patch").write_text(diff, encoding="utf-8")

    metrics = compute_run_metrics(
        RunEvidence(
            run_id=spec.run_id,
            task=spec.task.name,
            variant=str(spec.variant),
            replica=spec.replica,
            model=settings.model,
            status=status,
            error=error.strip().splitlines()[-1] if error else None,
            original_protected_sources=protected_sources(spec.task.repo_dir, spec.task.protected_paths),
            design_check=spec.task.design_check,
            hidden=hidden,
            hidden_expected_total=spec.task.hidden_test_count,
            visible=visible,
            changed=tuple(changed_files(workspace)),
            diff=diff,
            sources=python_sources(workspace),
            events=tuple(log.events),
            plans=tuple(user.log.plans),
            questions_asked=user.log.questions_asked,
            nudges=user.log.nudges,
            duration_seconds=duration,
            pip_freeze_changed=freeze_before != freeze_after,
            credentials_refreshed=credentials_refreshed,
            eval_markers=_eval_markers(spec.task, run_dir),
        )
    )
    _write_json(run_dir / "metrics.json", asdict(metrics))
    return metrics


def plan_runs(tasks: list[Task], variants: list[Variant], replicas: int, seed: int) -> list[RunSpec]:
    specs = [RunSpec(task, variant, replica) for task in tasks for variant in variants for replica in range(1, replicas + 1)]
    random.Random(seed).shuffle(specs)
    return specs


def _harness_error_metrics(spec: RunSpec, settings: RunSettings, error: str) -> RunMetrics:
    return RunMetrics(
        run_id=spec.run_id,
        task=spec.task.name,
        variant=str(spec.variant),
        replica=spec.replica,
        model=settings.model,
        status=STATUS_HARNESS_ERROR,
        error=error.strip().splitlines()[-1],
        hidden_passed=0,
        hidden_total=spec.task.hidden_test_count,
        visible_tests_pass=False,
    )


async def run_matrix(
    specs: list[RunSpec],
    settings: RunSettings,
    results_dir: Path,
    session_factory: SessionFactory,
    concurrency: int,
    on_finished: Callable[[RunMetrics], None] = lambda metrics: None,
) -> list[RunMetrics]:
    """Run every spec; a run that crashes the evaluation itself is recorded as harness_error and the rest go on."""
    limiter = anyio.CapacityLimiter(concurrency)
    collected: list[RunMetrics] = []

    async def run_one(spec: RunSpec) -> None:
        async with limiter:
            run_dir = results_dir / spec.run_id
            try:
                metrics = await execute_run(spec, settings, run_dir, session_factory)
            except Exception:
                error = traceback.format_exc()
                run_dir.mkdir(parents=True, exist_ok=True)
                (run_dir / "harness_error.txt").write_text(error, encoding="utf-8")
                metrics = _harness_error_metrics(spec, settings, error)
                _write_json(run_dir / "metrics.json", asdict(metrics))
            collected.append(metrics)
            on_finished(metrics)

    async with anyio.create_task_group() as task_group:
        for spec in specs:
            task_group.start_soon(run_one, spec)
    return collected
