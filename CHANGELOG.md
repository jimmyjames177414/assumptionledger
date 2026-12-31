# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and this project adheres to
[Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Fixed

- `git add index.html && git commit -m time && git push` is no longer blocked for the change
  that it commits itself, and no longer said to have nothing staged. What its commit does not
  take still blocks. Only a plain chain of `&&` is read this way.
- `git push --dry-run` no longer claims that the tree must be clean, as the docs already said.
  A push that cannot be read for certain (a variable, `$( )`, `-o`) still claims it.
- `explain` writes the checked folder as `.` and your home folder as `~`, also in a claim
  that names a path from the trace. Its payload is meant for a model and carried their full
  paths.
- Two of the 33 kinds of assumption had the same words. The one for `curl` and `wget` now
  says "to a shell command".
- On Windows the folder of a file is written with forward slashes, so the same trace gives
  the same ledger there.

A ledger from before these changes still works. It keeps its old claims until you run
`extract` again: a command that commits and pushes stays blocked, and `diff` against a new
ledger shows the claims above as removed, added or changed.

## [0.1.0] - 2026-09-02

First release. The headline is **extraction**: getting an agent's implicit assumptions out
of a trace and into a form a machine can check. The enforcement half is deliberately
presented as commodity plumbing, and the README says so by name.

The console script is **`assumptionledger`**, with **`aledger`** as a short alias. It is
deliberately not `assumptions`: that name belongs to an unrelated PyPI project (v1.1.0,
2021) whose console script is also `assumptions`, so shipping under it would clobber an
existing install.

### Added

- **`assumptionledger extract`** - trace to ledger.
  - `rules`: 30 deterministic rules over tool calls and arguments, emitting 33 assumption
    kinds. No model, no network, no API key. Rules are contributable YAML data in
    `extract/rules_data/`, covering git, filesystem, shell, SQL, containers, Kubernetes,
    cloud CLIs and HTTP.
  - `llm`: opt-in, targets any OpenAI-compatible endpoint. Output always enters as
    `inferred`, and any verifier the model proposes is discarded unread.
  - `both`: runs the rules first, then lets a matching rule promote a model claim.
- **Ten verifiers** - `command`, `executable`, `file_exists`, `file_absent`, `checksum`,
  `git_clean`, `git_branch`, `http_status`, `json_path`, `env_var`.
- **`assumptionledger check`** - runs them, prints a report, exits 1 on a contradicted critical
  assumption. `--strict` also fails on a critical assumption that could not be checked.
- **`assumptionledger explain`** - the structured replan payload: what you assumed, what is
  actually true, where the belief came from, and what is still unknown.
- **`assumptionledger diff`** - what changed between two ledgers, with dropped critical
  assumptions and downgraded severities called out under `WEAKENED`.
- **`assumptionledger promote`** - a human vouching for an `inferred` claim.
- **`assumptionledger rules` / `verifiers` / `export`** - introspection and SQLite-to-JSONL export.
- **Lifecycle state machine** with `inferred`, `unverified`, `verified`, `contradicted`,
  `unverifiable`, `expired`, `superseded`, and no `inferred → verified` edge.
- **Storage** - YAML/JSON ledger files plus an optional append-only SQLite history.
- **CXS v0.1 interop** - vendored schemas and `check --cxs-out`, writing `manifest.json`
  and `outcomes.jsonl`. Scope and mapping in `docs/cxs-interop.md`.

### Security

- **Model output cannot reach the execution path.** AgentTrust's objection - that
  execution-based verification "reintroduces the very arbitrary-execution risk we are
  guarding against" - is answered structurally: the `llm` extractor emits no verifier, rule
  promotion never lends a `command` verifier, and the engine refuses a program-executing
  verifier on any assumption whose provenance is not `rules`, before `--allow-commands` is
  even consulted. Every command this tool can run is in the rule YAML in this repository.
- `command` verifiers are refused unless `--allow-commands` is passed, and `http_status` is
  refused unless `--allow-network` is passed. Every ledger loaded from disk is treated as
  untrusted; there is no trusted-file concept.
- Commands run with `shell=False`, so a ledger cannot smuggle in a pipeline, a redirect or
  a chained command.
- Values interpolated from a trace into a `command` verifier are shell-quoted.
- Environment variable *values* are never printed or stored.
- API keys are read from the environment only, never from a flag.

### Known limitations

Written out at length in the README's "Honest limitations". The two that matter most:

- The gate itself is a thin wrapper over capability that Claude Code `PreToolUse` hooks,
  Kyverno, OPA and goss already have.
- An agent that authors its own weak preconditions defeats this. Progent's SMT-checked
  monotonic confinement is the bar and 0.1 does not clear it.

[Unreleased]: https://github.com/jimmyjames177414/assumptionledger/compare/v0.1.0...HEAD
[0.1.0]: https://github.com/jimmyjames177414/assumptionledger/releases/tag/v0.1.0
