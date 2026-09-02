"""The ``assumptionledger`` command line.

Exit codes, which are the contract CI depends on::

    0  nothing critical is contradicted
    1  a critical assumption is contradicted (or, with --strict, could not be checked)
    2  the command could not run - bad file, bad flag, unreadable ledger

Two flags gate everything that touches the outside world, and both default to off:
``--allow-commands`` (run the ``command`` verifiers a ledger file specifies) and
``--allow-network`` (let a ledger file decide what this machine connects to). Without
them, those verifiers report ``unverifiable`` - never ``verified``.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from . import cxs
from .diff import diff as diff_ledgers
from .diff import render as render_diff
from .engine import CheckOptions, check
from .explain import explain as build_explain_payload
from .explain import summarise
from .extract import llm as llm_extractor
from .extract import rules as rules_extractor
from .extract.rules import RuleError, load_rules
from .extract.traces import TraceFormatError, load_trace
from .models import Ledger, State, utcnow
from .provider import BudgetExceeded, ProviderError, build_provider
from .report import render as render_report
from .states import promote
from .store import LedgerFormatError, LedgerStore, dump_ledger, load_ledger, save_ledger
from .verifiers import REGISTRY

EXIT_OK = 0
EXIT_BLOCKED = 1
EXIT_ERROR = 2

PROGRAM = "assumptionledger"
DESCRIPTION = (
    "Make an agent state what it is assuming, in machine-checkable form, and execute that "
    "statement against reality before it acts."
)


# --- argument parsing ---------------------------------------------------------------


def _add_gate_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--allow-commands",
        action="store_true",
        help=(
            "run 'command' verifiers from the ledger. A ledger file chooses what these "
            "execute, so treat an untrusted ledger like untrusted code. Off by default."
        ),
    )
    parser.add_argument(
        "--allow-network",
        action="store_true",
        help=(
            "run verifiers that make outbound requests (http_status). A ledger file "
            "chooses the URL. Off by default."
        ),
    )
    parser.add_argument(
        "--cwd",
        type=Path,
        default=None,
        help="directory relative paths and git verifiers resolve against (default: .)",
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=10.0,
        help="per-verifier timeout in seconds (default: 10)",
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog=PROGRAM, description=DESCRIPTION)
    parser.add_argument("--version", action="version", version=f"{PROGRAM} 0.1.0")
    subparsers = parser.add_subparsers(dest="command", required=True)

    # extract
    extract = subparsers.add_parser(
        "extract",
        help="turn an agent trace into a ledger of assumptions",
        description=(
            "The rules extractor is deterministic and needs no model and no network. The "
            "llm extractor is opt-in and everything it produces enters as 'inferred', "
            "which can never satisfy a critical gate on its own."
        ),
    )
    extract.add_argument(
        "trace", type=Path, help="agent trace (native JSON/YAML, or OpenAI messages)"
    )
    extract.add_argument(
        "--extractor",
        choices=("rules", "llm", "both"),
        default="rules",
        help="default: rules (offline, deterministic)",
    )
    extract.add_argument(
        "-o", "--out", type=Path, default=None, help="write here instead of stdout"
    )
    extract.add_argument("--format", choices=("yaml", "json"), default="yaml")
    extract.add_argument("--verbose", action="store_true", help="report rules that could not fire")
    extract.add_argument("--base-url", default=None, help="OpenAI-compatible endpoint (llm only)")
    extract.add_argument("--model", default=None, help="model name (llm only)")
    extract.add_argument("--temperature", type=float, default=0.0)
    extract.add_argument("--max-tokens", type=int, default=1024)
    extract.add_argument(
        "--dry-run",
        action="store_true",
        help="print the number of model calls and an estimated token count, then stop",
    )
    extract.add_argument("--max-calls", type=int, default=None, help="hard stop on model calls")
    extract.add_argument("--cache-dir", type=Path, default=None)
    extract.add_argument("--no-cache", action="store_true")

    # check
    check_parser = subparsers.add_parser(
        "check", help="run the verifiers and report; exit 1 on a critical contradiction"
    )
    check_parser.add_argument("ledger", type=Path)
    check_parser.add_argument("--json", action="store_true", help="machine-readable output")
    check_parser.add_argument(
        "--strict",
        action="store_true",
        help="also fail when a critical assumption could not be checked (fail closed)",
    )
    check_parser.add_argument(
        "--reuse-fresh",
        action="store_true",
        help="skip re-running a verifier whose previous verdict has not expired",
    )
    check_parser.add_argument("--verbose", action="store_true", help="show rule and step per row")
    check_parser.add_argument(
        "--write", action="store_true", help="write the checked ledger back to disk"
    )
    check_parser.add_argument(
        "--store", type=Path, default=None, help="append this run to a SQLite history"
    )
    check_parser.add_argument(
        "--cxs-out", type=Path, default=None, help="write CXS manifest.json + outcomes.jsonl here"
    )
    _add_gate_arguments(check_parser)

    # explain
    explain_parser = subparsers.add_parser(
        "explain",
        help="check, then emit the structured replan payload",
        description=(
            "Runs the same verifiers as 'check' and prints JSON describing what was "
            "assumed, what is actually true, and what is still unknown - intended as input "
            "to whatever produced the trace."
        ),
    )
    explain_parser.add_argument("ledger", type=Path)
    explain_parser.add_argument("--indent", type=int, default=2)
    _add_gate_arguments(explain_parser)

    # diff
    diff_parser = subparsers.add_parser("diff", help="compare two ledgers")
    diff_parser.add_argument("old", type=Path)
    diff_parser.add_argument("new", type=Path)
    diff_parser.add_argument("--json", action="store_true")

    # promote
    promote_parser = subparsers.add_parser(
        "promote",
        help="promote an inferred assumption so it can be checked",
        description=(
            "A human vouching for a model-proposed claim. This is the only manual way an "
            "'inferred' assumption becomes checkable."
        ),
    )
    promote_parser.add_argument("ledger", type=Path)
    promote_parser.add_argument("--id", required=True, help="assumption id, or 'all'")
    promote_parser.add_argument("--reason", default="reviewed by operator")
    promote_parser.add_argument("-o", "--out", type=Path, default=None, help="default: in place")

    # rules
    rules_parser = subparsers.add_parser("rules", help="list the extraction rules")
    rules_parser.add_argument("--json", action="store_true")
    rules_parser.add_argument("--count", action="store_true", help="print counts only")

    # verifiers
    verifiers_parser = subparsers.add_parser("verifiers", help="list the verifier types")
    verifiers_parser.add_argument("--json", action="store_true")

    # export
    export_parser = subparsers.add_parser("export", help="export a SQLite history to JSONL")
    export_parser.add_argument("--store", type=Path, required=True)
    export_parser.add_argument("--out", type=Path, required=True)

    return parser


# --- commands -----------------------------------------------------------------------


def _check_options(args: argparse.Namespace) -> CheckOptions:
    return CheckOptions(
        cwd=(args.cwd or Path.cwd()).resolve(),
        allow_commands=args.allow_commands,
        allow_network=args.allow_network,
        timeout=args.timeout,
        strict=getattr(args, "strict", False),
        reuse_fresh=getattr(args, "reuse_fresh", False),
    )


def command_extract(args: argparse.Namespace, out: Any, err: Any) -> int:
    trace = load_trace(args.trace)
    ledger = Ledger(source=str(args.trace), generated_at=utcnow())
    meta: dict[str, Any] = {"trace_format": trace.format, "steps": len(trace)}

    if args.extractor in ("rules", "both"):
        result = rules_extractor.extract(trace, load_rules())
        ledger.assumptions.extend(result.assumptions)
        meta["rules_fired"] = sorted(result.matched_rules)
        if args.verbose:
            for warning in result.warnings:
                print(f"note: {warning}", file=err)

    if args.extractor in ("llm", "both"):
        if args.dry_run:
            plan = llm_extractor.dry_run(trace)
            print(
                f"dry run: {plan['model_calls']} model call(s), "
                f"~{plan['estimated_prompt_tokens']} prompt tokens (estimate, not a "
                f"measurement), {plan['steps']} trace step(s)",
                file=out,
            )
            return EXIT_OK
        provider = build_provider(
            base_url=args.base_url,
            model=args.model,
            temperature=args.temperature,
            max_tokens=args.max_tokens,
            cache_dir=args.cache_dir,
            use_cache=not args.no_cache,
            max_calls=args.max_calls,
        )
        proposed = llm_extractor.extract(trace, provider)
        promoted = llm_extractor.promote_with_rules(proposed, ledger.assumptions)
        existing = {a.id for a in ledger.assumptions}
        ledger.assumptions.extend(a for a in proposed if a.id not in existing)
        meta["llm"] = {
            "model": provider.descriptor.model,
            "base_url": provider.descriptor.base_url,
            "proposed": len(proposed),
            "promoted_by_rules": promoted,
        }
        print(
            f"note: {len(proposed)} model-proposed assumption(s), {promoted} promoted by a "
            "matching rule; the rest stay 'inferred' and cannot satisfy a critical gate",
            file=err,
        )
    elif args.dry_run:
        print("dry run: 0 model calls - the rules extractor never calls a model", file=out)
        return EXIT_OK

    ledger.meta = meta
    text = dump_ledger(ledger, args.format)
    if args.out:
        save_ledger(ledger, args.out, args.format)
        critical = sum(1 for a in ledger.assumptions if a.is_critical)
        print(
            f"{len(ledger.assumptions)} assumption(s) ({critical} critical) -> {args.out}",
            file=out,
        )
    else:
        print(text, end="", file=out)
    return EXIT_OK


def command_check(args: argparse.Namespace, out: Any, err: Any) -> int:
    ledger = load_ledger(args.ledger)
    ledger.source = ledger.source or str(args.ledger)
    report = check(ledger, _check_options(args))

    if args.store:
        LedgerStore(args.store).record(report)
    if args.cxs_out:
        written = cxs.write_run(report, args.cxs_out)
        print(f"note: wrote {written['manifest']} and {written['outcomes']}", file=err)
    if args.write:
        save_ledger(ledger, args.ledger)

    if args.json:
        payload = {
            "blocked": report.blocked,
            "exit_code": report.exit_code,
            "counts": report.counts,
            "summary": summarise(report),
            "assumptions": [
                {
                    **row.assumption.to_dict(),
                    "reason": row.reason,
                    "duration_ms": row.duration_ms,
                }
                for row in report.rows
            ],
        }
        print(json.dumps(payload, indent=2), file=out)
    else:
        print(render_report(report, verbose=args.verbose, stream=out), end="", file=out)
    return report.exit_code


def command_explain(args: argparse.Namespace, out: Any, err: Any) -> int:
    ledger = load_ledger(args.ledger)
    ledger.source = ledger.source or str(args.ledger)
    report = check(ledger, _check_options(args))
    print(json.dumps(build_explain_payload(report), indent=args.indent), file=out)
    return report.exit_code


def command_diff(args: argparse.Namespace, out: Any, err: Any) -> int:
    result = diff_ledgers(load_ledger(args.old), load_ledger(args.new))
    if args.json:
        print(json.dumps(result.to_dict(), indent=2), file=out)
    else:
        print(render_diff(result), end="", file=out)
    return EXIT_OK


def command_promote(args: argparse.Namespace, out: Any, err: Any) -> int:
    ledger = load_ledger(args.ledger)
    targets = (
        [a for a in ledger.assumptions if a.state is State.INFERRED]
        if args.id == "all"
        else [a for a in ledger.assumptions if a.id == args.id]
    )
    if not targets:
        print(f"error: no inferred assumption matching {args.id!r}", file=err)
        return EXIT_ERROR
    promoted = 0
    for assumption in targets:
        if assumption.state is not State.INFERRED:
            print(
                f"note: {assumption.id} is {assumption.state.value}, not inferred; skipped",
                file=err,
            )
            continue
        promote(assumption, by="human", reason=args.reason)
        promoted += 1
    save_ledger(ledger, args.out or args.ledger)
    print(
        f"promoted {promoted} assumption(s) to 'unverified'. They still need a verifier "
        "before they can be checked.",
        file=out,
    )
    return EXIT_OK


def command_rules(args: argparse.Namespace, out: Any, err: Any) -> int:
    rules = load_rules()
    emissions = sum(len(rule.emit) for rule in rules)
    checkable = sum(1 for rule in rules for e in rule.emit if e.verification)
    if args.count:
        print(
            f"{len(rules)} rules, {emissions} assumption kinds "
            f"({checkable} with a verifier, {emissions - checkable} named but not checkable)",
            file=out,
        )
        return EXIT_OK
    if args.json:
        payload = [
            {
                "id": rule.id,
                "description": rule.description,
                "file": rule.source_file,
                "tools": list(rule.tools),
                "arguments": list(rule.arguments),
                "emits": [
                    {
                        "claim": e.claim,
                        "severity": e.severity.value,
                        "verifier": e.verification["type"] if e.verification else None,
                        "tags": list(e.tags),
                    }
                    for e in rule.emit
                ],
            }
            for rule in rules
        ]
        print(json.dumps(payload, indent=2), file=out)
        return EXIT_OK
    for rule in rules:
        print(f"{rule.id}  ({rule.source_file})", file=out)
        for emission in rule.emit:
            verifier = emission.verification["type"] if emission.verification else "no verifier"
            print(f"    [{emission.severity.value}] {emission.claim}  -> {verifier}", file=out)
    print(
        f"\n{len(rules)} rules, {emissions} assumption kinds "
        f"({checkable} with a verifier, {emissions - checkable} named but not checkable)",
        file=out,
    )
    return EXIT_OK


def command_verifiers(args: argparse.Namespace, out: Any, err: Any) -> int:
    infos = [REGISTRY[name] for name in sorted(REGISTRY)]
    if args.json:
        print(
            json.dumps(
                [
                    {
                        "name": info.name,
                        "description": info.description,
                        "config_keys": list(info.config_keys),
                        "gated_by": info.gate_flag,
                    }
                    for info in infos
                ],
                indent=2,
            ),
            file=out,
        )
        return EXIT_OK
    for info in infos:
        gate = f"  [requires {info.gate_flag}]" if info.gate_flag else ""
        print(f"{info.name}{gate}", file=out)
        print(f"    {info.description}", file=out)
        print(f"    config: {', '.join(info.config_keys)}", file=out)
    return EXIT_OK


def command_export(args: argparse.Namespace, out: Any, err: Any) -> int:
    if not args.store.exists():
        print(f"error: no such store: {args.store}", file=err)
        return EXIT_ERROR
    written = LedgerStore(args.store).export_jsonl(args.out)
    print(f"wrote {written} observation(s) to {args.out}", file=out)
    return EXIT_OK


COMMANDS = {
    "extract": command_extract,
    "check": command_check,
    "explain": command_explain,
    "diff": command_diff,
    "promote": command_promote,
    "rules": command_rules,
    "verifiers": command_verifiers,
    "export": command_export,
}


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(list(argv) if argv is not None else None)
    out = sys.stdout
    err = sys.stderr
    try:
        return COMMANDS[args.command](args, out, err)
    except (TraceFormatError, LedgerFormatError, RuleError) as exc:
        print(f"error: {exc}", file=err)
        return EXIT_ERROR
    except (BudgetExceeded, ProviderError) as exc:
        print(f"error: {exc}", file=err)
        return EXIT_ERROR
    except FileNotFoundError as exc:
        print(f"error: no such file: {exc.filename}", file=err)
        return EXIT_ERROR
    except OSError as exc:
        print(f"error: {exc}", file=err)
        return EXIT_ERROR
    except KeyboardInterrupt:  # pragma: no cover - interactive only
        print("interrupted", file=err)
        return EXIT_ERROR


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
