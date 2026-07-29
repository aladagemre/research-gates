"""Command-line entry point.

Exit codes are the contract, because a gate is only a gate if something fails on it:

    0  every requested gate ran and found nothing
    1  at least one invariant is violated  (severity: fail)
    2  at least one gate could not run     (severity: error)

2 outranks 1: "the check did not run" must never be mistaken for "the check passed."
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from . import __version__
from .checks import GATES, Finding
from .config import Config, ConfigError, load

ORDER = ("provenance", "artifacts", "uploads", "promises")
LABEL = {
    "provenance": "number provenance",
    "artifacts": "cross-artifact agreement",
    "uploads": "upload-set integrity",
    "promises": "promise-to-file correspondence",
}


def run(cfg: Config, requested: list[str]) -> list[Finding]:
    findings: list[Finding] = []
    for name in requested:
        try:
            findings.extend(GATES[name](cfg))
        except Exception as exc:  # noqa: BLE001 — a crashed gate must not read as a passed gate
            findings.append(
                Finding(
                    gate=name,
                    severity="error",
                    subject=f"{name} gate",
                    detail=f"the gate crashed and checked nothing: {type(exc).__name__}: {exc}",
                )
            )
    return findings


def report(cfg: Config, requested: list[str], findings: list[Finding], stream=None) -> int:
    # Resolved at call time, not at definition: binding sys.stdout in the signature captures
    # whatever stdout was at import and silently ignores later redirection.
    stream = sys.stdout if stream is None else stream
    gate_of = {
        "number-provenance": "provenance",
        "cross-artifact-agreement": "artifacts",
        "upload-set-integrity": "uploads",
        "promise-to-file-correspondence": "promises",
    }
    grouped: dict[str, list[Finding]] = {name: [] for name in requested}
    for f in findings:
        grouped.setdefault(gate_of.get(f.gate, f.gate), []).append(f)

    for name in requested:
        items = grouped.get(name, [])
        configured = getattr(cfg, name) is not None
        if not configured:
            print(f"  skip  {LABEL[name]}: not declared in gates.toml", file=stream)
            continue
        if not items:
            print(f"  pass  {LABEL[name]}", file=stream)
            continue
        worst = "error" if any(i.severity == "error" for i in items) else (
            "fail" if any(i.severity == "fail" for i in items) else "warn")
        print(f"  {worst.upper():5} {LABEL[name]}", file=stream)
        for item in items:
            print(f"          [{item.severity}] {item.subject}", file=stream)
            print(f"                  {item.detail}", file=stream)

    if any(f.severity == "error" for f in findings):
        return 2
    if any(f.severity == "fail" for f in findings):
        return 1
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="research-gates",
        description="Executable exit gates for cross-artifact and cross-round research invariants.",
    )
    parser.add_argument("gates", nargs="*", choices=[*ORDER, "all"],
                        help="gates to run (default: all declared)")
    parser.add_argument("-c", "--config", default="gates.toml", type=Path,
                        help="path to gates.toml (default: ./gates.toml)")
    parser.add_argument("--version", action="version", version=f"research-gates {__version__}")
    args = parser.parse_args(argv)

    try:
        cfg = load(args.config)
    except ConfigError as exc:
        print(f"config error: {exc}", file=sys.stderr)
        return 2

    chosen = args.gates or ["all"]
    if "all" in chosen:
        requested = [g for g in ORDER if getattr(cfg, g) is not None]
        if not requested:
            print("config error: no gates declared", file=sys.stderr)
            return 2
    else:
        requested = [g for g in ORDER if g in chosen]

    print(f"research-gates {__version__} — {args.config}")
    findings = run(cfg, requested)
    code = report(cfg, requested, findings)
    fails = sum(1 for f in findings if f.severity == "fail")
    errors = sum(1 for f in findings if f.severity == "error")
    print(f"\n{len(requested)} gate(s) run — {fails} invariant violation(s), {errors} gate error(s)")
    return code


if __name__ == "__main__":
    raise SystemExit(main())
