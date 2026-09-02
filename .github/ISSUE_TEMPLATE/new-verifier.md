---
name: New verifier
about: A new way to check a claim against reality
title: "verifier: "
labels: ["good-first-issue", "verifier"]
---

## What claim does it settle?

## Config keys

```yaml
verification:
  type: your_verifier
  # ...
```

## When can it NOT run?

**This is the important section.** Missing binary, unreadable path, timeout, wrong kind of
target, malformed config. Every one of those must produce `unverifiable`, never `verified`
and never `contradicted`. List them here so the tests can drive each one for real.

## Does it need a gate?

- [ ] It runs a program the *ledger file* names -> `executes_arbitrary=True`, behind `--allow-commands`
- [ ] It makes an outbound request -> `performs_network=True`, behind `--allow-network`
- [ ] Neither: it is read-only, or its argv is fixed by our code

See SECURITY.md. Getting this wrong is the one mistake that turns this tool into a
liability.
