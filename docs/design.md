# Design

csfw implements concept design (concepts + synchronizations) so that an AI agent can
build software without a human reviewing the code. It follows one principle, the
**inverted trust pyramid**: the more a property matters, the further it must sit from
prose instructions and the closer to code that enforces it.

| Layer (strongest first) | What csfw provides |
|---|---|
| Codebase design | Concepts are independent state machines; reactions are the only coupling. `@action` / `@query` make malformed members unusable. Only entry actions can be invoked from outside. |
| Static analysis | `csfw check`: reaction references, variable binding, type flow through reactions, unhandled outcomes, unreachable actions (CS1xx, CS2xx); concept independence from source (CS3xx). Runs when an `App` is built and after every agent edit. |
| Verification | Runtime contracts on every call; concept invariants after every action; application invariants when a flow settles; transactional flows. `csfw explore` model-checks the real implementation within a bound (CS4xx). `csfw mutate` proves the tests pin down every reaction (CS501). |
| Prose | One short `AGENTS.md` per project for decisions no check can make, plus each rule's `why`/`fix`, delivered by the check itself (`csfw explain`). |
| Human review | Not of code. The user owns the requirements (invariants and scenarios); the implementing agent cannot change them (permission rules, hooks, shell guard, and `csfw guard` in CI). `csfw spec` renders the design for anyone who needs to read it. |

## Model

* **Concept**: a class whose state is its instance attributes and whose only surface is
  `@action` (state change) and `@query` (read-only, returns rows). Inputs are keyword-only
  and annotated; outputs are TypedDicts. An action with several outcomes (success,
  error) returns a union of TypedDicts with distinct fields. Expected failures are
  outcomes, never exceptions. A concept never refers to another concept.
* **Reaction**: `when` clauses match completed actions in the current flow (inputs and
  outcome fields, with variables that unify), `where` clauses run queries whose rows
  extend the bindings (each row fans out), `then` invokes actions or `Reject`s.
* **Entry**: the actions the outside world may invoke. Everything else happens because
  a reaction fired, and the action log records which one (provenance).

## Execution semantics

1. `App.invoke(entry, **inputs)` starts a flow. Actions run one at a time, FIFO.
2. After each action, reactions are evaluated in declaration order against the new
   record and earlier records of the same flow. A reaction fires at most once per
   combination of matched records. `where` queries see the state at that moment.
3. Records store inputs with defaults applied, so patterns match what the action
   actually received.
4. A flow is a transaction: on `Reject` it is rolled back and returned as rejected; on
   a bug (crash, contract or invariant violation, runaway) it is rolled back and raised
   with the causal trace (`Flow.explain()`).
5. Application invariants are checked when the flow settles (the queue is empty),
   following Cunha's settled-state semantics: they may be broken mid-flow.

## Why exploration instead of a separate model

Model checkers such as Alloy check a model of the system; keeping that model in sync
with code is exactly the kind of gap an agent fills with confident mistakes. Because
the engine is deterministic and concept state is snapshot-able, csfw explores the real
implementation: breadth-first over entry invocations, deduplicating states, so the
first counterexample is a shortest one. Inputs are guided by the reactions themselves
(literals in `when` patterns are tried, variable-bound inputs are varied) and ids
returned by earlier actions are fed into same-named inputs. The bound is explicit and
reported; a clean result means "no counterexample within depth N", not a proof.

## Who can change what

The implementing agent works as a separate GitHub identity (a bot) with write access,
no admin rights and no `workflow` scope, and the owner's own credentials are not on
the machine the agent runs on. So:

* The agent can push branches and open pull requests; CI must pass to merge.
* It cannot change CI workflows (GitHub rejects the push without `workflow` scope),
  branch rules (admin only), or protected paths (CODEOWNERS, which GitHub reads from
  the base branch, requires the owner's review; `requirements-guard`, run with the
  base branch's own csfw, requires the owner's approval of the exact head commit).
* The owner changes requirements and gates through their own pull requests.

## Lineage

* Meng & Jackson, *What You See Is What It Does* (Onward! 2025, arXiv:2508.14511):
  concepts, synchronizations, flows, the action log.
* Meng, Namazov, Schare, Cunha & Jackson, *Making Software Meaningful* (arXiv:2606.11051):
  "reactions", the log as source of truth with provenance, agents breaking engine code
  as the main failure mode, behavior as a code of conduct for agents.
* Cunha, *Verified LLM-Driven Synthesis for Concept Design* (arXiv:2607.15718): formal
  semantics of reactions, settled-state invariants, `error` as rejection, scenario and
  counterexample-guided loops.
* Lauren Tan, the inverted trust pyramid (AI Engineer Code Summit 2026): turn repeated
  corrections into deterministic checks; prose rules and human review are the weakest
  layers.
