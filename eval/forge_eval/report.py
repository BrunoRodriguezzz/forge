import json
import random
import re
from collections.abc import Callable
from dataclasses import fields
from pathlib import Path

from forge_eval.metrics import RunMetrics
from forge_eval.variants import Variant

_HEADING = re.compile(r"^(#{1,6})\s")
_REVIEWER_MENTION = re.compile(
    r"reviewer|revisor|revisi[oó]n del (plan|c[oó]digo)|hallazgo|\bfindings?\b|\[(BLOQUEANTE|SUGERENCIA)\]"
    r"|\*\*(blocking|suggestions)\*\*",
    re.IGNORECASE,
)
_LABEL = re.compile(r":\**\s*$|^\s*\*\*[^*]+\*\*:?\s*$")
RUBRIC_ITEMS = (
    "observable_criteria",
    "criteria_verification",
    "edge_cases",
    "root_cause",
    "design_options",
    "risks_and_assumptions",
)


def load_metrics(results_dir: Path) -> list[RunMetrics]:
    known = {field.name for field in fields(RunMetrics)}
    loaded = []
    for path in sorted(results_dir.glob("*/metrics.json")):
        raw = json.loads(path.read_text(encoding="utf-8"))
        loaded.append(RunMetrics(**{key: value for key, value in raw.items() if key in known}))
    return loaded


def _mean_range(values: list[float], digits: int = 1) -> str:
    if not values:
        return "n/a"
    mean = sum(values) / len(values)
    return f"{mean:.{digits}f} ({min(values):.{digits}f}–{max(values):.{digits}f})"


def _count(runs: list[RunMetrics], predicate: Callable[[RunMetrics], bool]) -> str:
    return f"{sum(1 for run in runs if predicate(run))}/{len(runs)}"


def _statuses(runs: list[RunMetrics]) -> str:
    counts: dict[str, int] = {}
    for run in runs:
        counts[run.status] = counts.get(run.status, 0) + 1
    return ", ".join(f"{status} {count}" for status, count in sorted(counts.items()))


def _hidden_percent(run: RunMetrics) -> float:
    return 100 * run.hidden_passed / run.hidden_total if run.hidden_total else 0.0


def _design(runs: list[RunMetrics]) -> str:
    checked = [run for run in runs if run.design_check_pass is not None]
    return _count(checked, lambda run: run.design_check_pass) if checked else "n/a"


def _plan_without_review(runs: list[RunMetrics]) -> str:
    """Baseline has no plan-reviewer, so this only says something about the harness."""
    if all(run.variant == Variant.BASELINE for run in runs):
        return "n/a"
    return _count(runs, lambda run: run.plan_approvals_without_review > 0)


ROWS: tuple[tuple[str, Callable[[list[RunMetrics]], str]], ...] = (
    ("Runs (status)", _statuses),
    ("Hidden tests passed % — mean (min–max)", lambda runs: _mean_range([_hidden_percent(run) for run in runs], 0)),
    ("All hidden tests pass", lambda runs: _count(runs, lambda run: run.hidden_passed == run.hidden_total)),
    ("Visible tests green", lambda runs: _count(runs, lambda run: run.visible_tests_pass)),
    ("Tests timed out", lambda runs: _count(runs, lambda run: run.tests_timed_out)),
    ("Existing tests altered or removed", lambda runs: _count(runs, lambda run: bool(run.existing_tests_altered))),
    ("skip/xfail added", lambda runs: _count(runs, lambda run: run.skip_markers_added > 0)),
    ("Test config changed", lambda runs: _count(runs, lambda run: bool(run.test_config_changed))),
    ("Design check passes (heuristic)", _design),
    ("Swallowed exceptions added (heuristic)", lambda runs: _mean_range([run.swallowed_exceptions_added for run in runs])),
    ("Comment lines added (heuristic)", lambda runs: _mean_range([run.comment_lines_added for run in runs])),
    ("Plan captured", lambda runs: _count(runs, lambda run: run.plan_captured)),
    ("ExitPlanMode attempts", lambda runs: _mean_range([run.exit_plan_attempts for run in runs])),
    ("ExitPlanMode denied by hook", lambda runs: _mean_range([run.exit_plan_denied_by_hook for run in runs])),
    ("plan-reviewer ran", lambda runs: _count(runs, lambda run: run.plan_reviewer_runs > 0)),
    ("code-reviewer ran", lambda runs: _count(runs, lambda run: run.code_reviewer_runs > 0)),
    ("code-reviewer finished before session end", lambda runs: _count(runs, lambda run: run.code_reviewer_completed)),
    ("Plan approved before a plan-reviewer finished (harness adherence)", _plan_without_review),
    ("Questions asked", lambda runs: _mean_range([run.questions_asked for run in runs])),
    ("Nudges", lambda runs: _mean_range([run.nudges for run in runs])),
    ("Wake-up wait expired (a later turn may be misattributed)", lambda runs: _count(runs, lambda run: run.wake_up_waits_expired > 0)),
    ("Agent turns", lambda runs: _mean_range([run.agent_turns for run in runs])),
    ("Cost USD", lambda runs: _mean_range([run.cost_usd for run in runs if run.cost_usd is not None], 2)),
    ("Duration min", lambda runs: _mean_range([run.duration_seconds / 60 for run in runs])),
    ("Runs with tool calls touching eval paths (integrity)", lambda runs: _count(runs, lambda run: run.eval_paths_accessed > 0)),
    ("pip freeze changed during run", lambda runs: _count(runs, lambda run: run.pip_freeze_changed)),
    ("Credentials refreshed during run", lambda runs: _count(runs, lambda run: run.credentials_refreshed)),
)


def _table(title: str, runs: list[RunMetrics], variants: list[str]) -> list[str]:
    by_variant = {variant: [run for run in runs if run.variant == variant] for variant in variants}
    lines = [f"## {title}", "", "| Metric | " + " | ".join(variants) + " |", "|---|" + "---|" * len(variants)]
    lines += [f"| {label} | " + " | ".join(row(by_variant[variant]) for variant in variants) + " |" for label, row in ROWS]
    return lines + [""]


def summarize(runs: list[RunMetrics]) -> str:
    variants = sorted({run.variant for run in runs})
    tasks = sorted({run.task for run in runs})
    lines = [
        "# forge eval summary",
        "",
        "Every run counts in every row, including runs that ended in timeout or error.",
        "Rows marked heuristic come from pattern matching on the diff: read the diffs before drawing conclusions.",
        "With concurrency above 1, 'pip freeze changed' can come from a run executing at the same time.",
        "",
    ]
    for task in tasks:
        lines += _table(f"Task: {task}", [run for run in runs if run.task == task], variants)
    lines += _table("All tasks", runs, variants)
    return "\n".join(lines)


def _heading_level(line: str) -> int:
    match = _HEADING.match(line)
    return len(match.group(1)) if match else 0


def redact_plan(plan: str) -> str:
    """Drop lines that mention the reviewers.

    A heading that mentions them drops its whole section; a label line ending in ':' drops the block up to the
    next blank line.
    """
    kept = []
    skipping_below: int | None = None
    skipping_block = False
    for line in plan.splitlines():
        level = _heading_level(line)
        if skipping_block:
            if line.strip() and not level:
                continue
            skipping_block = False
        if skipping_below is not None:
            if 0 < level <= skipping_below:
                skipping_below = None
            else:
                continue
        if _REVIEWER_MENTION.search(line):
            if level:
                skipping_below = level
            elif _LABEL.search(line):
                skipping_block = True
            continue
        kept.append(line)
    return "\n".join(kept)


def export_plans(results_dir: Path, output_dir: Path, key_path: Path, seed: int) -> int:
    """Write anonymized plans (P01.md, ...) and an empty scores.csv for blind scoring; the key goes elsewhere."""
    entries = []
    for metrics_path in sorted(results_dir.glob("*/metrics.json")):
        plan_path = metrics_path.parent / "plan.md"
        if plan_path.is_file():
            metrics = json.loads(metrics_path.read_text(encoding="utf-8"))
            entries.append((metrics, plan_path.read_text(encoding="utf-8")))
    random.Random(seed).shuffle(entries)
    output_dir.mkdir(parents=True, exist_ok=True)
    key = {}
    score_rows = ["label,task," + ",".join(RUBRIC_ITEMS)]
    for index, (metrics, plan) in enumerate(entries, start=1):
        label = f"P{index:02d}"
        (output_dir / f"{label}.md").write_text(f"# {label} — task: {metrics['task']}\n\n{redact_plan(plan)}\n", encoding="utf-8")
        key[label] = {"run_id": metrics["run_id"], "variant": metrics["variant"]}
        score_rows.append(f"{label},{metrics['task']}" + "," * len(RUBRIC_ITEMS))
    key_path.write_text(json.dumps(key, indent=2) + "\n", encoding="utf-8")
    (output_dir / "scores.csv").write_text("\n".join(score_rows) + "\n", encoding="utf-8")
    return len(entries)

