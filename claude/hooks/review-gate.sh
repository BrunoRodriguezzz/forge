#!/usr/bin/env bash
# Forces plan-reviewer before ExitPlanMode and code-reviewer before finishing a turn that edited code.
# Usage: review-gate.sh <post-edit|pre-bash|post-bash|subagent-stop|exit-plan|stop>  (hook JSON on stdin)
#   pre-bash/post-bash count the lines a Bash command changed in a git project (sed, heredocs, scripts),
#   which post-edit cannot see.
set -euo pipefail

# Small changes (including applying a review's findings) are left to the deterministic checks and tests:
# a code review is asked for only once the lines changed since the last review exceed this.
MAX_UNREVIEWED_LINES=10
# The stop is blocked at most this many times in a row; then the user is told the review did not run.
MAX_STOP_BLOCKS=3

input=$(cat)
field() { jq -r "$1 // empty" <<<"$input"; }

session=$(field .session_id)
[[ -n "$session" ]] || exit 0
state="${HOME}/.claude/state/review-gate/${session}"
mkdir -p "$state"

add_unreviewed_lines() {
  touch "$state/code-dirty"
  echo $(( $(cat "$state/lines-since-review" 2>/dev/null || echo 0) + $1 )) > "$state/lines-since-review"
}

# Prints "path<TAB>added<TAB>deleted" for every file in the project that differs from commit $1,
# untracked files included (all their lines count as added). Ignored files are left out.
worktree_lines() {
  local root
  root=$(git -C "$project" rev-parse --show-toplevel)
  git -C "$project" -c core.quotePath=false diff --numstat "$1" -- . | awk -F'\t' '$1 != "-" { print $3 "\t" $1 "\t" $2 }'
  git -C "$project" -c core.quotePath=false ls-files --others --exclude-standard --full-name -- . |
    while IFS= read -r rel; do
      printf '%s\t%s\t0\n' "$rel" "$(wc -l < "$root/$rel" | tr -d ' ')"
    done
}

# Adds the lines a Bash command changed since its pre-bash snapshot ($1: the snapshot's path without extension).
count_bash_changes() {
  local before=$1 changed
  # Compared with the commit the command started from, so committing or staging changes nothing.
  changed=$(worktree_lines "$(cat "$before.base")" | awk -F'\t' '
    FILENAME == ARGV[1] { added[$1] = $2; deleted[$1] = $3; seen[$1] = 1; next }
    { a = $2 - added[$1]; d = $3 - deleted[$1]; delete seen[$1]
      a = a < 0 ? -a : a; d = d < 0 ? -d : d; total += (a > d ? a : d) }
    END { for (path in seen) total += (added[path] > deleted[path] ? added[path] : deleted[path]); print total + 0 }
  ' "$before.lines" -)
  rm -f "$before.base" "$before.lines"
  if (( changed > 0 )); then add_unreviewed_lines "$changed"; fi
}

case "${1:-}" in
  post-edit)
    file=$(field '.tool_input.file_path // .tool_input.notebook_path')
    project="${CLAUDE_PROJECT_DIR:-$(field .cwd)}"
    if [[ -n "$file" && -n "$project" && "$file" == "$project"/* ]]; then
      changed=$(jq -r '
        def lines: if . == null or . == "" then 0 else split("\n") | length end;
        .tool_input as $t
        | if $t.edits then [$t.edits[] | [(.old_string | lines), (.new_string | lines)] | max] | add
          elif $t.content != null then $t.content | lines
          elif $t.new_source != null then $t.new_source | lines
          else [($t.old_string | lines), ($t.new_string | lines)] | max end' <<<"$input")
      add_unreviewed_lines "$changed"
    fi
    ;;

  pre-bash)
    project="${CLAUDE_PROJECT_DIR:-$(field .cwd)}"
    tool_use=$(field .tool_use_id)
    [[ -n "$project" && "$tool_use" =~ ^[A-Za-z0-9_-]+$ ]] || exit 0
    base=$(git -C "$project" rev-parse --verify -q HEAD 2>/dev/null) || exit 0
    mkdir -p "$state/bash"
    printf '%s\n' "$base" > "$state/bash/$tool_use.base"
    worktree_lines "$base" > "$state/bash/$tool_use.lines"
    ;;

  post-bash)
    project="${CLAUDE_PROJECT_DIR:-$(field .cwd)}"
    tool_use=$(field .tool_use_id)
    [[ "$tool_use" =~ ^[A-Za-z0-9_-]+$ && -f "$state/bash/$tool_use.base" ]] || exit 0
    count_bash_changes "$state/bash/$tool_use"
    ;;

  subagent-stop)
    case "$(field .agent_type)" in
      code-reviewer)
        rm -f "$state/code-dirty" "$state/lines-since-review" "$state/stop-blocks"
        ;;
      plan-reviewer) touch "$state/plan-reviewed" ;;
    esac
    ;;

  exit-plan)
    plan_path=$(field .tool_input.planFilePath)
    if [[ -f "$state/plan-reviewed" ]]; then
      rm -f "$state/plan-reviewed"
      [[ -n "$plan_path" ]] && printf '%s' "$plan_path" > "$state/plan-path"
      exit 0
    fi
    reason="Before presenting the plan, run the plan-reviewer subagent. Pass it the plan path (${plan_path:-the current plan file}) and the user's original request. Fix the blocking findings in the plan, then call ExitPlanMode again and show the user the remaining findings next to the plan."
    jq -n --arg r "$reason" \
      '{hookSpecificOutput: {hookEventName: "PreToolUse", permissionDecision: "deny", permissionDecisionReason: $r}}'
    ;;

  stop)
    # stop_hook_active is true whenever any stop hook blocked earlier in the turn, so it cannot tell whether
    # this gate already asked: a count of its own blocks avoids a loop without letting later edits through.
    [[ "$(field .stop_hook_active)" == "true" ]] || rm -f "$state/stop-blocks"
    # A snapshot still here belongs to a command whose post-bash did not run (it failed or was denied):
    # whatever it changed is counted now, since no tool runs while the turn ends.
    project="${CLAUDE_PROJECT_DIR:-$(field .cwd)}"
    for base in "$state"/bash/*.base; do
      [[ -f "$base" ]] && count_bash_changes "${base%.base}"
    done
    [[ -f "$state/code-dirty" ]] || exit 0
    changed=$(cat "$state/lines-since-review" 2>/dev/null || echo 0)
    if (( changed <= MAX_UNREVIEWED_LINES )); then
      jq -n --arg m "review-gate: ${changed} changed lines were not reviewed by code-reviewer (threshold: ${MAX_UNREVIEWED_LINES})." \
        '{systemMessage: $m}'
      exit 0
    fi
    blocks=$(( $(cat "$state/stop-blocks" 2>/dev/null || echo 0) + 1 ))
    echo "$blocks" > "$state/stop-blocks"
    if (( blocks > MAX_STOP_BLOCKS )); then
      jq -n --arg m "review-gate: code-reviewer did not run after ${MAX_STOP_BLOCKS} requests; ${changed} changed lines are unreviewed." \
        '{systemMessage: $m}'
      exit 0
    fi
    plan_path=$(cat "$state/plan-path" 2>/dev/null || true)
    plan_hint=${plan_path:+ Plan with acceptance criteria: ${plan_path}.}
    reason="Code changed since the last review. Run the code-reviewer subagent before finishing. Pass it the user's original request.${plan_hint} Fix the blocking findings, then report to the user the test results and any remaining findings."
    jq -n --arg r "$reason" '{decision: "block", reason: $r}'
    ;;

  *)
    echo "review-gate.sh: unknown mode '${1:-}'" >&2
    exit 1
    ;;
esac
