#!/usr/bin/env bash
# Forces plan-reviewer before ExitPlanMode and code-reviewer before finishing a turn that edited code.
# Usage: review-gate.sh <post-edit|subagent-stop|exit-plan|stop>  (hook JSON on stdin)
set -euo pipefail

# Applying a review's findings edits code again, and each edit would ask for another review.
# After the first review, changes up to this many lines are left to the deterministic checks.
MAX_UNREVIEWED_LINES=10

input=$(cat)
field() { jq -r "$1 // empty" <<<"$input"; }

session=$(field .session_id)
[[ -n "$session" ]] || exit 0
state="${HOME}/.claude/state/review-gate/${session}"
mkdir -p "$state"

case "${1:-}" in
  post-edit)
    file=$(field '.tool_input.file_path // .tool_input.notebook_path')
    project="${CLAUDE_PROJECT_DIR:-$(field .cwd)}"
    if [[ -n "$file" && -n "$project" && "$file" == "$project"/* ]]; then
      touch "$state/code-dirty"
      changed=$(jq -r '
        def lines: if . == null or . == "" then 0 else split("\n") | length end;
        .tool_input as $t
        | if $t.edits then [$t.edits[] | [(.old_string | lines), (.new_string | lines)] | max] | add
          elif $t.content != null then $t.content | lines
          elif $t.new_source != null then $t.new_source | lines
          else [($t.old_string | lines), ($t.new_string | lines)] | max end' <<<"$input")
      echo $(( $(cat "$state/lines-since-review" 2>/dev/null || echo 0) + changed )) > "$state/lines-since-review"
    fi
    ;;

  subagent-stop)
    case "$(field .agent_type)" in
      code-reviewer)
        rm -f "$state/code-dirty" "$state/lines-since-review"
        touch "$state/code-reviewed"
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
    [[ "$(field .stop_hook_active)" == "true" ]] && exit 0
    [[ -f "$state/code-dirty" ]] || exit 0
    changed=$(cat "$state/lines-since-review" 2>/dev/null || echo 0)
    if [[ -f "$state/code-reviewed" ]] && (( changed <= MAX_UNREVIEWED_LINES )); then
      jq -n --arg m "review-gate: ${changed} changed lines since the last code review were not reviewed again (threshold: ${MAX_UNREVIEWED_LINES})." \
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
