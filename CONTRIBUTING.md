# Contributing

The most valuable contribution to this project is **a rule**. Rules are YAML data, not
Python, and every one of them makes the extractor find something it could not find before.
That is the part of the tool that is actually load-bearing.

## Setup

```bash
git clone https://github.com/jimmyjames177414/assumptionledger
cd assumptionledger
uv venv && uv pip install -e ".[dev]"
```

Then, before you open anything:

```bash
uv run pytest -m "not live"
uv run ruff check . && uv run ruff format --check .
uv run mypy --strict src/
```

**The suite runs with no API key and no network access.** If a test you add needs either,
mark it `@pytest.mark.live` so it is deselected by default. A contributor with Ollama and
no credit card must be able to run everything.

## Adding a rule (`good-first-issue`)

Rules live in [`src/assumptionledger/extract/rules_data/*.yaml`](src/assumptionledger/extract/rules_data).
Full reference: [docs/writing-a-rule.md](docs/writing-a-rule.md). The short version:

```yaml
- id: kebab-case-id
  description: >
    Why an agent doing this must be assuming that. Two sentences minimum - the description
    is what a reviewer reads when the rule fires on their pipeline.
  match:
    tools: [bash, shell]          # optional; omit to match any tool
    argument: [command, cmd]      # optional; omit to search every string argument
    pattern: '\bsome\s+command\b'
    not_pattern: '--dry-run'      # optional guard
  emit:
    - claim: "the thing being assumed, present tense, lowercase"
      severity: critical          # critical | warn | info
      tags: [git]
      verification:               # optional - omit if it cannot be checked
        type: git_clean
        repo: "."
```

Two things a reviewer will check every time:

1. **A negative test.** A rule that fires when it should not is worse than a missing rule,
   because it trains people to skim the report. Add a case proving it stays quiet -
   `git checkout -b` is not `git checkout`, `--dry-run` is not a real run.
2. **`unverifiable-by-design` tag if there is no verifier.** A rule with no `verification`
   block must carry that tag; a test enforces it. It is how the ledger stays honest about
   claims it names but cannot settle.

Placeholders in `claim` and in the verifier config are filled from the pattern's named
groups and the step's arguments. `{path|parent}` applies a filter. Values substituted into
a `command` verifier are shell-quoted for you, because they come out of a trace an agent
wrote - see SECURITY.md.

## Adding a verifier (`good-first-issue`)

One function in `src/assumptionledger/verifiers/`, decorated with `@register`, imported in
that package's `__init__.py`.

**The rule you must not break:** if the verifier cannot determine an answer, raise
`VerifierUnavailable`. Do not return `verified` and do not return `contradicted`. Missing
binary, unreadable path, timeout, network down, malformed config - all of them are "we do
not know". Add a test that drives the real failure, not a mocked one.

If your verifier runs a program the *ledger file* names, pass `executes_arbitrary=True`. If
it makes an outbound request, pass `performs_network=True`. Both put it behind an opt-in
flag, and `executes_arbitrary=True` additionally restricts it to `rules`-authored
assumptions, with no flag that overrides that. Getting this wrong is the one mistake that
turns this tool into a liability - read the arbitrary-execution section of SECURITY.md
before you set either.

## Adding a trace loader (`good-first-issue`)

`src/assumptionledger/extract/traces.py`. Produce `Step` objects with a tool name and an
argument mapping; the rules do the rest. LangGraph, CrewAI and Claude Code transcripts are
all open.

## Style

- Ruff for both linting and formatting, line length 100. No black, no isort.
- `mypy --strict` on `src/`. Full annotations.
- Tests read as sentences: `test_a_missing_binary_is_unverifiable_not_verified`.
- Comments explain *why*, not *what*. If a comment restates the line below it, delete it.
- No em dashes.

## Evidence

Claims in a README or a docstring need a command behind them. No invented benchmark
numbers, ever - if a number is illustrative, label it. If you add something you cannot
finish to "tested and honest" quality, put it in the README's "Not built yet" list and open
an issue rather than merging a stub. A stub that looks implemented is worse than an
admitted gap.

## Pull requests

Small, one idea each, with the tests in the same commit as the change. Say what you ran.
If something is unfinished, say that too - it is a much better look than a surprise.
