# Example: the push that should not have happened

```bash
uv run python examples/wrong_branch/demo.py
```

Offline. No API key, no network, no model. Exits **1**, which is the point.

## What it does

1. Builds a **real** git repository in a temporary directory: one commit on `main`, a
   modified `README.md`, an untracked `scratch.txt`, and no remote called `origin`.
2. Writes a synthetic four-step agent trace - read a file, check out `main`, write
   `src/app.py`, `git push origin main`. Completely ordinary.
3. Runs `assumptionledger extract --extractor rules`, which produces seven assumptions from
   those four steps without anyone writing one by hand.
4. Runs `assumptionledger check` twice: once with the defaults, once with `--allow-commands`.
5. Prints the `assumptionledger explain` payload for the contradiction.

Everything it asserts about the repository is checked against the repository that actually
exists on disk. Nothing here is a fixture pretending to be a measurement.

## What to look at in the output

- **The critical contradiction.** `the working tree is clean before pushing` is false, so
  the check exits 1. Nobody declared that precondition; it came from the fact that the
  agent typed `git push`.
- **The four `?` lines.** Three are `command` verifiers, refused because
  `--allow-commands` was not passed - a ledger file gets to name a program to run, so it
  does not run by default. The fourth has no verifier at all: nothing on this machine can
  tell you whether a file's contents changed since the agent read them. All four report
  `unverifiable`. None of them reports `verified`.
- **The second run.** With `--allow-commands`, one of those `?` resolves into a second
  critical contradiction: the agent assumed a remote called `origin`, and there isn't one.
- **The explain payload.** `you_assumed` / `actually` / `origin` / `replan_hint`, as JSON,
  for handing back to whatever produced the trace.

## Adapting it

Point `assumptionledger extract` at your own trace - see
[docs/trace-format.md](../../docs/trace-format.md). The rules do not care where the trace
came from.
