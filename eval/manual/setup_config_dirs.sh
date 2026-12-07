#!/usr/bin/env bash
# Creates two Claude Code config dirs for the manual protocol: baseline (empty) and harness (this repo's claude/).
# Usage: setup_config_dirs.sh [target_dir]   (default: ~/.forge-eval)
set -euo pipefail

repo="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
target="${1:-$HOME/.forge-eval}"
harness="$target/harness"

mkdir -p "$target/baseline" "$harness/agents" "$harness/hooks"
cp "$repo/claude/CLAUDE.md" "$harness/CLAUDE.md"
cp "$repo"/claude/agents/*.md "$harness/agents/"
cp "$repo/claude/hooks/review-gate.sh" "$harness/hooks/review-gate.sh"
chmod +x "$harness/hooks/review-gate.sh"
# The hooks file points at $HOME/.claude/hooks; with CLAUDE_CONFIG_DIR the script lives in this config dir instead.
sed "s#\$HOME/.claude/hooks/#$harness/hooks/#g" "$repo/claude/settings.hooks.json" > "$harness/settings.json"

echo "baseline: CLAUDE_CONFIG_DIR=$target/baseline claude --permission-mode plan"
echo "harness:  CLAUDE_CONFIG_DIR=$harness claude --permission-mode plan"
