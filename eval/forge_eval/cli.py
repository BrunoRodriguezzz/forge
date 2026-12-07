import argparse
import json
import os
import subprocess
import sys
import time
from dataclasses import dataclass
from datetime import datetime
from importlib.metadata import version
from pathlib import Path

import anyio

from forge_eval.metrics import RunMetrics
from forge_eval.report import export_plans, load_metrics, summarize
from forge_eval.runner import RunSettings, plan_runs, run_matrix
from forge_eval.session import sdk_session_factory
from forge_eval.tasks import load_tasks
from forge_eval.variants import Variant

EVAL_DIR = Path(__file__).resolve().parents[1]
REPO_DIR = EVAL_DIR.parent
DEFAULT_TASKS_DIR = EVAL_DIR / "tasks"
DEFAULT_RESULTS_DIR = EVAL_DIR / "results"
DEFAULT_HARNESS_DIR = REPO_DIR / "claude"
DEFAULT_CREDENTIALS = Path.home() / ".claude" / ".credentials.json"

ENV_ALLOWLIST = frozenset(
    {
        "PATH", "HOME", "LANG", "LC_ALL", "LC_CTYPE", "TERM", "TZ", "TMPDIR", "USER", "LOGNAME", "SHELL", "VIRTUAL_ENV",
        "HTTP_PROXY", "HTTPS_PROXY", "NO_PROXY", "http_proxy", "https_proxy", "no_proxy",
        "SSL_CERT_FILE", "SSL_CERT_DIR", "NODE_EXTRA_CA_CERTS", "REQUESTS_CA_BUNDLE", "ANTHROPIC_API_KEY",
    }
)


def allowed_environment(environ: dict[str, str]) -> dict[str, str]:
    """Keep only what the agent needs to reach the API, so settings of the calling session do not leak into runs."""
    return {key: value for key, value in environ.items() if key in ENV_ALLOWLIST}


def _scrub_process_environment() -> None:
    allowed = allowed_environment(dict(os.environ))
    os.environ.clear()
    os.environ.update(allowed)


def _csv(value: str) -> list[str]:
    return [item.strip() for item in value.split(",") if item.strip()]


@dataclass(frozen=True)
class RunArgs:
    tasks: list[str] | None
    variants: list[Variant]
    runs: int
    model: str
    concurrency: int
    seed: int
    timeout_minutes: float
    max_budget_usd: float
    max_nudges: int
    wake_up_ceiling_seconds: float
    results_dir: Path
    credentials: Path | None


def _resolve_credentials(path: Path) -> Path | None:
    if path.is_file():
        return path
    if os.environ.get("ANTHROPIC_API_KEY"):
        return None
    raise SystemExit(f"no credentials: {path} does not exist and ANTHROPIC_API_KEY is not set")


def _harness_commit() -> str:
    result = subprocess.run(["git", "rev-parse", "HEAD"], cwd=REPO_DIR, capture_output=True, text=True, check=True)
    return result.stdout.strip()


def _print_progress(metrics: RunMetrics) -> None:
    cost = f"${metrics.cost_usd:.2f}" if metrics.cost_usd is not None else "n/a"
    print(
        f"[{datetime.now():%H:%M:%S}] {metrics.run_id}: {metrics.status}, hidden {metrics.hidden_passed}/{metrics.hidden_total}, {cost}",
        flush=True,
    )


def command_run(args: RunArgs) -> Path:
    _scrub_process_environment()
    tasks = load_tasks(DEFAULT_TASKS_DIR, args.tasks)
    specs = plan_runs(tasks, args.variants, args.runs, args.seed)
    results_dir = args.results_dir / datetime.now().strftime("%Y%m%d-%H%M%S")
    results_dir.mkdir(parents=True)
    settings = RunSettings(
        model=args.model,
        harness_dir=DEFAULT_HARNESS_DIR,
        credentials=args.credentials,
        max_budget_usd=args.max_budget_usd,
        timeout_seconds=args.timeout_minutes * 60,
        max_nudges=args.max_nudges,
    )
    manifest = {
        "started_at": datetime.now().isoformat(timespec="seconds"),
        "harness_commit": _harness_commit(),
        "claude_agent_sdk": version("claude-agent-sdk"),
        "model": args.model,
        "tasks": [task.name for task in tasks],
        "variants": [str(variant) for variant in args.variants],
        "runs_per_cell": args.runs,
        "seed": args.seed,
        "concurrency": args.concurrency,
        "timeout_minutes": args.timeout_minutes,
        "max_budget_usd": args.max_budget_usd,
        "max_nudges": args.max_nudges,
        "order": [spec.run_id for spec in specs],
    }
    (results_dir / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    print(f"{len(specs)} runs -> {results_dir}", flush=True)
    runs = anyio.run(
        run_matrix, specs, settings, results_dir, sdk_session_factory(args.wake_up_ceiling_seconds), args.concurrency, _print_progress
    )
    (results_dir / "summary.md").write_text(summarize(runs), encoding="utf-8")
    print(f"summary: {results_dir / 'summary.md'}", flush=True)
    return results_dir


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="forge_eval", description="A/B evaluation of the forge harness")
    commands = parser.add_subparsers(dest="command", required=True)

    run = commands.add_parser("run", help="run the task matrix")
    run.add_argument("--tasks", type=_csv, default=None, help="comma-separated task names (default: all)")
    run.add_argument("--variants", type=_csv, default=[str(variant) for variant in Variant])
    run.add_argument("--runs", type=int, default=5, help="runs per task and variant")
    run.add_argument("--model", default="opus")
    run.add_argument("--concurrency", type=int, default=4)
    run.add_argument("--seed", type=int, default=None, help="order seed (default: current time)")
    run.add_argument("--timeout-minutes", type=float, default=40)
    run.add_argument("--max-budget-usd", type=float, default=15)
    run.add_argument("--max-nudges", type=int, default=5)
    run.add_argument("--wake-up-ceiling-seconds", type=float, default=120)
    run.add_argument("--results-dir", type=Path, default=DEFAULT_RESULTS_DIR)
    run.add_argument("--credentials", type=Path, default=DEFAULT_CREDENTIALS)

    report = commands.add_parser("report", help="rebuild summary.md from a results directory")
    report.add_argument("results_dir", type=Path)

    plans = commands.add_parser("export-plans", help="export anonymized plans for blind scoring")
    plans.add_argument("results_dir", type=Path)
    plans.add_argument("--seed", type=int, default=None, help="shuffle seed (default: current time)")
    return parser


def main(argv: list[str] | None = None) -> None:
    parsed = _parser().parse_args(argv)
    if parsed.command == "run":
        command_run(
            RunArgs(
                tasks=parsed.tasks,
                variants=[Variant(name) for name in parsed.variants],
                runs=parsed.runs,
                model=parsed.model,
                concurrency=parsed.concurrency,
                seed=parsed.seed if parsed.seed is not None else int(time.time()),
                timeout_minutes=parsed.timeout_minutes,
                max_budget_usd=parsed.max_budget_usd,
                max_nudges=parsed.max_nudges,
                wake_up_ceiling_seconds=parsed.wake_up_ceiling_seconds,
                results_dir=parsed.results_dir,
                credentials=_resolve_credentials(parsed.credentials),
            )
        )
    elif parsed.command == "report":
        summary = parsed.results_dir / "summary.md"
        summary.write_text(summarize(load_metrics(parsed.results_dir)), encoding="utf-8")
        print(summary)
    elif parsed.command == "export-plans":
        output = parsed.results_dir / "blind-plans"
        key = parsed.results_dir / "blind-plans-key.json"
        count = export_plans(parsed.results_dir, output, key, parsed.seed if parsed.seed is not None else int(time.time()))
        print(f"{count} plans -> {output} (key: {key})")


if __name__ == "__main__":
    main(sys.argv[1:])
