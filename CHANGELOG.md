# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and this project adheres to
[Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [0.1.0] - 2026-09-02

First release. The headline is **extraction**: getting an agent's implicit assumptions out
of a trace and into a form a machine can check. The enforcement half is deliberately
presented as commodity plumbing, and the README says so by name.

### Added

- **`assumptions extract`** - trace to ledger.
  - `rules`: 30 deterministic rules over tool calls and arguments, emitting 33 assumption
    kinds. No model, no network, no API key. Rules are contributable YAML data in
    `extract/rules_data/`, covering git, filesystem, shell, SQL, containers, Kubernetes,
    cloud CLIs and HTTP.
  - `llm`: opt-in, targets any OpenAI-compatible endpoint. Output always enters as
    `inferred`, and any verifier the model proposes is discarded unread.
  - `both`: runs the rules first, then lets a matching rule promote a model claim.
- **Ten verifiers** - `command`, `executable`, `file_exists`, `file_absent`, `checksum`,
  `git_clean`, `git_branch`, `http_status`, `json_path`, `env_var`.
- **`assumptions check`** - runs them, prints a report, exits 1 on a contradicted critical
  assumption. `--strict` also fails on a critical assumption that could not be checked.
- **`assumptions explain`** - the structured replan payload: what you assumed, what is
  actually true, where the belief came from, and what is still unknown.
- **`assumptions diff`** - what changed between two ledgers, with dropped critical
  assumptions and downgraded severities called out under `WEAKENED`.
- **`assumptions promote`** - a human vouching for an `inferred` claim.
- **`assumptions rules` / `verifiers` / `export`** - introspection and SQLite-to-JSONL export.
- **Lifecycle state machine** with `inferred`, `unverified`, `verified`, `contradicted`,
  `unverifiable`, `expired`, `superseded`, and no `inferred → verified` edge.
- **Storage** - YAML/JSON ledger files plus an optional append-only SQLite history.
- **CXS v0.1 interop** - vendored schemas and `check --cxs-out`, writing `manifest.json`
  and `outcomes.jsonl`. Scope and mapping in `docs/cxs-interop.md`.

### Security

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

[0.1.0]: https://github.com/jimmyjames177414/assumptionledger/releases/tag/v0.1.0
