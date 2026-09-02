<div align="center">

<img src="https://raw.githubusercontent.com/jimmyjames177414/assumptionledger/main/docs/banner.jpg" alt="jimmyjames177414" width="100%">

# assumptionledger

**Make an agent say what it is assuming - in a form a machine can check - and check it before it acts.**

</div>

---

## WHAT IS THIS?

A command-line tool that reads an agent's trace, writes down the beliefs the agent must be
holding for those steps to make sense, and then goes and finds out whether any of them are
false.

## WHY DOES IT EXIST?

Agents act on invisible assumptions. The default branch is `main`. The working tree is
clean. The target is staging. This file still says what it said when I read it. The remote
is called `origin`. None of that is written down anywhere, so nothing checks it, and it
surfaces as a failure rather than as a question.

You can already *enforce* preconditions - there is a long list of tools for that, and this
README names them below. What nobody seems to do is get the beliefs out of the agent in the
first place. That is the part this tool is for.

## SHOW ME IT WORKING

No API key. No network. No model. The rules extractor and every verifier here are
deterministic, and the demo builds a real git repository in a temp directory to run against:

```bash
git clone https://github.com/jimmyjames177414/assumptionledger
cd assumptionledger
uv venv && uv pip install -e ".[dev]"
uv run python examples/wrong_branch/demo.py
```

<img src="https://raw.githubusercontent.com/jimmyjames177414/assumptionledger/main/docs/demo.png" alt="assumptionledger check blocking on a contradicted assumption" width="100%">

<details open>
<summary>The same output as text</summary>

```
$ assumptionledger extract run.json --extractor rules -o assumptions.yaml
7 assumption(s) (4 critical) -> assumptions.yaml

$ assumptionledger check assumptions.yaml
ASSUMPTIONS  (run.json)

  ✗ the working tree is clean before pushing
      contradicted - 2 uncommitted change(s): README.md, scratch.txt
  ? the git remote origin is configured
      unverifiable - command verifiers are disabled; re-run with --allow-commands to run them
  ? the local branch main exists
      unverifiable - command verifiers are disabled; re-run with --allow-commands to run them
  ✓ the parent directory of src/app.py exists         verified via file_exists
  ? the branch main already exists locally
      unverifiable - command verifiers are disabled; re-run with --allow-commands to run them
  ? the contents of deploy/notes.md have not changed since they were read
      unverifiable - no verifier attached; the claim was named but cannot be checked
  ✓ git is installed and on PATH                      verified via executable

7 assumptions - 1 critical assumption contradicted; 2 verified, 1 contradicted, 4 unverifiable

BLOCKED - 1 critical assumption contradicted
  ✗ the working tree is clean before pushing
      actually: 2 uncommitted change(s): README.md, scratch.txt

Run `assumptionledger explain <ledger>` for the structured replan payload.
$ echo $?
1
```

</details>

The agent's trace was four ordinary steps ending in `git push origin main`. Nobody wrote
any of those seven claims by hand. Four of them could not be settled and say so, which is
the point: `?` is not `✓`.

Opt in to the command verifiers and the same ledger finds a second problem:

```
$ assumptionledger check assumptions.yaml --allow-commands

  ✗ the git remote origin is configured
      contradicted - exit code 2, stderr "error: No such remote 'origin'"
  ✗ the working tree is clean before pushing
      contradicted - 2 uncommitted change(s): README.md, scratch.txt
  ✓ the local branch main exists                      verified via command
  ...
BLOCKED - 2 critical assumptions contradicted
```

## Install

```bash
uvx assumptionledger --help          # zero install
pipx run assumptionledger --help
pip install assumptionledger
```

Python 3.10+. One runtime dependency (`PyYAML`). The command is `assumptionledger`, with
`aledger` as a shorter alias - not `assumptions`, which belongs to an unrelated project on
PyPI whose console script has the same name.

## The part that is actually new, and the part that is not

**Not new: the gate.** Declaring a condition, evaluating it against live state and blocking
an action is a solved, shipped, commoditised problem. Saying otherwise would be disproved
by anyone who has read a docs page:

- **[Claude Code `PreToolUse` hooks](https://code.claude.com/docs/en/hooks)** run an
  arbitrary command before a tool call, inspect live state and return
  `permissionDecision: "deny"`; exit code 2 blocks unconditionally. `git status --porcelain`
  → non-empty → deny is **four lines of bash**, today, with no library at all.
- **[Kyverno](https://github.com/kyverno/kyverno)** (8,098★) has done live-state admission
  control in production since 2019 - policies call `resource.Get()` at admission time and
  reject.
- **goss** (5,959★, pushed 2026-09-02). Its `command` resource has `exec`, `exit-status`,
  `stdout`, `stderr`, `timeout`, `skip` and retry, and it is one of 17 resource types.
  **That is strictly more complete than our verification spec**, and it has been shipping
  for years. If executable state predicates in YAML are what you want, goss is the mature
  answer and this is not it.
- **[UCIRS](https://www.npmjs.com/package/ucirs)** staked this exact ground first:
  `.ucirs/assumptions.yaml`, states `active | aged | expired | unknown`, `expiresAt`,
  `reviewAfter`, and it blocks commits on irreversible changes that lack an assumption. Its
  own README says:
  > *"UCIRS cannot determine if an assumption is correct, only that one exists."*

  That sentence is the best third-party statement of why executable verification is worth
  building - and it is also proof that someone got to the assumption-ledger idea before us.
- **Open Policy Agent / Rego** and **Cedar** are mature declarative action gating.
- **Microsoft's agent-governance-toolkit** (6,180★) governs agent behaviour at
  organisation scale.
- **AgentSpec** ([arXiv:2503.18666](https://arxiv.org/abs/2503.18666)) and **Progent** are
  peer-reviewed agent action gating; Progent uses SMT-checked monotonic confinement, which
  is a considerably higher bar than anything here.
- **Design by contract** - Eiffel, `icontract`, `deal`, Dafny, SPARK - has had
  preconditions since the 1980s.
- **`verified` / `contradicted` / `unverifiable`** is LTL3's `true` / `false` /
  `inconclusive` renamed (Bauer, Leucker and Schallhart). We are not claiming a three-valued
  verdict as an invention.
- **Verdict freshness** with a principled volatility-derived horizon was published as
  *Approved Too Late* / Freshness-Bounded Shield
  ([arXiv:2608.26306](https://arxiv.org/abs/2608.26306), 2026-08-26) one week before this
  project started, and does it better than the flat `expires_at` here.

If you want a gate, you may already have one. Use it.

**New, as far as a search could find: the agent's own assumptions, made explicit and
executable.** Every ledger in the list above is *human*-authored - a developer writes the
YAML, an operator writes the goss file, a vendor writes the preflight spec, and UCIRS says
outright that it only checks an assumption *exists*.

The one system that does extract an LLM's implicit assumptions is **AssumptionMiner**
([arXiv:2607.22898](https://arxiv.org/abs/2607.22898)) - and it never verifies them and
never blocks on them. It is the closest prior work to this project and the clearest
statement of the gap: somebody has done the extraction, somebody has done the enforcement,
nobody we could find had joined the two.

The specific move here is: **the agent states what it is currently assuming, in
machine-checkable form, and that statement is executed against reality before it acts.**
`assumptionledger extract` is the product. The verification layer is commodity plumbing that
happens to ship in the same binary, and that is exactly how you should value it.

**The second contribution, smaller and real:** `contradicted` → *replan*, not `contradicted`
→ *deny*. Every gate above terminates in allow / deny / ask, which is fine for a human and
close to useless for a planner. `assumptionledger explain` emits *what you assumed, what is
actually true, and where the belief came from* as structured JSON:

```json
{
  "next_action": "replan",
  "contradicted": [
    {
      "you_assumed": "the working tree is clean before pushing",
      "actually": "2 uncommitted change(s): README.md, scratch.txt",
      "evidence": {
        "verifier": "git_clean",
        "detail": { "changed_paths": ["README.md", "scratch.txt"], "changed_count": 2 }
      },
      "origin": { "extractor": "rules", "rule": "git-push-requires-clean-tree", "trace_step": 3 },
      "replan_hint": "Do not treat \"the working tree is clean before pushing\" as true. What is actually the case: 2 uncommitted change(s): README.md, scratch.txt. Revise the step this came from before retrying."
    }
  ]
}
```

Feed that back to whatever produced the trace. `next_action` is the commodity part; the
body is the point.

The full novelty assessment, with sources and the claims we are forbidden from making, is
in **[NOVELTY.md](NOVELTY.md)**.

## The hard problem this does not solve

**If an agent authors its own preconditions, nothing stops it authoring weak ones.**

This is not a footnote. It is the central objection to the entire idea, and v0.1 does not
answer it. Progent's answer is SMT-checked monotonic confinement - a formal guarantee that a
policy can only ever get stricter. There is nothing like that here.

What is here instead, and it is weaker:

1. **The `rules` extractor is not model-authored.** It is regular expressions over tool
   calls, in version-controlled YAML. An agent cannot talk it into being more permissive; it
   would have to edit the repository, which shows up in a diff.
2. **LLM-proposed assumptions enter as `inferred` and cannot be verified.** The lifecycle
   forbids `inferred → verified` outright, so a critical gate cannot be satisfied by
   something a model asserted. A human (`assumptionledger promote`) or a matching deterministic
   rule has to promote it first. Tested in `tests/test_llm_extractor.py`.
3. **`assumptionledger diff` names weakening explicitly** - a dropped critical assumption or a
   severity downgraded from `critical` to `info` is printed under a `WEAKENED` heading.

That is defence in depth against a careless agent. It is not a defence against a
deliberately deceptive one.

## How it works

```
trace (JSON/YAML)                 ledger (YAML/JSON)              verdicts
  ┌──────────────┐   extract   ┌────────────────────┐  check   ┌──────────────┐
  │ tool calls + │ ──────────▶ │ claim + severity + │ ───────▶ │ ✓ verified   │
  │ arguments    │  30 rules   │ verifier + origin  │ 10 kinds │ ✗ contradicted│
  └──────────────┘  (no model) └────────────────────┘          │ ? unverifiable│
                                                               └───────┬──────┘
                                                       explain         │
                                                   ┌───────────────────▼───┐
                                                   │ replan payload (JSON) │
                                                   └───────────────────────┘
```

### Extraction

```bash
assumptionledger extract run.json --extractor rules -o assumptions.yaml   # default: offline
assumptionledger rules                                                    # what it looks for
```

30 rules covering git, the filesystem, shell steps, SQL, containers, Kubernetes, cloud CLIs
and HTTP, emitting 33 kinds of assumption. 18 come with a verifier; **15 deliberately do
not** - `rm -rf` being intended, a force push being agreed, the active kubectl context being
the right cluster. Those are real assumptions that no local check can settle, so they are
named and reported as `unverifiable`, never as fine. Regenerate those counts yourself:

```bash
assumptionledger rules --count
```

Rules are data, in [`src/assumptionledger/extract/rules_data/*.yaml`](src/assumptionledger/extract/rules_data).
Adding one is a YAML block and a test - see [docs/writing-a-rule.md](docs/writing-a-rule.md).

The optional `--extractor llm` asks an OpenAI-compatible endpoint what the agent was
assuming. It is off by default, works against Ollama or anything else that speaks
`/v1/chat/completions`, and everything it produces is quarantined as `inferred`.

### Verification

Ten verifier types: `command`, `executable`, `file_exists`, `file_absent`, `checksum`,
`git_clean`, `git_branch`, `http_status`, `json_path`, `env_var`. `assumptionledger verifiers`
lists them with their config keys.

**The one rule that matters:** a verifier that *cannot run* returns `unverifiable` - never
`verified`, never `contradicted`. Missing binary, unreadable path, network down, timeout,
crashed plugin, disabled by policy: all of them mean "we do not know", and none of them
means "fine". `tests/test_unverifiable.py` drives each of those failures for real.

By default `check` **runs no commands and makes no network requests.** `command` verifiers
need `--allow-commands` and `http_status` needs `--allow-network`, because a ledger file is
something you might have downloaded. See [SECURITY.md](SECURITY.md).

### Lifecycle

```
inferred ──promote──▶ unverified ──▶ verified ⇄ contradicted
   │                       │             │            │
   │                       └─────────────┴────────────┴──▶ unverifiable
   │                                     │
   └──────────────▶ superseded ◀─────────┴──▶ expired
```

`inferred → verified` does not exist. That single missing edge is what keeps a model from
satisfying a critical gate.

### CLI

| Command | What it does |
|---|---|
| `assumptionledger extract TRACE` | trace → ledger (`--extractor rules\|llm\|both`) |
| `assumptionledger check LEDGER` | run the verifiers; **exit 1** on a critical contradiction |
| `assumptionledger explain LEDGER` | the structured replan payload |
| `assumptionledger diff OLD NEW` | what changed, and what got weaker |
| `assumptionledger promote LEDGER --id ID` | a human vouching for an inferred claim |
| `assumptionledger rules` / `verifiers` | what is available |
| `assumptionledger export --store DB --out F` | SQLite history → JSONL |

Exit codes: `0` clear, `1` a critical assumption is contradicted (or, with `--strict`, could
not be checked), `2` the command could not run. That is the CI contract.

### Input formats

The native trace format and OpenAI-style `messages` with `tool_calls`, documented in
[docs/trace-format.md](docs/trace-format.md). Adding another framework's shape is a
`good-first-issue`.

## Honest limitations

- **The gate is a thin wrapper over capability that already exists.** `PreToolUse` hooks,
  Kyverno, OPA and goss all do it, several of them better - goss's `command` resource alone
  is more complete than our entire verification spec. If enforcement is all you want, you do
  not need this.
- **An agent that authors weak preconditions defeats this.** See above. Not solved.
- **Execution-based verification is a real objection, not a solved one.** AgentTrust rejects
  this whole approach because it "reintroduces the very arbitrary-execution risk we are
  guarding against", and they are right that a `command` verifier is an ACE surface. Our
  answer is structural rather than clever: model output can never reach a command, and only
  `rules`-authored assumptions may carry one, with no flag to override it
  ([SECURITY.md](SECURITY.md)). That narrows the surface to the rule YAML in this repository.
  It does not make it zero, and the cost is that you cannot hand-write a `command` verifier
  in v0.1.
- **30 rules is a floor, not a ceiling.** They are regular expressions. They will miss
  assumptions, and they will occasionally fire on something that only looks like a `git
  push`. Each rule has negative tests, which limits the damage without eliminating it.
- **15 of 33 assumption kinds ship with no verifier at all.** That is deliberate - naming an
  unverifiable belief is worth something - but it does mean a typical report has a lot of
  `?` in it. `--strict` turns critical unknowns into a block if you would rather fail closed.
- **The `llm` extractor is unreliable.** It is off by default, its output can never satisfy
  a critical gate, and it is the least tested surface here.
- **"Contradicted" means stop and reconsider, not "the action is wrong."** Plenty of
  intentional pushes happen from a dirty tree.
- **Freshness is a flat `expires_at`.** Freshness-Bounded Shield
  ([arXiv:2608.26306](https://arxiv.org/abs/2608.26306), one week older than this project)
  derives horizons from measured volatility. We do not.
- **Time of check to time of use is unsolved here** and is a
  [named, measured problem](https://arxiv.org/abs/2508.17155). A verdict describes the
  moment the verifier ran.
- **No runtime interception.** You invoke it; it does not invoke itself. There is no proxy
  and no hook installer.
- **No benchmark.** There is no measurement in this README of how many real failures the 30
  rules would have caught, because that experiment has not been run. Every number above is
  reproducible with a command; none of them is a claim about effectiveness.

## Not built yet

Filed as issues, not stubbed in code - a stub that looks implemented is worse than an
admitted gap.

- A runtime interceptor / proxy, and a `PreToolUse` hook adapter
- Trace loaders for LangGraph, CrewAI, and agent-framework transcripts
- Confinement checking, so an agent cannot weaken its own preconditions
- Volatility-derived verdict TTL
- A native Anthropic adapter for the `llm` extractor (today it targets OpenAI-compatible
  endpoints only)
- Any web UI

## Interop

Ships CXS v0.1 schemas in [`schemas/`](schemas), vendored rather than imported - no sibling
package is a dependency. `assumptionledger check --cxs-out DIR` writes a conformant
`manifest.json` and `outcomes.jsonl`. The mapping is narrow and stated in
[docs/cxs-interop.md](docs/cxs-interop.md); notably an unverifiable assumption scores
`null`, not `0.0`, because a check that could not run is not a check that failed.

## Contributing

The best first contribution is **a rule**: a YAML block plus a test, no Python.
[CONTRIBUTING.md](CONTRIBUTING.md) has the details, and every issue labelled
`good-first-issue` is either a rule, a verifier or a trace loader.

```bash
uv venv && uv pip install -e ".[dev]"
uv run pytest -m "not live"     # 301 tests, no network, no keys
uv run ruff check . && uv run ruff format --check .
uv run mypy --strict src/
```

The whole suite runs with no API key and no network access. If it does not, that is a bug.

## Licence

[Apache-2.0](LICENSE).

---

<div align="center">
<img src="https://raw.githubusercontent.com/jimmyjames177414/assumptionledger/main/docs/avatar.png" width="80" alt="jimmyjames177414">

**[@jimmyjames177414](https://github.com/jimmyjames177414)** · Apache-2.0

<sub>One of nine open-source tools for measuring what context and tools
actually do to AI systems:<br>
<a href="https://github.com/jimmyjames177414/stopless">stopless</a> · <a href="https://github.com/jimmyjames177414/stopbench">stopbench</a> · <a href="https://github.com/jimmyjames177414/mincontext">mincontext</a> · <a href="https://github.com/jimmyjames177414/validwhile">validwhile</a> · <a href="https://github.com/jimmyjames177414/errorbars">errorbars</a><br>
<a href="https://github.com/jimmyjames177414/assumptionledger"><b>assumptionledger</b></a> · <a href="https://github.com/jimmyjames177414/toolsweep">toolsweep</a> · <a href="https://github.com/jimmyjames177414/knowwhen">knowwhen</a> · <a href="https://github.com/jimmyjames177414/inconclusive">inconclusive</a></sub>
</div>
