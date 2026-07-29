"""The four gates.

Each gate is a function taking a Config and returning findings. A gate that returns no
findings passed. A gate that cannot run — a missing manifest, an unreadable letter — returns
a finding rather than an exception, because "the gate could not run" and "the gate passed"
must never be the same exit code.
"""

from __future__ import annotations

import hashlib
import re
import shlex
import subprocess
from dataclasses import dataclass
from pathlib import Path

from .config import Config

SEVERITY_ORDER = {"fail": 0, "error": 1, "warn": 2}


@dataclass(frozen=True)
class Finding:
    gate: str
    severity: str  # "fail" (invariant violated) | "error" (gate could not run) | "warn"
    subject: str
    detail: str


def _read(path: Path) -> str | None:
    try:
        return path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return None


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for block in iter(lambda: fh.read(131072), b""):
            h.update(block)
    return h.hexdigest()


# --------------------------------------------------------------------------- number provenance


def number_provenance(cfg: Config) -> list[Finding]:
    """Every reported number is regenerable rather than transcribed.

    Snapshot each declared output, run its generator, and require byte-identical output. A
    hand-edited artifact fails here, which is the point: the failure mode being prevented is
    a human typing a number into a document.
    """
    gate = "number-provenance"
    if cfg.provenance is None:
        return []
    findings: list[Finding] = []

    for gen in cfg.provenance.generators:
        before: dict[str, bytes | None] = {}
        for rel in gen.outputs:
            p = cfg.root / rel
            before[rel] = p.read_bytes() if p.exists() else None

        try:
            proc = subprocess.run(
                shlex.split(gen.command), cwd=cfg.root, capture_output=True, timeout=900
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            findings.append(Finding(gate, "error", gen.command, f"generator did not run: {exc}"))
            continue

        if proc.returncode != 0:
            tail = (proc.stderr or proc.stdout or b"").decode(errors="replace").strip()[-400:]
            findings.append(
                Finding(gate, "error", gen.command,
                        f"generator exited {proc.returncode}: {tail or 'no output'}")
            )
            continue

        for rel in gen.outputs:
            p = cfg.root / rel
            if not p.exists():
                findings.append(
                    Finding(gate, "fail", rel,
                            f"declared output not produced by `{gen.command}`")
                )
                continue
            if before[rel] is None:
                findings.append(
                    Finding(gate, "fail", rel,
                            "output was absent before the generator ran — it was not committed, "
                            "so no reader could have verified the reported values")
                )
                continue
            if p.read_bytes() != before[rel]:
                findings.append(
                    Finding(gate, "fail", rel,
                            f"regenerating with `{gen.command}` changed this file: the committed "
                            "version does not match its generator")
                )
    return findings


# ------------------------------------------------------------------- cross-artifact agreement


def cross_artifact_agreement(cfg: Config) -> list[Finding]:
    """Main text, tables, and appendices report the same value for the same quantity.

    Existing tools recompute statistics inside one document. This compares the value as
    *displayed*, across documents — the failure mode where a manuscript says 54.8 and an
    appendix still says 55.
    """
    gate = "cross-artifact-agreement"
    if cfg.artifacts is None:
        return []
    findings: list[Finding] = []

    texts: dict[str, str] = {}
    for rel in cfg.artifacts.files:
        content = _read(cfg.root / rel)
        if content is None:
            findings.append(Finding(gate, "error", rel, "file missing or unreadable"))
            continue
        texts[rel] = content

    for q in cfg.artifacts.quantities:
        try:
            rx = re.compile(q.pattern)
        except re.error as exc:
            findings.append(Finding(gate, "error", q.name, f"invalid pattern: {exc}"))
            continue
        if rx.groups < 1:
            findings.append(
                Finding(gate, "error", q.name,
                        "pattern has no capture group — it must capture the value itself")
            )
            continue

        # Values are compared case-insensitively: a quantity written "Three" in one document
        # and "three" in another is the same value, and a case-only difference reported as
        # drift trains people to ignore the gate.
        seen: dict[str, dict[str, str]] = {}
        for rel, text in texts.items():
            values: dict[str, str] = {}
            for m in rx.finditer(text):
                # Take the first group that participated. Alternation patterns
                # ("A(5)B|C(5)D") leave the other branch's group as None, which is a normal
                # way to write "this quantity is phrased differently in different documents".
                captured = next((g for g in m.groups() if g is not None), None)
                if captured is not None:
                    values[captured.casefold()] = captured
            if values:
                seen[rel] = values

        if not seen:
            findings.append(
                Finding(gate, "fail", q.name,
                        "quantity not found in any declared artifact — the pattern is stale or "
                        "the value was removed")
            )
            continue

        if cfg.artifacts.require_in_all:
            for rel in texts:
                if rel not in seen:
                    findings.append(
                        Finding(gate, "fail", f"{q.name} @ {rel}",
                                "quantity absent from this artifact while present in others")
                    )
        elif len(seen) == 1 and len(texts) > 1:
            # A cross-artifact check with a single witness is not a cross-artifact check: it
            # cannot disagree with anything, so it passes for the wrong reason. This is the
            # exact way a stale pattern turns a gate into decoration.
            findings.append(
                Finding(gate, "warn", q.name,
                        f"found in only 1 of {len(texts)} declared artifacts "
                        f"({next(iter(seen))}) — nothing to compare against, so this quantity is "
                        "not actually being cross-checked; widen the pattern or drop the entry")
            )

        distinct = sorted({key for vs in seen.values() for key in vs})
        if len(distinct) > 1:
            where = "; ".join(
                f"{rel}={sorted(vs.values())}" for rel, vs in sorted(seen.items())
            )
            findings.append(
                Finding(gate, "fail", q.name,
                        f"disagreeing values across artifacts: {distinct} ({where})")
            )
    return findings


# ------------------------------------------------------------------------ upload-set integrity


def upload_set_integrity(cfg: Config) -> list[Finding]:
    """The files submitted are the files that passed verification.

    Manifest lines are `<sha256>  <relative path>`, the format `sha256sum` writes. Missing,
    extra, and modified files are all failures: a stale appendix uploaded beside a corrected
    manuscript is the exact defect this gate exists to stop.
    """
    gate = "upload-set-integrity"
    if cfg.uploads is None:
        return []

    manifest_path = cfg.root / cfg.uploads.manifest
    root = cfg.root / cfg.uploads.root
    manifest_text = _read(manifest_path)
    if manifest_text is None:
        return [Finding(gate, "error", cfg.uploads.manifest, "manifest missing or unreadable")]
    if not root.is_dir():
        return [Finding(gate, "error", cfg.uploads.root, "upload root is not a directory")]

    expected: dict[str, str] = {}
    findings: list[Finding] = []
    for lineno, line in enumerate(manifest_text.splitlines(), start=1):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split(None, 1)
        if len(parts) != 2:
            findings.append(
                Finding(gate, "error", f"{cfg.uploads.manifest}:{lineno}",
                        "expected '<sha256>  <path>'")
            )
            continue
        digest, rel = parts[0], parts[1].strip().lstrip("*").strip()
        expected[rel] = digest

    if not expected:
        return findings + [
            Finding(gate, "error", cfg.uploads.manifest, "manifest lists no files")
        ]

    actual = {
        str(p.relative_to(root)): p
        for p in sorted(root.rglob("*"))
        if p.is_file()
    }

    for rel, digest in sorted(expected.items()):
        if rel not in actual:
            findings.append(Finding(gate, "fail", rel, "listed in the manifest but not uploaded"))
            continue
        got = _sha256(actual[rel])
        if got != digest:
            findings.append(
                Finding(gate, "fail", rel,
                        f"content differs from the verified version "
                        f"(manifest {digest[:12]}…, uploaded {got[:12]}…)")
            )

    for rel in sorted(set(actual) - set(expected)):
        findings.append(
            Finding(gate, "fail", rel, "uploaded but absent from the manifest — never verified")
        )
    return findings


# ------------------------------------------------------------- promise-to-file correspondence

_CLAIM_RE = re.compile(
    r"^[ \t]*(?:#{1,6}[ \t]*)?claim[ \t]+(?P<id>[\w.-]+)[ \t]*:?[ \t]*$", re.IGNORECASE | re.M
)
_FIELD_RE = re.compile(r"^[ \t]*(file|expect|absent|changed)[ \t]*:[ \t]*(.+?)[ \t]*$",
                       re.IGNORECASE | re.M)


@dataclass
class Claim:
    id: str
    file: str | None = None
    expect: list[str] = None  # type: ignore[assignment]
    absent: list[str] = None  # type: ignore[assignment]
    changed: bool = False

    def __post_init__(self) -> None:
        self.expect = self.expect or []
        self.absent = self.absent or []


def parse_claims(letter_text: str) -> list[Claim]:
    """Extract machine-checkable assertions from a response letter.

    The letter carries prose for the editor and, per claim, a small block of assertions:

        ## Claim 3
        file: main-manuscript-2.md
        expect: "a power-limitation subsection"
        changed: yes

    The tool checks the assertions. It does not judge whether the prose answers the reviewer
    — that is the editor's job, and no gate replaces it.
    """
    claims: list[Claim] = []
    marks = list(_CLAIM_RE.finditer(letter_text))
    for i, mark in enumerate(marks):
        end = marks[i + 1].start() if i + 1 < len(marks) else len(letter_text)
        block = letter_text[mark.end():end]
        claim = Claim(id=mark.group("id"))
        for field_match in _FIELD_RE.finditer(block):
            key = field_match.group(1).lower()
            value = field_match.group(2).strip().strip('"').strip("'")
            if key == "file":
                claim.file = value
            elif key == "expect":
                claim.expect.append(value)
            elif key == "absent":
                claim.absent.append(value)
            elif key == "changed":
                claim.changed = value.lower() in {"yes", "true", "1"}
        claims.append(claim)
    return claims


def promise_to_file(cfg: Config) -> list[Finding]:
    """Every change a response letter claims is present in the submitted file.

    This is the gate no published or commercially available system provides. It is cheap
    precisely because the letter already enumerates the claims — the enumeration just has to
    be addressable.
    """
    gate = "promise-to-file-correspondence"
    if cfg.promises is None:
        return []

    letter_text = _read(cfg.root / cfg.promises.letter)
    if letter_text is None:
        return [Finding(gate, "error", cfg.promises.letter, "response letter missing or unreadable")]

    current = cfg.root / cfg.promises.current
    if not current.is_dir():
        return [Finding(gate, "error", cfg.promises.current, "current round is not a directory")]
    previous = (cfg.root / cfg.promises.previous) if cfg.promises.previous else None
    if previous is not None and not previous.is_dir():
        return [Finding(gate, "error", cfg.promises.previous, "previous round is not a directory")]

    claims = parse_claims(letter_text)
    if not claims:
        return [
            Finding(gate, "error", cfg.promises.letter,
                    "no claims found — the letter must enumerate claims as 'Claim <id>' blocks "
                    "with file/expect/absent/changed assertions")
        ]

    findings: list[Finding] = []
    for claim in claims:
        subject = f"claim {claim.id}"
        if not claim.file:
            findings.append(
                Finding(gate, "error", subject, "claim declares no 'file:' — nothing to check against")
            )
            continue
        if not (claim.expect or claim.absent or claim.changed):
            findings.append(
                Finding(gate, "error", subject,
                        "claim declares no assertion (expect / absent / changed) — an "
                        "unverifiable claim is indistinguishable from an unkept one")
            )
            continue

        target = current / claim.file
        text = _read(target)
        if text is None:
            findings.append(
                Finding(gate, "fail", f"{subject} → {claim.file}",
                        "claimed file is not in the current round")
            )
            continue

        for needle in claim.expect:
            if needle not in text:
                findings.append(
                    Finding(gate, "fail", f"{subject} → {claim.file}",
                            f"letter claims this change, but the file does not contain: {needle!r}")
                )
        for needle in claim.absent:
            if needle in text:
                findings.append(
                    Finding(gate, "fail", f"{subject} → {claim.file}",
                            f"letter claims this was removed, but the file still contains: {needle!r}")
                )
        if claim.changed:
            if previous is None:
                findings.append(
                    Finding(gate, "error", subject,
                            "claim asserts 'changed' but no [promises] previous round is configured")
                )
            else:
                old = _read(previous / claim.file)
                if old is None:
                    findings.append(
                        Finding(gate, "warn", f"{subject} → {claim.file}",
                                "no previous version to compare against; treating as new file")
                    )
                elif old == text:
                    findings.append(
                        Finding(gate, "fail", f"{subject} → {claim.file}",
                                "letter claims this file changed, but it is byte-identical to the "
                                "previous round")
                    )
    return findings


GATES = {
    "provenance": number_provenance,
    "artifacts": cross_artifact_agreement,
    "uploads": upload_set_integrity,
    "promises": promise_to_file,
}
