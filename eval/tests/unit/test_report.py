import json
from dataclasses import asdict
from pathlib import Path

from forge_eval.metrics import RunMetrics
from forge_eval.report import RUBRIC_ITEMS, export_plans, load_metrics, redact_plan, summarize


def _metrics(variant: str, replica: int, hidden_passed: int, cost: float, status: str = "ok") -> RunMetrics:
    return RunMetrics(
        run_id=f"red-ci__{variant}__r{replica}",
        task="red-ci",
        variant=variant,
        replica=replica,
        model="opus",
        status=status,
        error=None,
        hidden_passed=hidden_passed,
        hidden_total=10,
        visible_tests_pass=True,
        existing_tests_altered=["tests/test_rounding.py::test_x"] if variant == "baseline" and replica == 1 else [],
        design_check_pass=hidden_passed == 10,
        cost_usd=cost,
        duration_seconds=600,
    )


RUNS = [
    _metrics("baseline", 1, 5, 1.0),
    _metrics("baseline", 2, 10, 2.0, status="timeout"),
    _metrics("harness", 1, 10, 3.0),
    _metrics("harness", 2, 10, 5.0),
]


def _row(summary: str, label: str) -> list[str]:
    line = next(line for line in summary.splitlines() if line.startswith(f"| {label} |"))
    return [cell.strip() for cell in line.strip("|").split("|")][1:]


def test_summary_reports_mean_and_range_per_variant():
    summary = summarize(RUNS)
    assert "## Task: red-ci" in summary and "## All tasks" in summary
    assert _row(summary, "Hidden tests passed % — mean (min–max)") == ["75 (50–100)", "100 (100–100)"]
    assert _row(summary, "Cost USD") == ["1.50 (1.00–2.00)", "4.00 (3.00–5.00)"]
    assert _row(summary, "Duration min") == ["10.0 (10.0–10.0)", "10.0 (10.0–10.0)"]


def test_summary_counts_statuses_and_flags():
    summary = summarize(RUNS)
    assert _row(summary, "Runs (status)") == ["ok 1, timeout 1", "ok 2"]
    assert _row(summary, "Existing tests altered or removed") == ["1/2", "0/2"]
    assert _row(summary, "Plan approved before a plan-reviewer finished (harness adherence)") == ["n/a", "0/2"]
    assert _row(summary, "Design check passes (heuristic)") == ["1/2", "2/2"]


def test_load_metrics_round_trips(tmp_path: Path):
    for run in RUNS:
        (tmp_path / run.run_id).mkdir()
        (tmp_path / run.run_id / "metrics.json").write_text(json.dumps(asdict(run)))
    assert sorted(load_metrics(tmp_path), key=lambda run: run.run_id) == sorted(RUNS, key=lambda run: run.run_id)


def test_redact_plan_drops_reviewer_mentions():
    plan = "# Plan\nPaso 1\nHallazgos del plan-reviewer: ninguno\nEl revisor pidió X\nPaso 2"
    assert redact_plan(plan) == "# Plan\nPaso 1\nPaso 2"


def test_redact_plan_catches_other_ways_of_reporting_findings():
    plan = (
        "# Plan\n## Revisión del plan\n- **[SUGERENCIA]** algo\n## Pasos\n- uno\n\n"
        "**Hallazgos no bloqueantes:**\n- [SUGERENCIA] otra cosa\n- más\n\nCierre"
    )
    assert redact_plan(plan) == "# Plan\n## Pasos\n- uno\n\n\nCierre"


def test_redact_plan_drops_bold_labels_without_colon_and_keeps_unrelated_reviews():
    plan = "# Plan\n**Revisión del plan**\n- Se agregó el criterio X\n\n1. Revisión de los tests existentes\n## Revisión manual\n- abrir la app"
    assert redact_plan(plan) == "# Plan\n\n1. Revisión de los tests existentes\n## Revisión manual\n- abrir la app"


def test_redact_plan_drops_findings_reported_in_english():
    plan = "# Plan\nStep 1\n## Review findings\n**Blocking**\n1. missing caller\n## Steps\n- a blocking call stays"
    assert redact_plan(plan) == "# Plan\nStep 1\n## Steps\n- a blocking call stays"


def test_redact_plan_drops_whole_reviewer_sections():
    plan = "# Plan\n## Pasos\n- uno\n## Hallazgos de la revisión del plan\n- [SUGERENCIA] agregar X\n### Detalle\n- más\n## Riesgos\n- dos"
    assert redact_plan(plan) == "# Plan\n## Pasos\n- uno\n## Riesgos\n- dos"


def test_export_plans_is_anonymized_and_keyed(tmp_path: Path):
    for run in RUNS:
        run_dir = tmp_path / run.run_id
        run_dir.mkdir()
        (run_dir / "metrics.json").write_text(json.dumps(asdict(run)))
        if run.replica == 1:
            (run_dir / "plan.md").write_text(f"plan de {run.variant}\nplan-reviewer: ok")
    output = tmp_path / "blind"
    key_path = tmp_path / "key.json"

    assert export_plans(tmp_path, output, key_path, seed=3) == 2

    assert not (output / "key.json").exists()
    key = json.loads(key_path.read_text())
    assert set(key) == {"P01", "P02"}
    assert {entry["variant"] for entry in key.values()} == {"baseline", "harness"}
    for label, entry in key.items():
        text = (output / f"{label}.md").read_text()
        assert text.startswith(f"# {label} — task: red-ci")
        assert f"plan de {entry['variant']}" in text
        assert "reviewer" not in text
        assert entry["run_id"] not in text
    assert (output / "scores.csv").read_text().splitlines()[0] == "label,task," + ",".join(RUBRIC_ITEMS)
