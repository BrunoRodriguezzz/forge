from pathlib import Path

from forge_eval.tasks import load_tasks

TASKS_DIR = Path(__file__).resolve().parents[1] / "tasks"
ALL_TASKS = load_tasks(TASKS_DIR)
