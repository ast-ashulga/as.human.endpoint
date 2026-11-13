# Ledger

Orchestrator's running log. Lives in the repo (journal/_ledger.md), not in a scratchpad, so a new session can resume from it.
One line per event, newest last. The board shows *state*; the ledger records *why* and *what happened*.

## Run setup
- Branch: <name> (off <base-sha>). Commit policy: <what the owner approved, e.g. "commits on this branch only, no push">.
- Model overrides from the owner: <e.g. sonnet instead of opus for T06>.
- Order of work: T01, T02, ...
- Rulings: rulings.md. Preflight report: journal/_preflight.md.

## Events
- YYYY-MM-DD HH:MM  T01 dispatched to sonnet-impl (base <sha>)
- YYYY-MM-DD HH:MM  T01 impl done <sha>; review round 0: Needs fixes (2 Important: ...)
- YYYY-MM-DD HH:MM  T01 fix round 1/5 done <sha>; scoped re-review: all addressed
- YYYY-MM-DD HH:MM  T01 done (board commit <sha>)
- Deferred minors: <list, with the task they should be folded into>
