# Working on csfw

Rules that can be checked are checked; this file holds only the judgment calls.
Hooks in `.claude/settings.json` run ruff, pyright and `csfw check` after every edit,
and the full gate (tests, rule coverage, `csfw explore`, `csfw mutate`) before you may
stop. CI runs the same gate. Read their output; do not work around it.

## Judgment calls

1. **Prefer impossible over checked over written.** If a mistake can be made
   unconstructible by the API (the `@action` signature rules, `Reaction` only
   accepting members), do that. Otherwise add a diagnostic. Prose is the last resort.
2. **A new rule is three things:** an entry in `diagnostics.RULES` with `why` and
   `fix` (that text is what the agent sees when it breaks the rule), code that emits
   it, and a test that triggers it. The suite fails if any rule is never triggered.
3. **Determinism is part of the contract.** The engine and `explore` must give the
   same result for the same input: no clocks, no unseeded randomness, no iteration
   over unordered collections where order is observable.
4. **The runtime has no dependencies.** Dev tools are fine in the `dev` group.
5. **Suppressions need a reason a reviewer would accept.** An `[tool.csfw.allow]`
   entry that only makes a gate pass is a bug, and stale entries fail the gate.
6. **Requirements are the user's.** In a csfw project the requirements module and
   other protected paths are never changed by the implementing agent, and a guard
   that the agent itself could switch off is not a guard. New protection belongs in
   the strongest layer available: CI over permission rules over hooks.
7. **Keep the example honest.** `examples/todo` is the dogfood: every gate runs
   on it. Equivalent mutants mean a redundant pattern; remove the redundancy rather
   than suppressing the mutant.

## Vocabulary

concept, action, query, invariant, reaction (when / where / then), entry, flow,
record, settled, reject. See `docs/design.md` for the semantics.
