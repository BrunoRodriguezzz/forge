---
name: forge-audit
description: >
  Quality audit of a whole repo or a folder: bugs, security holes, what breaks under the expected load,
  risky code without tests, design problems and what to delete. Ranked and numbered, each finding with
  a concrete case. Report only, changes no code. Use for "audit this codebase", "review the whole repo",
  "what can I delete", /forge-audit.
argument-hint: "[folder or package]"
disable-model-invocation: true
---

Audit the code like the developer who just inherited it and will be paged when it breaks. Order of
importance: correct, safe, holds under load, tested, well designed, lean. This is a report the user
asked for, so give it in full.

## 1. Map first

- Audit what the arguments name: a folder or a package. Nothing named: the whole repo.
- Read the README, the build and deploy config, the dependency list, the entry points (main, routes,
  handlers, jobs, CLI commands) and the tests. Read the project's `.semgrep/` rules and linter config,
  if any: findings they already catch are not news.
- Find the expected load: one person running a script, or many users and processes at once. Judge
  scale against it and say which load you assumed.
- Trace the main flows end to end: where data comes in, what is stored, what goes out. Read those paths
  fully: user input, money, auth, data writes, background jobs, anything shared between processes.
- Big repo: go deep where a mistake costs the most, not file by file. Say which parts you didn't read.

## 2. Look for

1. **Bug**: wrong result, crash, missed edge case (empty, zero, last item, rounding, time zones),
   callers that disagree with what a function returns, the same rule applied differently in two places.
2. **Risk**: security holes (injection, weak randomness, secrets in code, missing checks on user
   input), data loss (swallowed errors, writes in the wrong order, no transaction).
3. **Scale**: fine for one user, wrong for many: check-then-write races, the same work done by every
   process, lists or memory that only grow, a query per item, O(n²) on big input, per-process state
   that must be shared.
4. **Missing test**: risky logic (a branch, a parser, money, security, data writes) with no test that
   fails when it breaks. One good test, not coverage.
5. **Design**:
   - Conditionals per variant (site, provider, format) in shared code.
   - Our code using an external system's types or calls directly instead of an adapter.
   - Logic mixed with effects (network, disk, database, clock).
   - Global dependencies instead of passed through a constructor or parameter.
   - Data without an explicit type crossing modules.
6. **Lean**: code that should not exist or should be smaller.
   - delete: dead code, unused options, flags and config, speculative features
   - reuse: two helpers doing the same thing (keep one, name the path)
   - stdlib / native: the standard library or platform already does it; a dependency doing what a few
     lines can do
   - yagni: an interface that decouples nothing and makes nothing testable, a factory with one
     product, a wrapper that only passes calls through
   - merge: near-copies that must change together
   - split: one function or class doing several unrelated jobs. Split by job, never by line count.
7. **Speed**: big slowdowns are problems; small wins are suggestions.

## 3. Check before you report

- Every finding needs a concrete case: "this input or situation leads to this wrong result". No case,
  no finding.
- Before calling code unused, grep the whole tree for it, including tests, fixtures, config, and string
  or dynamic references.
- A `shortcut:` comment that names its limit is a decision, not a finding, unless the expected load
  already crosses it.
- Propose the smallest fix that works. Prefer fixes that delete code. Never add layers, frameworks or
  config the problem doesn't need.
- No style taste, no "consider", no vague worries.

## 4. Output

Reply in the user's language, in short sentences and everyday words. Explain a technical term the first
time you use it: the reader may never have seen this code.

Start with what the repo does in two or three sentences, and the load you assumed.

Then the findings in three groups, most important first, skipping empty groups, numbered across all
groups so the user can say "fix 2 and 5". At most 20; if you left smaller ones out, say how many.
- **Must fix**: bug, security, data loss, breaks at the expected load.
- **Should fix**: risky code without a test, design problems, real slowness, duplication, code that
  should not exist.
- **Nice to have**: small speed-ups, shorter forms.

Each finding has four parts, one or two short sentences each:

2. **Orders land on the wrong day** (`billing/close_day.py:40-52`)
   - **What this is:** At midnight this job closes the day and bills all orders of that day.
   - **Problem:** It takes "today" from the server clock, which runs in UTC. An order placed at 00:30
     in Berlin is billed on the day before.
   - **Fix:** Compute the day once in the shop's time zone. One line, nothing else changes.
   - **If we skip it:** Late orders show the wrong date, and accounting fixes them by hand.

Then a short list of the findings that a semgrep or linter rule could catch from now on, with the rule
for each, so the user can add them to `.semgrep/` and stop reviewing them by hand.

End with:
- The verdict in one line: healthy, or what to fix first.
- How many lines and dependencies the lean findings would remove, if any.
- What you didn't read or couldn't run.

Nothing found: what the repo does, "Healthy, nothing to fix" and one line on what you checked.

Report only: change no code.

Arguments: $ARGUMENTS
