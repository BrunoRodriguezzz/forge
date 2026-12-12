---
name: forge-review
description: >
  Review a change on demand with the code-reviewer subagent: uncommitted changes, a commit, a branch,
  a range or a PR. Lists findings, changes no code. Use for "review this", "review the last commit",
  "review my branch", /forge-review.
argument-hint: "[commit | branch | range | PR] [what the change was for]"
disable-model-invocation: true
---

Review a change with the `code-reviewer` subagent, so a review on demand uses the same criteria as the
review the hooks ask for.

1. Work out what to review from the arguments: a commit, a branch (against its merge base with the
   default branch), a range or a PR. Nothing named: the uncommitted changes, or the last commit if
   there are none.
2. Work out what the change was for: the arguments, the conversation, the commit messages or the PR
   description. If none says it, say so to the subagent instead of guessing.
3. Run `code-reviewer` with what to review, what the change was for and the plan path if this session
   has one.
4. Show its findings as it returned them, numbered, so the user can say "fix 2 and 5". Don't fix
   anything until the user asks.

Arguments: $ARGUMENTS
