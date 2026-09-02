# NOVELTY.md — AssumptionLedger

Novelty gate completed 2026-09-02, before any code was written. This project was **substantially
reshaped** as a result: the loop it originally proposed is already shipped several times over,
including inside the very tool it would be built with. Every claim is sourced.

---

## 1. Problem

Agents act on invisible assumptions: the default branch is `main`; the working tree is clean; the
target is staging; this resource does not already exist; this operation is reversible; the docs are
current; nothing has changed since I last looked. These are not written down anywhere, so nobody
checks them, and they surface only as failures.

## 2. Closest existing projects

**The proposed core loop — declare a condition → evaluate against live state → block the action — is
not a gap.** It has at least five independent shipping or peer-reviewed implementations:

| Implementation | URL | Verified | Note |
|---|---|---|---|
| **Claude Code `PreToolUse` hooks** | [docs](https://code.claude.com/docs/en/hooks) | shipping | Runs an arbitrary command before a tool call, inspects live state, returns `permissionDecision: "deny"`; exit code 2 blocks unconditionally. **This is `git status --porcelain` → non-empty → deny, in four lines of bash, today, with no new library.** The repository this research was conducted in already does exactly this in `.claude/hooks/guard.mjs` |
| **Kyverno** | [kyverno/kyverno](https://github.com/kyverno/kyverno) | **8,098★, pushed 2026-09-02** | Policies call `resource.Get()`/`resource.List()` to fetch **live** cluster state at admission time. In production since 2019 |
| **Open Policy Agent / Rego, Cedar** | — | mature | Declarative action gating |
| **goss** | [goss-org/goss](https://github.com/goss-org/goss) | **5,959★, pushed 2026-09-02** | Its `command` resource already has `exec`/`exit-status`/`stdout`/`stderr`/`timeout`/`skip`/retry — **strictly more complete than our verification spec** — plus 16 other resource types. Our YAML is, essentially, goss |
| **AgentSpec** | [arXiv:2503.18666](https://arxiv.org/abs/2503.18666) | peer-reviewed | Predicates are user Python; enforcement verbs include `stop` |
| **Progent** | — | peer-reviewed | SMT-checked monotonic confinement — **the bar for letting an agent author its own preconditions, which we do not clear** |
| **Microsoft agent-governance-toolkit** | — | 6,180★ | Spec states outright: *"Intervention point evaluation performs no input or output of its own"* — external data arrives via pre-execution annotators |
| **UCIRS** | npm `ucirs` | 1★, ~40 downloads/month | The closest artifact by far. `.ucirs/assumptions.yaml`, states `active`/`aged`/`expired`/`unknown`, `expiresAt`, `reviewAfter`, blocks commits on irreversible changes lacking an assumption. Its README: *"UCIRS cannot determine if an assumption is correct, only that one exists."* That sentence is simultaneously the best third-party validation of our executable-verification thesis and proof someone staked this ground first |
| **AssumptionMiner** | [arXiv:2607.22898](https://arxiv.org/abs/2607.22898) | — | **The only system that extracts an LLM's implicit assumptions — and it never verifies and never blocks.** This is the paper that justifies our headline |

## 3. Closest academic work

- **Design by contract** — Eiffel, `icontract`, `deal`, Dafny, JML, SPARK. Preconditions are a solved
  1980s idea.
- **Runtime verification** — monitors over traces; LTL3's `true`/`false`/`inconclusive`.
- **TOCTOU in agents** — [arXiv:2508.17155](https://arxiv.org/abs/2508.17155) establishes
  "checked once, trusted forever" as a **named, measured, unsolved** problem (12%→8% residual).
- **Freshness-Bounded Shield** — [arXiv:2608.26306](https://arxiv.org/abs/2608.26306), published
  **2026-08-26**, does TTL-on-verdict with a principled volatility-derived horizon. This is one week
  old and it narrows our §5.3 sharply.

## 4. Exact overlap

- The gate is commodity. `PreToolUse` hooks, Kyverno, OPA, Cedar, AgentSpec.
- Executable state predicates in YAML are commodity (goss, Kyverno).
- Assumption records with a lifecycle exist (UCIRS).
- Preconditions are design-by-contract, 1979 onward.
- `verified`/`contradicted`/`unverifiable` is **LTL3's `true`/`false`/`inconclusive` renamed.**
- Verdict freshness/TTL was published a week before we started.

## 5. Exact differentiation

Ordered by how much each survives scrutiny. The first is the project; the rest are supporting.

1. **Agent-authored assumptions — the one idea with no prior art found at all.**
   Every ledger surveyed is *human*-authored: a developer writes the YAML, an operator writes the
   goss file, a vendor writes the preflight spec. AssumptionMiner extracts an LLM's implicit
   assumptions but **never verifies and never blocks**. The specific move —
   **the agent states what it is currently assuming, in a machine-checkable form, and that statement
   is executed against reality before it acts** — was not found anywhere.
   This is the headline and everything else is scaffolding.

2. **`contradicted` → replan, not `contradicted` → deny.** Every gate surveyed terminates in
   allow / deny / ask. Routing a failed predicate back to the planner as *structured information* —
   "you assumed X; X is false; here is what is actually true" — was not found as a first-class
   mechanism. Small, real, and the part that is about *agents* rather than about *policy*.

3. **Re-verification of an already-verified fact.** TOCTOU is named and measured; design-by-contract
   has no lifecycle; runtime verification consumes traces rather than persisting beliefs; policy
   engines evaluate a fresh snapshot and keep nothing. **Caveat, and it is serious: the
   Freshness-Bounded Shield (2026-08-26) does exactly this. This white space is one week old.**

4. **The three-way composition** — executable predicates + assumption lifecycle + agent gate — is
   unoccupied as a single artifact. But this is an *integration* gap, not a capability gap. There is
   no moat here, only a head start, and the README should not pretend otherwise.

**Two inherited hard problems, stated up front rather than discovered by a critic:**

1. **Weak self-authored preconditions.** If the agent writes its own preconditions, nothing stops it
   writing weak ones. Progent's answer is SMT-checked monotonic confinement. That is the bar, we do
   not clear it in v0.1, and we say so in the README body — not only in a footnote.
2. **Execution-based verification is an ACE surface.** AgentTrust explicitly rejects this approach as
   reintroducing *"the very arbitrary-execution risk we are guarding against."* They are right that
   `verification: {type: command}` executes shell, and that an LLM-authored command would be an ACE
   surface driven by model output. Our mitigations, all enforced in code and tested: the `llm`
   extractor may **never** emit a `command` verifier; `--allow-commands` defaults OFF and applies to
   any ledger whose provenance is not `rules`; SECURITY.md names this objection directly and states
   it fairly before answering it.

**Also note the naming collision we hit:** `assumptions` has been on PyPI since 2021 (*"Generating
Markdown assumptions logs from code comments"*) **and its console script is also `assumptions`** — a
topical collision, not merely a name one. `assume` is likewise taken. Our CLI is therefore
`assumptionledger`, with `aledger` as a short alias.

## 6. Why a developer would choose ours

- You want to see, in writing, what your agent believed before it did the thing that broke.
- You want a failed check to *improve the next plan*, not just abort the run.
- You already have `PreToolUse` hooks and want the assumptions to be data rather than bash.

## 7. What is actually novel

Agent-authored, machine-checkable assumptions, executed against live state, with contradictions fed
back as structured replanning input. Extraction is the contribution; the gate is commodity plumbing
we are honest about.

## 8. What is NOT novel

The gate. Executable predicates. YAML state assertions. Preconditions. Policy engines. Admission
control. Verdict TTL. Three-valued verdicts. Assumption lifecycle records.

## 9. Claims we must not make

| Forbidden | Why false | Source |
|---|---|---|
| "First to verify a precondition against live state and block an agent action" | Claude Code `PreToolUse`; Kyverno since 2019 | code.claude.com/docs/en/hooks ; kyverno/kyverno |
| "First executable-predicate format" | **goss's `command` resource is strictly more complete than ours** (exec/exit-status/stdout/stderr/timeout/skip/retry + 16 other resource types), 5,959★, pushed 2026-09-02 | github.com/goss-org/goss |
| "First assumption ledger with a lifecycle" | UCIRS ships `active`/`aged`/`expired`/`unknown` with `expiresAt` and commit blocking | npm `ucirs` |
| "First to extract an LLM's implicit assumptions" | AssumptionMiner does exactly this | arXiv:2607.22898 |
| "Executable verification is obviously safe" | AgentTrust rejects it as reintroducing arbitrary-execution risk. We mitigate; we do not dismiss | see §5 |
| "Preconditions for AI agents are a new idea" | Design by contract, 1980s | Eiffel, Dafny |
| "Our seven states are novel" | `verified/contradicted/unverifiable` = LTL3 renamed; `active/aged/expired` = UCIRS. Only `inferred` and `superseded` are unclaimed | Bauer/Leucker/Schallhart; UCIRS |
| "First to handle stale verification" | Freshness-Bounded Shield, 2026-08-26 | arXiv:2608.26306 |
| "This prevents the agent from deceiving itself" | It does not. An agent that writes weak preconditions passes them | Progent |

Banned: "first ever", "revolutionary", "makes agents safe".

## 10. Recommendation

**RESHAPE, then GO — with the headline moved.**

The original pitch ("declare a condition, verify it, gate the action") is **dead as a novelty claim**
and the README must concede that in the prior-art section, naming `PreToolUse` hooks and Kyverno
specifically. Pretending otherwise would be disproved by anyone who has read the Claude Code docs.

The project survives because one idea inside it has no prior art: **making the agent's own implicit
assumptions explicit and executable.** Extraction, not enforcement, is the product. v0.1 must lead
with `assumptionledger extract`, treat verification as commodity plumbing it happens to include, and be
loud that the enforcement layer is a thin wrapper over things that already exist.

**Honest sizing:** thinner than the other three in this batch, with a one-week-old competitor on
§5.3. It earns its place only if the extraction genuinely works on real traces — which is exactly
what v0.1 must demonstrate rather than assert.
