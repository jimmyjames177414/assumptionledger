---
name: Bug
about: Something behaved differently from how it is documented
title: ""
labels: ["bug"]
---

## What happened

## What you expected

## Reproduce

```bash
assumptionledger ...
```

Please include the trace or ledger if you can share it, with anything sensitive removed.

## Environment

- `assumptionledger --version`:
- Python:
- OS:

---

**If a verifier reported `verified` for a check that did not actually run, do not open this
as a bug.** That is a security issue: please use a
[security advisory](https://github.com/jimmyjames177414/assumptionledger/security/advisories/new)
instead. Same for anything that got a command executed without `--allow-commands`.
