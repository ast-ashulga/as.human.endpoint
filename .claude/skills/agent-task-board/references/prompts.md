# Prompt templates for the orchestrator

Subagents start with zero context. Everything they need is either in the prompt or in a file the prompt points to by absolute path.
Fill the `<placeholders>`; keep the structure. These are distilled from a 14-task run with ~39 subagents where they worked well.

Contents: 1 Implementer · 2 Task reviewer · 3 Scoped re-review · 4 Fix round · 5 Preflight scan · 6 Final whole-branch review · 7 Docs-sync

Common conventions
- `<PLAN>` = plan directory (e.g. `docs/plan`), `<RUN>` = a durable folder for run artifacts (diffs, reports); put it under `<PLAN>/journal/` or another folder in the repo that is gitignored on purpose, never only in a temp dir.
- Ask for a fixed final message shape (status, sha, one-line test summary, concerns, report path). It keeps your context small; the long report goes to a file.
- Review diffs are packaged to a file once (`git diff -U10 base..head`) and every reviewer reads that file, so reviewers don't each crawl the repo.

---

## 1. Implementer

> You are implementing task <ID> (<title>) of <project>, in <repo-abs-path> on branch <branch> (already checked out). <Which earlier tasks are committed.> <Who else is working concurrently and on which files; you only touch your own.> <One sentence on stakes, e.g. "Money code: errors are expensive.">
>
> Read first, in this order: `<PLAN>/tasks/<ID>-*.md` (your requirements, use its exact values verbatim), `<PLAN>/contracts.md` (only the sections the card cites), the source-doc lines the card cites. Binding rulings: `<PLAN>/rulings.md` (R<a>, R<b> apply to you; know the rest).
>
> Rules:
> - Change only the files in the card's `files:` plus your journal `<PLAN>/journal/<ID>.md`. Do NOT edit cards, the contract or BOARD.md. Keep contract signatures exactly.
> - Do not call code from tasks outside your `depends_on`; build preconditions with the shared test helpers or direct fixtures.
> - TDD: write the tests first and watch them fail, then implement. Run the card's `verify`, then the full suite once before committing.
> - If the card conflicts with the contract or spec, follow the authority order (<spec> > <contract> > card), log it in your journal, and continue; if the task truly cannot be done without a contract change or a file you don't own, stop and say BLOCKED.
> - You never dispatch subagents. Self-review your diff before reporting.
> - Commit on <branch> only: one commit `<ID>: <title>` (+ attribution line if the repo uses one); `git add` explicit paths, never `-A`. No push, no branch switching. If git reports index.lock, wait and retry.
>
> Write the full report (implemented, test commands and output, deviations, concerns) to `<RUN>/task-<ID>-report.md`.
> Final message, at most 12 lines: `Status` (DONE | DONE_WITH_CONCERNS | BLOCKED | NEEDS_CONTEXT), commit sha + subject, one-line test summary, concerns, report path.

Give the model the card's `model:` tier. If `advisor: true` and the executor has no advisor tool, say so in the ledger and ask the reviewer for extra scrutiny instead.

## 2. Task reviewer (read-only)

> You are reviewing one task's implementation (<ID>: <what it is>) of <project>: first spec compliance, then code quality. Task-scoped gate, not a merge review. Read-only: do not modify the working tree, index, HEAD or branches; another agent may be committing concurrently, so rely on the diff file. Do NOT spawn subagents.
>
> Requested: card `<PLAN>/tasks/<ID>-*.md`; contract `<PLAN>/contracts.md` §<n>; source of truth `<doc>`. Authority order: <spec> > <contract> > card. Binding rulings: `<PLAN>/rulings.md` (R..).
> Implementer's report (unverified - do not trust it): `<RUN>/task-<ID>-report.md`. Diff: `<RUN>/task-<ID>-diff.md`.
> Read the diff once; go beyond it only to check a concrete named risk (name the risk, then check it).
> <Task-specific adversarial checklist: 4-7 bullets of the ways THIS module can be wrong - invariants, races, state-machine illegal transitions, trust boundary, idempotency, etc.>
> You may run a focused test or a tiny read-only probe only for a specific doubt.
>
> Severity: Critical/Important = cannot trust until fixed; Minor = polish.
> Output, starting directly: `### Spec Compliance` (OK/FAIL with file:line; cannot-verify), `### Strengths`, `### Issues` (severity, file:line, why, a concrete failing scenario, fix), `### Assessment` (Approved | Needs fixes). Final message at most 45 lines.

Why the checklist matters: a generic "review this" returns generic praise. A reviewer told *how this module breaks* found real security and money bugs in the reference run.

## 3. Scoped re-review (after a fix round)

> Scoped re-review of a fix round for <ID>. Read-only (same constraints as above). Open findings - give each a verdict ADDRESSED / NOT ADDRESSED with file:line evidence:
> A. <finding as originally stated, with the required behaviour and the tests that must exist>
> B. ...
> Fix diff: `<RUN>/task-<ID>fix<n>-diff.md`. Review only the fix diff. Look especially for a bypass of the rule being fixed and for regressions in neighbouring cases. Flag new Critical/Important breakage in the fix diff only; everything else goes under "Deferred".

Scoping keeps the loop cheap and prevents reviewers from re-litigating approved code every round.

## 4. Fix round

Send the open findings (copied verbatim from the review, Critical and Important only) back to the **same implementer** if it is still reachable (SendMessage), otherwise to a fresh agent of the same tier with the original card plus the findings. Same rules as the implementer prompt: own files only, one commit `<ID>: fix review findings (...)`, tests for each finding. Cap at 5 rounds; after that, mark the card `blocked`, write the disagreement in the ledger and ask the owner.

Minor findings are not fixed in the round. Park them in the ledger ("Deferred minors") and fold them into the card of the task that will touch that code.

## 5. Preflight conflict scan (once, before the first dispatch)

> Read-only pre-flight scan of a build plan. Do NOT edit repo files, do NOT spawn subagents. Read `<PLAN>/README.md`, `<PLAN>/contracts.md` and every card `<first>..<last>`. Authority order for conflicts: <spec> > <contract> > cards.
> Produce a table in `<RUN>/preflight.md`: conflict | where (file:line, file:line) | which side wins | proposed ruling | affected cards. Look for: two cards owning the same file, a task using a function that a later task creates, signatures that differ between contract and card, undefined names, missing dependencies, ordering that `depends_on` doesn't express, test preconditions that need a task outside `depends_on`.
> Final message at most 15 lines.

Turn each accepted conflict into a ruling (R1..Rn). In the reference run this found 5 conflicts that would otherwise have shown up as mid-run BLOCKED reports.

## 6. Final whole-branch review (strongest tier, once, after the last task)

> Whole-branch review of <branch> against <base>, read-only. Focus on what per-task reviewers cannot see: cross-module consistency, integration seams, contract vs code drift, the trust boundary, tests that depend on order or on global state, docs that now lie. Run the full suite twice (second time with randomized or reversed order if available).
> Output: Critical / Important / Minor with file:line and a concrete scenario. Say explicitly what you did not verify.

Then: one code-fix agent (code and tests only) and, in parallel, one docs-sync agent (section 7), then a scoped re-review of that fix wave.

## 7. Docs-sync (the one authorized exception to "only the orchestrator writes cards")

> You are the docs-sync agent for the wrap-up of <stage>. You may edit docs and plan files only; a code-fix agent is working concurrently on source and tests. First read the docs' own rules file (<docs/CLAUDE.md or similar>). The facts to record come from the implemented code and the per-task journals (authoritative about what was really built); verify every signature against the code before writing it into the contract. Todo list: `<RUN>/docs-todo.md`; rulings: `<PLAN>/rulings.md`. Apply the edits minimally; do not restructure. Run `board.py --check` when done. Do not commit.

Grant this exception explicitly in the prompt, as above; otherwise executors must not touch cards or contracts.
