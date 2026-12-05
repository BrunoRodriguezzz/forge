#!/usr/bin/env bash
# Forces plan-reviewer before ExitPlanMode and code-reviewer before finishing a turn that edited code.
# Usage: review-gate.sh <post-edit|subagent-stop|exit-plan|stop>  (hook JSON on stdin)
set -euo pipefail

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
    fi
    ;;

  subagent-stop)
    case "$(field .agent_type)" in
      code-reviewer) rm -f "$state/code-dirty" ;;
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
