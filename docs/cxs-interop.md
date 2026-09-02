# CXS v0.1 interop

This project ships the Context Experiment Interchange Spec schemas in
[`schemas/cxs/`](../schemas/cxs) as **vendored copies**. No sibling project is a
dependency, and none is imported. The interop claim is about files, and it is testable:
[`tests/test_cxs_conformance.py`](../tests/test_cxs_conformance.py) validates the output of
a real check run against those schemas.

```bash
assumptionledger check assumptions.yaml --cxs-out results/
# results/manifest.json
# results/outcomes.jsonl
```

## What we claim, and what we do not

assumptionledger is **not an experiment runner**. It does not perturb a context, it does not
sweep interventions, and a check is not a trial. So only part of the spec applies, and
pretending otherwise would be exactly the sort of dressed-up conformance the spec exists to
prevent.

| CXS artefact | Written? | Why |
|---|---|---|
| `manifest.json` | yes | A check run has a real reproducibility envelope. |
| `outcomes.jsonl` | yes | A verifier scoring a claim is genuinely the same shape as a scorer scoring a trial. |
| `trials.jsonl` | **no** | There is no model call and no response text to record. An empty file would be worse than an absent one. |
| `interventions.json` | **no** | Nothing here transforms a context. |
| `report.json` / `report.md` | **no** | Use `assumptionledger check --json` and the human report. |

## The mapping

| CXS field | assumptionledger |
|---|---|
| `trial_id` | the assumption's content-addressed id (`sha256(claim\|rule)`, truncated) |
| `scorer` | `assumption_verifier:<verifier type>:v1` |
| `score` | `1.0` verified, `0.0` contradicted, **`null` unverifiable** |
| `passed` | `true`, `false`, **`null` unverifiable** |
| `detail` | claim, severity, state, extractor, rule, and the observed value |

### The one widening of the spec

CXS types `score` as a number. Our vendored `outcome.schema.json` allows `null`, and this is
deliberate: **an assumption that could not be checked is not an assumption that scored
zero.** Collapsing "unknown" into "failed" would destroy the distinction the whole tool is
built on, and would make an aggregate over these outcomes silently wrong. If the spec later
adopts a first-class unknown, we will move to it.

## Fields we fill honestly rather than flatteringly

- **`determinism: "stochastic"`.** The rules extractor and every verifier are deterministic
  in practice, but CXS forbids claiming `deterministic` without having observed identical
  output across repeats, and a check runs once. So we report `stochastic` and explain why in
  `notes`. A tool that claimed otherwise would be asserting something it had not measured.
- **`models: []` and `interventions: []`.** Nothing was called and nothing was perturbed.
- **`totals.model_calls: 0`.** A check never contacts a model. Only
  `extract --extractor llm` does, and that is a separate command.
- **`repeats: 1`.** Because that is what happened.

## Reading our output elsewhere

Anything that consumes CXS outcomes can read a check run. Treat a `null` score as "no
observation", not as a failure, and drop it from any aggregate rather than counting it as
zero.
