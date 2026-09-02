# Security

## The thing to understand before anything else

**A ledger file can ask this tool to run a program on your machine.**

That is what a `command` verifier is. It is genuinely useful - a precondition that is
checked by running `git rev-parse` is worth more than one checked by squinting - and it is
also the obvious way to turn "I downloaded someone's assumptions file" into "I ran
someone's code".

So the rule is blunt:

> `assumptionledger` never runs a `command` verifier unless you pass `--allow-commands` on that
> invocation, and never makes a network request unless you pass `--allow-network`.

There is no trusted-file concept, no signature, no "generated locally so it is fine"
exemption, and no way for a file to opt itself in. Every ledger loaded from disk is
treated as untrusted, including one this tool wrote thirty seconds ago.

A refused verifier reports **`unverifiable`**, never `verified`. Refusing to check
something can never look like having checked it.

```
$ assumptionledger check downloaded.yaml
  ? the deployment target is staging
      unverifiable - command verifiers are disabled; re-run with --allow-commands to run them
```

## "Execution-based verification reintroduces the risk you are guarding against"

That is AgentTrust's objection to this entire category of design, in their words, and it
is a fair one. Stated plainly: `verification: {type: command}` is an arbitrary-code-execution
surface. If an LLM authored that command, it is an arbitrary-code-execution surface **driven
by model output** - which is precisely the thing an agent guardrail exists to contain. A
tool that asks a model what an agent assumed and then executes the model's answer would be
a liability dressed as a safety net.

The answer here is not to argue with it. It is to make model output structurally incapable
of reaching the execution path:

1. **The `llm` extractor emits no verifier at all.** If a model proposes a `verification`
   block, it is dropped unread rather than validated. Nothing to sanitise, so nothing to
   get wrong.
2. **A model-proposed claim never adopts a `command` verifier, even from a matching rule.**
   `promote_with_rules` will lend a promoted claim a `file_exists` or a `git_clean`, but
   never a program-executing one. The rules-authored assumption already carries that
   verifier, so refusing costs nothing.
3. **The engine refuses at check time on provenance, before the opt-in flag is consulted.**
   Only an assumption whose `origin.extractor` is `rules` may carry a program-executing
   verifier. `--allow-commands` does **not** lift this. There is no flag that does.

The property that falls out, and the one worth trusting:

> **Every command this tool will ever run is written in the rule YAML in this repository.**
> It arrived through a pull request, it is in version control, and you can read all of it
> with `assumptionledger rules`. A ledger file cannot introduce a new one, and neither can
> a model.

`--allow-commands` therefore means "run the commands *our own rule files* chose", which is
a considerably easier thing to reason about than "run whatever this file says".

Enforced in `engine.py` (`TRUSTED_COMMAND_EXTRACTORS`) and `extract/llm.py`, and tested in
`tests/test_command_security.py::TestModelAuthoredCommandsAreRefusedOutright`, which
includes the control case proving the refusal is about provenance rather than about the
spec.

**The cost, stated honestly:** you cannot hand-write a `command` verifier into a ledger and
have it run in v0.1. A human-authored ledger is not a model, and this rule does not
distinguish them - `TRUSTED_COMMAND_EXTRACTORS` is a one-entry set precisely so that
widening it is a visible, deliberate change rather than a default. Until then, a check you
want to run as a program belongs in a rule.

## What is safe by construction

Not every verifier that touches the outside world is dangerous, because most of them do
not let the *file* choose what happens:

| Verifier | Runs a program? | Gated? | Why |
|---|---|---|---|
| `command` | **yes, one the file names** | `--allow-commands` **and** `rules` provenance | The ledger picks the argv. This is the boundary. |
| `http_status` | no, but makes a request | `--allow-network` | The ledger picks the URL. Outbound requests can exfiltrate and can be used to probe your network. |
| `git_clean`, `git_branch` | yes, argv fixed by us | no | The file can choose *which directory*, never *which program*. |
| `executable` | no - `shutil.which` only | no | Looks at PATH; starts nothing. |
| `file_exists`, `file_absent`, `checksum`, `json_path` | no | no | Read-only filesystem access. |
| `env_var` | no | no | Reads the environment. Never prints the value. |

## Even with `--allow-commands`, there is no shell

Commands are split with `shlex.split` and executed with `shell=False`. There is no shell
interpreting the string, so a ledger cannot use `|`, `>`, `;`, `&&`, backticks, `$(...)`
or globbing to reach beyond the single program it named. Two tests in
`tests/test_command_security.py` assert exactly this by trying a redirect and a chained
command and confirming neither happened.

This narrows the blast radius. It does not remove it: **`--allow-commands` still means
"run the program this file names, with the arguments this file chose."** Treat an
untrusted ledger the way you would treat an untrusted shell script.

## Values from a trace are quoted before they reach a command

Rules build verifier commands from templates, and the values filling those templates come
out of an agent trace - which the agent wrote, and which may in turn contain attacker
input. Any value substituted into the `command` field of a `command` verifier is passed
through `shlex.quote` first, so a branch named `main; rm -rf /` becomes one inert argv
element rather than anything else. See `tests/test_rules.py::TestTemplating`.

## The LLM extractor cannot author a verifier

Covered above, and worth restating on its own: `assumptionledger extract --extractor llm`
asks a model what the agent was assuming, and if the model proposes a `verification` block
**it is discarded unread**.

Model-proposed claims also enter as `inferred`, a state from which the lifecycle forbids a
direct transition to `verified`. A human (`assumptionledger promote`) or a deterministic
rule has to promote them first, and promotion never lends them a command.

## What this tool does not protect you from

- **An agent that writes itself weak preconditions.** If the thing being checked also
  authors the checks, it can author easy ones. `assumptionledger diff` makes that visible in
  review; nothing here prevents it. Progent's SMT-checked monotonic confinement is the
  real answer and v0.1 does not implement it.
- **A contradicted assumption is not a proof that an action is wrong.** It means stop and
  reconsider.
- **Time of check to time of use.** A verdict describes the moment the verifier ran.
  Anything can change between that moment and the action.
- **Paths in a ledger.** A ledger can point `file_exists` or `checksum` at any path you can
  read. Nothing is written, but a crafted ledger plus a verbose report can be used to probe
  whether a path exists.

## No telemetry, no network by default

`extract --extractor rules`, `check`, `explain` and `diff` make no network requests at all
unless you pass `--allow-network`. The only component that contacts a model is
`extract --extractor llm`, which is opt-in and prints the endpoint it used.

API keys are read from the environment (`ASSUMPTIONS_API_KEY`, `OPENAI_API_KEY`) and never
from a command-line flag, so they do not land in shell history or in `ps` output. Keys are
not written to the cache, to a ledger, or to any report.

## Reporting a vulnerability

Open a [security advisory](https://github.com/jimmyjames177414/assumptionledger/security/advisories/new)
rather than a public issue. A first response should take a few days; there is no bounty
programme and no formal SLA.

Particularly interested in: any path that produces `verified` for a check that did not
actually run, and any way to get a command executed without `--allow-commands`.
