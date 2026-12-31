# Writing a rule

A rule turns "the agent did X" into "then the agent is assuming Y". It is YAML, not Python,
and it lives in [`src/assumptionledger/extract/rules_data/`](../src/assumptionledger/extract/rules_data).

```bash
assumptionledger rules            # everything currently loaded
assumptionledger rules --count    # the honest headline number
assumptionledger verifiers        # what you can attach
```

## Shape

```yaml
- id: git-push-requires-clean-tree
  description: >
    A push publishes what is committed. An agent that pushes is assuming the work it means
    to publish is actually committed, and that nothing uncommitted is being left behind.
  match:
    tools: [bash, shell, sh, run_command]
    argument: [command, cmd, script]
    # A dry run sends nothing. Asked of each push by itself, so that a dry run in front of a
    # real push in the same command does not hide the real one. Only a push made of plain
    # words and options known to take no value counts: in anything else (quotes with spaces,
    # `$`, `-o`, `--no-dry-run`) the "-n" may not be an option of the push.
    pattern: '\bgit\s+push\b(?!(?=[^\n;&|#]*[ \t](?:--dry-run|-n)(?=[\s;&|]|$))(?:[ \t]+(?:(["'']?)(?!-)[\w./:@+=,~-]+\1|-[46dfnquv]+|--(?:all|atomic|branches|delete|dry-run|follow-tags|force|force-if-includes|force-with-lease|mirror|no-verify|porcelain|progress|prune|quiet|set-upstream|tags|verbose)|--[a-z-]+=[\w./:@+,-]*|\d?>>?[ \t]*(?:&\d|[\w./][\w./-]*))(?=[\s;&|]|$))*[ \t]*(?:[\n;|#]|&(?!>)|$))'
  emit:
    - claim: "the working tree is clean before pushing"
      severity: critical
      tags: [git]
      verification:
        type: git_clean
        repo: "."
```

### `match`

| Key | Required | Meaning |
|---|---|---|
| `pattern` | yes | Python regex, searched with `finditer`. Named groups become template values. |
| `tools` | no | Tool names, lowercased. Omit to match any tool. A namespaced name (`mcp.fs.edit_file`) matches the bare name. |
| `argument` | no | Which argument(s) to search, in preference order. Omit to search every string argument. |
| `not_pattern` | no | If this matches anywhere in the same text, the rule stays quiet, for every command in it. That is why the push rule above has its exception inside `pattern`. |

### `emit`

A rule can emit several assumptions from one match - `git push origin main` implies both
that the branch exists and that the remote is configured.

| Key | Required | Meaning |
|---|---|---|
| `claim` | yes | Present tense, lowercase, declarative. This is what a human reads at 2am. |
| `severity` | no | `critical` blocks on contradiction. Default `warn`. |
| `tags` | no | Free-form. `unverifiable-by-design` is required when there is no verifier. |
| `verification` | no | A verifier spec. Omit when the claim genuinely cannot be checked. |

## Templating

`{name}` is filled from the regex's named groups, then from the step's arguments, plus
`{tool}` and `{step}`. Filters: `{path|parent}`, `{path|name}`, `{path|stem}`.

If a template references something the match did not produce, the emission is skipped and
a warning is recorded (visible with `extract --verbose`). It is never rendered as a literal
`{name}`.

**Values interpolated into the `command` field of a `command` verifier are shell-quoted
automatically.** They come from a trace an agent wrote, and that trace may contain
attacker-influenced text. You do not need to quote them yourself, and you should not try.

A rule is also the *only* place a `command` verifier can come from. A ledger that was not
produced by the rules extractor cannot run one at all, no matter what flags are passed
(see [SECURITY.md](../SECURITY.md)). So a `command:` you write here becomes part of the
set of programs this tool is ever willing to run - keep it read-only, keep it short, and
expect a reviewer to read it as carefully as they would a shell script.

## Choosing a severity

- `critical` - a wrong belief here changes what the action does to the world. Wrong cluster,
  wrong account, destroying something, publishing something. These block.
- `warn` - the action fails loudly instead of doing the wrong thing quietly. A missing
  binary, a branch that is not there.
- `info` - worth writing down, not worth interrupting anyone for.

Be sparing with `critical`. It is the only severity that stops a pipeline, and a report full
of critical noise gets ignored, which is worse than no report.

## Rules with no verifier are welcome

Roughly half the shipped rules attach no verifier at all: that a force push was agreed, that
`rm -rf` was meant, that the ambient kubectl context is the right cluster. Nothing on the
machine can settle those, so they are named and reported as `unverifiable`.

That is a feature. **Naming an assumption you cannot check is more useful than not knowing
you were making it.** Tag those emissions `unverifiable-by-design`; a test enforces it.

## Testing

Two tests minimum, in `tests/test_rules.py`:

```python
def test_push_claims_a_clean_tree(self) -> None:
    assert "the working tree is clean before pushing" in fire(
        "bash", command="git push origin main"
    )


def test_a_dry_run_does_not_fire(self) -> None:
    assert fire_rule("git-push-requires-clean-tree", "bash", command="git push --dry-run") == []


def test_a_dry_run_does_not_hide_a_real_push(self) -> None:
    command = "git push --dry-run && git push"
    assert fire_rule("git-push-requires-clean-tree", "bash", command=command)
```

`fire()` runs every rule; `fire_rule()` runs only yours, so an unrelated rule cannot make
your test pass or fail by accident. **The negative case is not optional.** A rule that fires
when it should not teaches people to skim the report, which costs more than the rule was
ever worth.

Rule files are validated at load time: an unknown verifier type, a broken regex, a duplicate
id or an emission with no claim is a hard error, not a warning.
