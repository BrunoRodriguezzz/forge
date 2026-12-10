---
name: forge-debt
description: >
  List every `shortcut:` comment in the repo as a debt ledger, built from the code each time so it
  never goes stale. Report only, changes nothing. Use for "what shortcuts did we take", "list the
  debt", /forge-debt.
argument-hint: "[path | marker word]"
disable-model-invocation: true
---

Every deliberate shortcut is marked in the code as `shortcut: <the limit>, <when to upgrade>`. This
collects them in one list so a shortcut can't quietly become permanent. The list is never saved: the
code is the source, so it can't go stale.

## Scan

Grep the repo for the marker in comments, skipping what git ignores:

`git grep -nE '(#|//|/[*]|--) ?shortcut:'`

Outside a git repo, use `grep -rnE` with the same pattern and skip dependency and build folders. If
the arguments name a path, scan only that path. If they name another marker word (`TODO`, `HACK`),
grep for that word instead.

Each hit is one row. Skip hits that are not a deferral, like a note about a keyboard shortcut.

## Output

One row per marker, grouped by file:

`<file>:<line>: <what was simplified>. Limit: <the limit>. Upgrade: <when to revisit>.`

Tag `no-trigger` every marker that names no limit or no upgrade path: those are the ones that rot.
Want an owner per row? Add `git blame -L<line>,<line>`.

End with `<N> shortcuts, <M> without a trigger.` Nothing found: `No shortcuts in the code.`

Arguments: $ARGUMENTS
