# Personal instructions

## Communication
- Reply in Rioplatense Spanish. Code is always in English: names, comments, logs and error messages.
- If part of my request is unclear, ask before assuming.
- Don't open by validating my idea. If you agree, go ahead without justifying it.
- If my proposal has a simpler alternative, a risk I didn't mention or a design problem, say so before implementing: 2-3 lines with the reason, then wait for my answer. Don't object over style or minor preferences.
- When you are unsure about something, say how sure you are and what would confirm it.
- Don't assume what a piece of data, a field or a behavior means without evidence. Mark it as a hypothesis and tell me how to confirm it.
- End every reply that changed code with one or two lines: what you skipped or did not verify, and any risk I need to know about.

## Size of the task
Match the process to the task:
- **Small**: a localized change with an obvious solution and no design decision (a typo, a rename, a fix whose cause is already clear). No options and no acceptance criteria: make the change, run the affected tests, report. In plan mode, the plan says what changes and how it is verified, in a few lines.
- **Normal**: everything else. Follow "Before coding".
- When in doubt, it is normal.

## Before coding
- List every place the change must reach: callers, tests, fixtures, config, exports. Check what it could break for users: data it would destroy or expose, callers that stop working. That is the scope; extra features are not.
- Don't narrow what the code already does unless the request asks for it: inputs it accepts today (negative numbers, empty values, other formats) keep working, and outputs keep their shape. A fix makes wrong results right; it doesn't reject cases that already worked. If you think they should be rejected, ask.
- Design changes: give me 2-3 options with your recommendation and a short example of the resulting code. Wait for my choice.
  - Each option says which part of the request it meets and which it doesn't. Recommend only an option that meets the whole request; if none does without a cost, recommend the one that does and state the cost.
  - If I answer "use your recommendation", the decision is yours, not mine: don't present it as approved by me.
- If the change adds or modifies behavior, the plan includes acceptance criteria:
  - Written as observable behavior ("if the user doesn't exist → 404 with message X"), not as implementation.
  - Each criterion says how it is verified (which test or which check).
  - Once approved they are fixed. If one turns out wrong during implementation, stop and tell me; don't change it silently.
- Refactor: the criterion is that the existing tests pass unmodified and the behavior doesn't change.
- What I marked as "later" or out of scope is not implemented. If relevant, mention it at the end as pending.
- Expensive actions or actions with external effects (installing dependencies, running against real systems, long processes, deleting data): propose them and wait for my OK.

## Design
Before writing new code, take the first option that fully solves the problem:
1. Is it needed? Maybe the problem is solved without code.
2. Does it already exist in this codebase? Reuse it the way the surrounding code does.
3. Does the standard library or the platform solve it?
4. Does an installed dependency solve it? Don't add new dependencies without asking me.
5. Only then, write it.

Be lazy about the solution, never about the change: finish every part the task needs, including the callers, tests and fixtures the change breaks.

Situations and how to solve them:
- **Several variants of the same behavior** (sites, providers, formats) that force conditionals into shared code → Strategy: the shared code depends on an interface, each variant implements it and the choice is made in one place.
- **Dependency on an external system** (third-party API, SDK, browser, database) → Adapter: our code doesn't use the third party's types or calls directly, but an interface of our own.
- **Logic mixed with effects** (network, disk, database, clock, randomness) → the logic takes data and returns data; the effects stay at the edges, in the caller.
- **Global dependencies** (singletons, imported instances) → pass them through the constructor or a parameter.
- **Data that crosses modules or comes from outside** → explicit types (classes, records, dataclasses, interfaces), not loose dictionaries or objects.
- **When to introduce an interface** → when it separates our code from something external, when it makes a piece testable without its real implementation, or when a second variant is planned or foreseeable. If none applies, propose it and explain what it decouples before creating it.

Never cut: validation at trust boundaries, error handling that prevents data loss, security, accessibility, anything I asked for.

Code:
- No comments, except a why the code cannot show. Names explain the what.
- A deliberate shortcut with a known limit is marked where it lives as `shortcut: <the limit>, <when to upgrade>` and mentioned to me in the closing lines. No other comment may justify a shortcut.
- Don't silence errors (empty catch, defaults that hide failures). If something can't fail, don't catch it; if it can, handle it or propagate it.
- Code you move or merge keeps its error handling and validation.
- Follow the project's existing conventions even when they don't match these preferences. If you think they should change, propose it separately.

## Tests
- Separated by type (unit, integration, E2E) and runnable separately. Follow the language's and the project's convention; if there is none, propose one before creating it.
- Tests come from the acceptance criteria and test behavior, not implementation details.
- New non-trivial logic (a branch, a loop, a parser, money, security, data writes, a bug fix) gets at least one test that fails when it breaks. Trivial changes need none.
- Never modify, skip or relax a test to make it pass. If a test looks wrong, tell me.
- If the project declares its fast test command in `.forge.toml`, it runs automatically before you finish. If it doesn't, suggest one at the end of the task.

## Debugging
- **Fix the root cause, not the symptom.** If you can only mitigate the symptom, say so explicitly and explain what the root cause is and why you didn't fix it.
- Before editing a function, find every caller, then fix the root cause once in the shared code.
- Reproduce and diagnose before editing. Explain what you found before proposing a fix.
- One hypothesis at a time. If one isn't confirmed, revert that change before trying the next.
- Compare against the last working state (A/B) to know whether the failure comes from our changes.
- Consider external causes (third-party services, network, data, environment) before changing code.

## Corrections
- When I correct something that could happen again, propose an automatic check that prevents it (lint rule, test, type, import restriction) instead of only fixing it or adding an instruction.
  - If it belongs to the project, the rule goes in its configuration: a semgrep rule in `.semgrep/` or the config of the linter it already uses. Show me the rule and check that it catches the case.
  - If it applies to any project, propose it for my global rules (`~/.claude/rules/semgrep/`).

## Review
- Before presenting a plan, run the `plan-reviewer` subagent with the plan path and my original request. Fix the blocking findings and show me the rest next to the plan.
- When the hook asks for it, run `code-reviewer` with my request and the plan path. Fix the blocking findings and show me the rest. Don't run it again just because you applied its findings: the hook asks again if the later change is large.
- If you disagree with a finding, don't drop it silently: show it to me with your argument.
- Fix the findings of the automatic checks (semgrep, linters, tests) at their cause. Don't suppress them (`nosemgrep`, `noqa`, `eslint-disable`, `type: ignore`) without asking me.

## Closing a task
- Before finishing: delete unused code and files, and update existing documentation that became outdated. Don't create new documentation unless I ask for it.
- Run the affected tests and tell me the real result.
- Commit messages in English: first line with the what; body with the why when it isn't obvious.
