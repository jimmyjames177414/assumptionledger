---
name: New extraction rule
about: Something an agent does that implies a belief we do not currently name
title: "rule: "
labels: ["good-first-issue", "rule"]
---

## What does the agent do?

The tool call or shell command. A real one, ideally copied from a trace.

```
tool: bash
command: ...
```

## What must it therefore be assuming?

One short declarative sentence, present tense. This is what someone reads at 2am.

## What happens when that assumption is false?

Does the action fail loudly, or does it quietly do the wrong thing to the world? That
answer picks the severity: `critical` for the second, `warn` for the first.

## Can it be checked locally?

- [ ] Yes, with one of the existing verifiers (`assumptionledger verifiers`)
- [ ] Yes, but it needs a new verifier
- [ ] No - name it and report it as `unverifiable`

A rule with no verifier is perfectly welcome. Naming an assumption you cannot check is
still better than not knowing you were making it.

## When must it NOT fire?

The negative case, which the tests will need. `git checkout -b` is not `git checkout`;
`--dry-run` is not a real run.
