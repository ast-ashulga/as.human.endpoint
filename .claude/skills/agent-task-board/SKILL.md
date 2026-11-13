---
name: agent-task-board
description: Plan, dispatch and track a multi-task project built by several AI agents/subagents, with a generated status board (BOARD.md) driven by task-card frontmatter. Use whenever the user wants to decompose work into tracked tasks for agents, "act as a manager of sub-agents", orchestrate implementer and reviewer subagents, show project progress/status, keep a task board or ledger, split a spec into parallel waves, run `board.py`, or resume/continue a plan in docs/plan (or any plan folder with tasks/*.md cards). Also use when asked to reuse the HEP docs/plan technique in another project. Covers roles (who may write what), status lifecycle, the dispatch-review-fix loop, rulings log, commit policy and model-tier choice.
---

# Agent task board

A way to run a project through many agents without losing track of it. The whole idea is three things that stay in sync because only one party writes each of them:

1. **Task cards** (`tasks/Txx-*.md`) - one file per task; the frontmatter (status, model, dependencies, files, verify command) is the single source of truth, the body is a self-contained brief for the cheapest agent that can do the job.
2. **`board.py`** - a stdlib script that validates the plan and generates `BOARD.md` (progress bars per wave, ready / in progress / review / blocked tables, dependency graph). Nobody edits the board by hand, so it cannot drift.
3. **An orchestrator** - the main agent. It is the only writer of cards, contract and board. It dispatches executors, gates their work with reviewers, and records decisions.

Why this shape: parallel agents conflict when two of them write the same file, and they drift when status lives in prose. Single-writer files plus a generated view remove both problems, and the validator turns "two tasks quietly touch the same file" into an error before any agent starts.

## When not to use it

A task of a few steps, or work one agent can finish in one sitting, does not need cards and a board. Use this when there are roughly 5+ tasks, parallelism, several agent tiers, or a human who wants to see progress at a glance.

## Layout (default `docs/plan/`, any folder works)

```
<plan>/
  README.md        roles, statuses, protocol (adapt from this skill's text; keep it short)
  contracts.md     shared interfaces/DDL/error codes - the common language of all cards (orchestrator-owned)
  tasks/Txx-name.md  cards   (files starting with "_" are templates and ignored)
  journal/<id>.md  one executor's log per task (executor-owned, one writer per file)
  journal/_ledger.md  orchestrator's run log     rulings.md  binding decisions
  board.py  BOARD.md  board.json (optional: title, wave names, model list)
```

Bootstrap: `mkdir -p <plan>/tasks <plan>/journal`, copy `scripts/board.py` into `<plan>/`, copy `assets/rulings-template.md` to `<plan>/rulings.md` and `assets/ledger-template.md` to `<plan>/journal/_ledger.md`, write cards from `assets/card-template.md`, then `python3 <plan>/board.py`. Put `board.json` next to it for wave names.

## Roles and who may write what

| Role | Writes | Never writes |
|---|---|---|
| **Orchestrator** (main agent; strong model or the human) | card `status`/`owner`/content, `contracts.md`, `rulings.md`, ledger, `BOARD.md` (via the script), board commits | product code - it manages, it does not do the job |
| **Executor** (subagent of the card's `model` tier) | only the card's `files:` and its own `journal/<id>.md` | cards, contract, board, other tasks' files; never spawns subagents |
| **Reviewer** (subagent, read-only) | nothing in the repo | everything |
| **Advisor** (`advisor: true`) | nothing; consulted before coding and before handoff | everything |
| **Human gate** (`model: human`) | live runs and decisions agents cannot do | agents skip these cards |
| **Owner** | approves commits | - |

One narrow exception: for a wrap-up docs sync the orchestrator may explicitly authorize a docs agent to edit cards and the contract. Say so in that agent's prompt; otherwise the rule holds.

## Status lifecycle

`todo` -> `in_progress` (on dispatch, with `owner`) -> `review` (executor reported done; optional) -> `done` (reviewer approved, tests green, committed) or `blocked`.

`board.py` derives a 🟦 *ready* state: `todo` with every dependency `done`. Only the orchestrator changes status, with `--set`. The script refuses an illegal move (e.g. `todo -> done`), a task going active before its dependencies are `done`, and `in_progress` without an owner; `--force` bypasses these and the reason goes in the ledger.

## Designing the plan

Do this before dispatching anything; a bad card costs more than a bad line of code because every agent inherits it.

- **Slice by file ownership, not just by feature.** If two tasks that can run at the same time need the same file, split the file (a package instead of one module) or add a dependency. `board.py` checks this; treat its errors as design feedback.
- **Cards are self-contained briefs.** Goal, exact doc sections to read (with line numbers), numbered steps, the rules quoted inline (formulas, error codes, thresholds), named tests, "done when", "do not". The cheaper the model, the more the card must carry.
- **Shared contract first.** Put signatures, schemas, error codes and event names in `contracts.md` so tasks code against it instead of against each other. Tests build preconditions with shared helpers, not by calling code that a parallel task owns.
- **Cut an early walking skeleton** (thin end-to-end slice), then deepen in parallel lanes. Put human gates (live run, approval) after the skeleton and at the end.
- **Pick the cheapest tier that works.** haiku: mechanical, fully specified, thin layers. sonnet: ordinary engineering with clear rules. opus: state machines, deadlines, ordered checks inside one transaction, restartable dialogs. `advisor: true` when mistakes are expensive: money, races, trust boundary, many rules. The owner may override tiers; record it in the ledger.
- **Keep a coverage matrix** (acceptance criterion / tool / error / event -> task) if the spec is large, so gaps are visible before work starts.
- Cards for later waves may be marked "re-check after <gate>"; they are cheap to rewrite until dispatched.

## The orchestrator loop

Setup once: branch policy and commit policy agreed with the owner (below), ledger header, `board.py --check` clean, a **preflight conflict scan** (prompt 5) turned into rulings.

Per task:

1. `python3 <plan>/board.py --ready --no-human` - pick tasks whose dependencies are `done`. Dispatch several only if their `files:` are disjoint (the validator guarantees this for tasks it considers parallel).
2. `board.py --set Txx status=in_progress owner=<tier>-impl` (read its output - it prints errors), note the base sha in the ledger.
3. Dispatch the implementer with prompt 1 at the card's tier; include relevant rulings.
4. On `DONE`: package the diff to a file; optionally `--set Txx status=review`.
5. Dispatch a task reviewer (prompt 2) with a module-specific adversarial checklist, tier at least as strong as the implementer.
6. `Needs fixes` -> fix round (prompt 4) -> scoped re-review (prompt 3); repeat up to 5 rounds, then `blocked` and ask the owner. Minor findings are parked, not fixed.
7. Approved -> `--set Txx status=done`, regenerate, commit `board: Txx done[, Tyy in progress]`, update the ledger.
8. `BLOCKED` from an executor -> `--set Txx status=blocked`, decide: fix the contract/card (orchestrator edit, then back to `in_progress`), or ask the owner.

After the last task: **final whole-branch review** with the strongest tier (prompt 6), then a fix wave and docs sync, and one more scoped re-review. Report to the owner with the rulings you made and anything unverified (live runs, external services).

While a task is in review, dispatch the next *independent* task (all its dependencies already `done`) and keep the ledger current. Never start a task on top of one that is still in review.

Use cheap helpers for volume: a locator agent to find code, a log-reader agent for long test output, so the orchestrator's context holds decisions rather than logs.

## Rulings

When a card and the contract disagree, a reviewer finds a systemic issue, or an executor needs a decision, write a numbered ruling in `rulings.md` (`R<n>`: rule, applies to, why). Rulings are binding and override card text. Executors and reviewers cannot see the orchestrator's memory, so paste the applicable rulings (or at least their numbers plus the file path) into every prompt. Fold them into the contract and cards at wrap-up and mark them folded.

Security and invariant findings from reviewers become rulings immediately, because they usually bind tasks that haven't started yet.

## Commit policy

Ask the owner once at the start: may the orchestrator commit board updates and task commits, and where (a work branch only? never `main`? push?). Without an answer, do not commit. Typical agreed shape: one work branch, one commit per task by the implementer with explicit `git add` paths, separate `board: ...` commits by the orchestrator, no push, no touching the default branch. Respect the owner's global rules (for example attribution lines, "no commits without approval").

If tasks run in parallel on one branch, tell implementers to retry on `index.lock`. For heavier isolation use one git worktree per executor (`git worktree add ../<repo>-Txx -b plan/Txx`) and let the orchestrator merge; pick one model deliberately, don't mix them accidentally.

## Pitfalls seen in practice

- **Ledger and rulings in a temp/scratch folder disappear with the session.** Keep them in the repo (`journal/_ledger.md`, `rulings.md`) so a new session can resume.
- **Setting a task `in_progress` while its dependency is still `review`** is rejected by the script (and in the original run it silently put an error banner on the board). Pipeline only across independent tasks; a task that depends on one in review waits until that one is `done`.
- **Hiding script output** (`>/dev/null`, `| tail -1`) hides validation errors. Read them. Exit code 1 means the plan is inconsistent.
- **Skipping `review` is fine; skipping the reviewer is not.** The `review` status is optional bookkeeping, the review gate is the quality control.
- **Reviewer prompts without a module-specific checklist** produce generic approval. Name the ways this module can fail.
- **Letting an executor "just fix" the card or contract** breaks single-writer. It reports `BLOCKED` or lists the change in its journal; the orchestrator edits.
- **Do not weaken production code to make a stub's test pass** (e.g. swallowing `NotImplementedError`); use a fixture that stubs the stub, and write a ruling.
- Card `files:` must list everything the task changes, including tests; otherwise the overlap check cannot protect you.

## Reference files

- `scripts/board.py` - generator/validator; run `python3 board.py --help`. Copy it into the plan folder.
- `assets/card-template.md`, `assets/journal-template.md`, `assets/rulings-template.md`, `assets/ledger-template.md` - starting files.
- `references/prompts.md` - the seven prompt templates (implementer, reviewer, scoped re-review, fix round, preflight, final review, docs-sync). Read it when you are about to dispatch.
