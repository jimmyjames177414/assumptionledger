# Security

## The thing to understand before anything else

**A ledger file can ask this tool to run a program on your machine.**

That is what a `command` verifier is. It is genuinely useful - a precondition that is
checked by running `git rev-parse` is worth more than one checked by squinting - and it is
also the obvious way to turn "I downloaded someone's assumptions file" into "I ran
someone's code".

So the rule is blunt:

> `assumptions` never runs a `command` verifier unless you pass `--allow-commands` on that
> invocation, and never makes a network request unless you pass `--allow-network`.

There is no trusted-file concept, no signature, no "generated locally so it is fine"
exemption, and no way for a file to opt itself in. Every ledger loaded from disk is
treated as untrusted, including one this tool wrote thirty seconds ago.

A refused verifier reports **`unverifiable`**, never `verified`. Refusing to check
something can never look like having checked it.

```
$ assumptions check downloaded.yaml
  ? the deployment target is staging
      unverifiable - command verifiers are disabled; re-run with --allow-commands to run them
```

## What is safe by construction

Not every verifier that touches the outside world is dangerous, because most of them do
not let the *file* choose what happens:

| Verifier | Runs a program? | Gated? | Why |
|---|---|---|---|
| `command` | **yes, one the file names** | `--allow-commands` | The ledger picks the argv. This is the boundary. |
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

`assumptions extract --extractor llm` asks a model what the agent was assuming. If the
model proposes a `verification` block, **it is discarded unread.** A model that could
author a verifier could author a command, and the opt-in flag would then be protecting you
from a file rather than from the model that wrote it.

Model-proposed claims also enter as `inferred`, a state from which the lifecycle forbids a
direct transition to `verified`. A human (`assumptions promote`) or a deterministic rule
has to promote them first.

## What this tool does not protect you from

- **An agent that writes itself weak preconditions.** If the thing being checked also
  authors the checks, it can author easy ones. `assumptions diff` makes that visible in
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
