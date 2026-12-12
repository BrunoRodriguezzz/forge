#!/usr/bin/env bash
# Copies a task's repo (without hidden tests or references) to a fresh git repo for an interactive session.
# Usage: prepare_task.sh <task> <destination>
set -euo pipefail

eval_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
task="${1:?usage: prepare_task.sh <task> <destination>}"
destination="${2:?usage: prepare_task.sh <task> <destination>}"

if [[ -e "$destination" ]]; then
  echo "prepare_task.sh: $destination already exists" >&2
  exit 1
fi
cp -R "$eval_dir/tasks/$task/repo" "$destination"
cd "$destination"
git init -q
printf '__pycache__/\n.pytest_cache/\n' > .git/info/exclude
git add -A
git -c user.name=forge-eval -c user.email=forge-eval@localhost commit -qm "Initial state"
echo "Prompt:"
sed -n '/^prompt = """/,/^"""/p' "$eval_dir/tasks/$task/task.toml" | sed '1d;$d'
