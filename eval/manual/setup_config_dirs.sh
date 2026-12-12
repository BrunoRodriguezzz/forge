#!/usr/bin/env bash
# Creates two Claude Code config dirs for the manual protocol: baseline (empty) and harness (this repo's claude/).
# Usage: setup_config_dirs.sh [target_dir]   (default: ~/.forge-eval)
set -euo pipefail

repo="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
target="${1:-$HOME/.forge-eval}"
harness="$target/harness"

mkdir -p "$target/baseline" "$harness"
cp "$repo/claude/CLAUDE.md" "$harness/CLAUDE.md"
rm -rf "$harness/agents" "$harness/hooks" "$harness/rules" "$harness/skills"
cp -R "$repo/claude/agents" "$repo/claude/rules" "$repo/claude/skills" "$harness/"
mkdir -p "$harness/hooks"
cp "$repo/claude/hooks/review-gate.sh" "$repo/claude/hooks/quality-gate.py" "$harness/hooks/"
chmod +x "$harness/hooks/"*
# The settings point at $HOME/.claude/hooks; with CLAUDE_CONFIG_DIR the scripts live in this config dir instead.
sed "s#\$HOME/.claude/hooks/#$harness/hooks/#g" "$repo/claude/settings.json" > "$harness/settings.json"

echo "baseline: CLAUDE_CONFIG_DIR=$target/baseline claude --permission-mode plan"
echo "harness:  CLAUDE_CONFIG_DIR=$harness claude --permission-mode plan"
