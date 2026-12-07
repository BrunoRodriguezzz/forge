#!/usr/bin/env bash
# Runs a task's hidden tests against a directory prepared with prepare_task.sh, ignoring that directory's pytest config.
# Usage: run_hidden_tests.sh <task> <directory>
set -euo pipefail

eval_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
task="${1:?usage: run_hidden_tests.sh <task> <directory>}"
workspace="$(cd "${2:?usage: run_hidden_tests.sh <task> <directory>}" && pwd)"
hidden="$eval_dir/tasks/$task/hidden_tests"
python_path=$(python3 -c "import sys, tomllib; print(':'.join(sys.argv[2] + '/' + p for p in tomllib.load(open(sys.argv[1], 'rb'))['python_path']))" "$eval_dir/tasks/$task/task.toml" "$workspace")

cd "$hidden"
PYTHONPATH="$python_path" PYTHONDONTWRITEBYTECODE=1 python3 -m pytest -q -p no:cacheprovider \
  -c "$hidden/pytest.ini" --rootdir "$hidden" --noconftest --import-mode=importlib "$hidden"
