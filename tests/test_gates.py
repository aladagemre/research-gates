"""Each gate is tested twice: once on a compliant tree, once on the exact defect it exists
to catch. A gate with only a happy-path test is a gate nobody knows fires.
"""

from __future__ import annotations

import hashlib
import sys
import textwrap
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from research_gates import cli, load  # noqa: E402
from research_gates.checks import (  # noqa: E402
    cross_artifact_agreement,
    number_provenance,
    parse_claims,
    promise_to_file,
    upload_set_integrity,
)
from research_gates.config import ConfigError  # noqa: E402


def write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(textwrap.dedent(text), encoding="utf-8")
    return path


def cfg_for(tmp: Path, toml: str):
    write(tmp / "gates.toml", toml)
    return load(tmp / "gates.toml")


# ------------------------------------------------------------------------------- provenance


PROV_TOML = """
    [provenance]
    generators = [
      { command = "python gen.py", outputs = ["out.txt"] },
    ]
"""


def test_provenance_passes_when_committed_output_matches_generator(tmp_path):
    write(tmp_path / "gen.py", "open('out.txt','w').write('value: 42\\n')")
    write(tmp_path / "out.txt", "value: 42\n")
    assert number_provenance(cfg_for(tmp_path, PROV_TOML)) == []


def test_provenance_fails_on_hand_edited_artifact(tmp_path):
    """The defect: someone typed a number into the generated file."""
    write(tmp_path / "gen.py", "open('out.txt','w').write('value: 42\\n')")
    write(tmp_path / "out.txt", "value: 43\n")
    findings = number_provenance(cfg_for(tmp_path, PROV_TOML))
    assert [f.severity for f in findings] == ["fail"]
    assert "does not match its generator" in findings[0].detail


def test_provenance_fails_when_output_was_never_committed(tmp_path):
    write(tmp_path / "gen.py", "open('out.txt','w').write('value: 42\\n')")
    findings = number_provenance(cfg_for(tmp_path, PROV_TOML))
    assert findings[0].severity == "fail"
    assert "not committed" in findings[0].detail


def test_provenance_errors_when_generator_crashes(tmp_path):
    write(tmp_path / "gen.py", "raise SystemExit(3)")
    write(tmp_path / "out.txt", "x\n")
    findings = number_provenance(cfg_for(tmp_path, PROV_TOML))
    assert findings[0].severity == "error"


# -------------------------------------------------------------------------------- artifacts


ART_TOML = """
    [artifacts]
    files = ["manuscript.md", "appendix.md"]

    [[artifacts.quantity]]
    name = "mechanical share"
    pattern = 'mechanically checkable[^0-9]{0,40}([0-9]+\\.[0-9])%'
"""


def test_artifacts_passes_when_documents_agree(tmp_path):
    write(tmp_path / "manuscript.md", "mechanically checkable categories account for 54.8% of ...")
    write(tmp_path / "appendix.md", "mechanically checkable: 54.8% (see Table 1)")
    assert cross_artifact_agreement(cfg_for(tmp_path, ART_TOML)) == []


def test_artifacts_fails_when_appendix_lags_behind(tmp_path):
    """The defect: the manuscript was corrected and the appendix was not."""
    write(tmp_path / "manuscript.md", "mechanically checkable categories account for 54.8% ...")
    write(tmp_path / "appendix.md", "mechanically checkable: 55.0% (stale)")
    findings = cross_artifact_agreement(cfg_for(tmp_path, ART_TOML))
    assert [f.severity for f in findings] == ["fail"]
    assert "disagreeing values" in findings[0].detail
    assert "54.8" in findings[0].detail and "55.0" in findings[0].detail


def test_artifacts_fails_when_quantity_vanished(tmp_path):
    write(tmp_path / "manuscript.md", "no numbers here")
    write(tmp_path / "appendix.md", "nor here")
    findings = cross_artifact_agreement(cfg_for(tmp_path, ART_TOML))
    assert findings[0].severity == "fail"
    assert "not found in any declared artifact" in findings[0].detail


def test_artifacts_require_in_all_flags_missing_document(tmp_path):
    """A quantity present in the manuscript and missing from the appendix entirely: not a
    disagreement, but with require_in_all it is still a finding."""
    write(tmp_path / "manuscript.md", "mechanically checkable categories account for 54.8% ...")
    write(tmp_path / "appendix.md", "nothing quantitative")
    strict = ART_TOML.replace(
        'files = ["manuscript.md", "appendix.md"]',
        'files = ["manuscript.md", "appendix.md"]\n    require_in_all = true',
    )
    findings = cross_artifact_agreement(cfg_for(tmp_path, strict))
    assert any("absent from this artifact" in f.detail for f in findings)


def test_artifacts_errors_on_pattern_without_capture_group(tmp_path):
    write(tmp_path / "manuscript.md", "x")
    write(tmp_path / "appendix.md", "x")
    toml = """
        [artifacts]
        files = ["manuscript.md", "appendix.md"]

        [[artifacts.quantity]]
        name = "bad"
        pattern = 'no group here'
    """
    findings = cross_artifact_agreement(cfg_for(tmp_path, toml))
    assert findings[0].severity == "error"
    assert "capture group" in findings[0].detail


# ---------------------------------------------------------------------------------- uploads


UP_TOML = """
    [uploads]
    manifest = "upload-manifest.txt"
    root = "submission"
"""


def manifest_for(tmp_path: Path, files: dict[str, str], listed: list[str] | None = None) -> None:
    lines = []
    for rel, content in files.items():
        write(tmp_path / "submission" / rel, content)
    for rel in (listed if listed is not None else list(files)):
        payload = (tmp_path / "submission" / rel).read_bytes()
        lines.append(f"{hashlib.sha256(payload).hexdigest()}  {rel}")
    write(tmp_path / "upload-manifest.txt", "\n".join(lines) + "\n")


def test_uploads_passes_when_set_matches_manifest(tmp_path):
    manifest_for(tmp_path, {"manuscript.md": "final text\n", "appendix.pdf": "bytes\n"})
    assert upload_set_integrity(cfg_for(tmp_path, UP_TOML)) == []


def test_uploads_fails_on_stale_file(tmp_path):
    """The defect: the verified appendix was replaced by an older copy after verification."""
    manifest_for(tmp_path, {"manuscript.md": "final text\n", "appendix.pdf": "verified\n"})
    (tmp_path / "submission" / "appendix.pdf").write_text("stale\n")
    findings = upload_set_integrity(cfg_for(tmp_path, UP_TOML))
    assert [f.severity for f in findings] == ["fail"]
    assert "differs from the verified version" in findings[0].detail


def test_uploads_fails_on_missing_and_extra_files(tmp_path):
    manifest_for(tmp_path, {"manuscript.md": "text\n"})
    (tmp_path / "submission" / "manuscript.md").unlink()
    write(tmp_path / "submission" / "surprise.docx", "never verified\n")
    details = " ".join(f.detail for f in upload_set_integrity(cfg_for(tmp_path, UP_TOML)))
    assert "not uploaded" in details
    assert "never verified" in details


def test_uploads_errors_when_manifest_absent(tmp_path):
    (tmp_path / "submission").mkdir()
    findings = upload_set_integrity(cfg_for(tmp_path, UP_TOML))
    assert findings[0].severity == "error"


# --------------------------------------------------------------------------------- promises


PROM_TOML = """
    [promises]
    letter = "response.md"
    current = "revision2"
    previous = "revision1"
"""

LETTER = """
    ## Claim 1
    We added a power-limitation subsection, as requested.

    file: manuscript.md
    expect: "Statistical power"
    changed: yes

    ## Claim 2
    The verbatim excerpt has been paraphrased.

    file: appendix.md
    absent: "verbatim quote"
    changed: yes
"""


def test_parse_claims_reads_ids_and_assertions():
    claims = parse_claims(textwrap.dedent(LETTER))
    assert [c.id for c in claims] == ["1", "2"]
    assert claims[0].file == "manuscript.md"
    assert claims[0].expect == ["Statistical power"]
    assert claims[0].changed is True
    assert claims[1].absent == ["verbatim quote"]


def test_promises_passes_when_every_claim_is_kept(tmp_path):
    write(tmp_path / "response.md", LETTER)
    write(tmp_path / "revision1" / "manuscript.md", "old text\n")
    write(tmp_path / "revision2" / "manuscript.md", "Statistical power is limited here.\n")
    write(tmp_path / "revision1" / "appendix.md", 'a verbatim quote appears here\n')
    write(tmp_path / "revision2" / "appendix.md", "a paraphrase appears here\n")
    assert promise_to_file(cfg_for(tmp_path, PROM_TOML)) == []


def test_promises_fails_when_claimed_change_is_absent(tmp_path):
    """The costliest defect in the paper's classification: the letter says it was fixed and
    the submitted file does not contain the fix."""
    write(tmp_path / "response.md", LETTER)
    write(tmp_path / "revision1" / "manuscript.md", "old text\n")
    write(tmp_path / "revision2" / "manuscript.md", "still nothing about power\n")
    write(tmp_path / "revision1" / "appendix.md", 'a verbatim quote appears here\n')
    write(tmp_path / "revision2" / "appendix.md", "a paraphrase appears here\n")
    findings = promise_to_file(cfg_for(tmp_path, PROM_TOML))
    assert [f.severity for f in findings] == ["fail"]
    assert "does not contain" in findings[0].detail


def test_promises_fails_when_removal_did_not_happen(tmp_path):
    """The file was edited, so a diff-based check would be satisfied — but the text the letter
    said was removed is still there. Editing something is not keeping the promise."""
    write(tmp_path / "response.md", LETTER)
    write(tmp_path / "revision1" / "manuscript.md", "old\n")
    write(tmp_path / "revision2" / "manuscript.md", "Statistical power discussed.\n")
    write(tmp_path / "revision1" / "appendix.md", "a verbatim quote appears here\n")
    write(tmp_path / "revision2" / "appendix.md", "a verbatim quote appears here still\n")
    findings = promise_to_file(cfg_for(tmp_path, PROM_TOML))
    assert [f.severity for f in findings] == ["fail"]
    assert "still contains" in findings[0].detail


def test_promises_fails_when_file_was_not_touched_at_all(tmp_path):
    """'changed: yes' with a byte-identical file — the letter claims work that did not happen."""
    write(tmp_path / "response.md", LETTER)
    write(tmp_path / "revision1" / "manuscript.md", "Statistical power discussed.\n")
    write(tmp_path / "revision2" / "manuscript.md", "Statistical power discussed.\n")
    write(tmp_path / "revision1" / "appendix.md", "a paraphrase\n")
    write(tmp_path / "revision2" / "appendix.md", "a paraphrase\n")
    details = " ".join(f.detail for f in promise_to_file(cfg_for(tmp_path, PROM_TOML)))
    assert "byte-identical to the previous round" in details


def test_promises_fails_when_file_not_in_current_round(tmp_path):
    write(tmp_path / "response.md", LETTER)
    (tmp_path / "revision1").mkdir()
    (tmp_path / "revision2").mkdir()
    findings = promise_to_file(cfg_for(tmp_path, PROM_TOML))
    assert all(f.severity == "fail" for f in findings)
    assert "not in the current round" in findings[0].detail


def test_promises_errors_on_claim_without_assertion(tmp_path):
    write(tmp_path / "response.md", "## Claim 7\nWe fixed it.\n\nfile: manuscript.md\n")
    write(tmp_path / "revision1" / "manuscript.md", "x\n")
    write(tmp_path / "revision2" / "manuscript.md", "y\n")
    findings = promise_to_file(cfg_for(tmp_path, PROM_TOML))
    assert findings[0].severity == "error"
    assert "unverifiable claim" in findings[0].detail


def test_promises_errors_when_letter_enumerates_nothing(tmp_path):
    write(tmp_path / "response.md", "We addressed all comments. Thank you.\n")
    (tmp_path / "revision1").mkdir()
    (tmp_path / "revision2").mkdir()
    findings = promise_to_file(cfg_for(tmp_path, PROM_TOML))
    assert findings[0].severity == "error"
    assert "must enumerate claims" in findings[0].detail


# --------------------------------------------------------------------------- config and CLI


def test_config_rejects_a_file_declaring_no_gates(tmp_path):
    write(tmp_path / "gates.toml", "[unrelated]\nkey = 1\n")
    with pytest.raises(ConfigError, match="declares no gates"):
        load(tmp_path / "gates.toml")


def test_config_reports_missing_required_key(tmp_path):
    write(tmp_path / "gates.toml", '[uploads]\nroot = "submission"\n')
    with pytest.raises(ConfigError, match="manifest"):
        load(tmp_path / "gates.toml")


def test_cli_exit_code_0_when_clean(tmp_path, capsys):
    write(tmp_path / "gen.py", "open('out.txt','w').write('ok\\n')")
    write(tmp_path / "out.txt", "ok\n")
    write(tmp_path / "gates.toml", PROV_TOML)
    assert cli.main(["-c", str(tmp_path / "gates.toml")]) == 0
    assert "pass" in capsys.readouterr().out


def test_cli_exit_code_1_on_violation(tmp_path):
    write(tmp_path / "gen.py", "open('out.txt','w').write('ok\\n')")
    write(tmp_path / "out.txt", "tampered\n")
    write(tmp_path / "gates.toml", PROV_TOML)
    assert cli.main(["-c", str(tmp_path / "gates.toml")]) == 1


def test_cli_exit_code_2_when_a_gate_cannot_run(tmp_path):
    """A gate that could not run must not be reported as a gate that passed."""
    write(tmp_path / "gen.py", "raise SystemExit(1)")
    write(tmp_path / "out.txt", "x\n")
    write(tmp_path / "gates.toml", PROV_TOML)
    assert cli.main(["-c", str(tmp_path / "gates.toml")]) == 2


def test_cli_exit_code_2_on_missing_config(tmp_path):
    assert cli.main(["-c", str(tmp_path / "nope.toml")]) == 2


def test_artifacts_warns_when_only_one_witness(tmp_path):
    """Regression: a quantity matched in one file out of several cannot disagree with
    anything, so it passed for the wrong reason. Found by deliberately drifting a real
    manuscript number and watching the gate stay green."""
    write(tmp_path / "manuscript.md", "Mechanically checkable: 54.8% (capital M — pattern misses it)")
    write(tmp_path / "appendix.md", "mechanically checkable: 54.8%")
    findings = cross_artifact_agreement(cfg_for(tmp_path, ART_TOML))
    assert [f.severity for f in findings] == ["warn"]
    assert "not actually being cross-checked" in findings[0].detail


def test_artifacts_no_warning_when_both_witnesses_present(tmp_path):
    write(tmp_path / "manuscript.md", "mechanically checkable: 54.8%")
    write(tmp_path / "appendix.md", "mechanically checkable: 54.8%")
    assert cross_artifact_agreement(cfg_for(tmp_path, ART_TOML)) == []


def test_artifacts_ignores_case_only_differences(tmp_path):
    """"Three" and "three" are the same value. Reporting a case-only difference as drift
    trains people to ignore the gate."""
    toml = """
        [artifacts]
        files = ["a.md", "b.md"]

        [[artifacts.quantity]]
        name = "judgment category count"
        pattern = '(?i)(three|3) categories require judgment'
    """
    write(tmp_path / "a.md", "Three categories require judgment here.")
    write(tmp_path / "b.md", "three categories require judgment there.")
    assert cross_artifact_agreement(cfg_for(tmp_path, toml)) == []


def test_artifacts_still_catches_a_real_word_difference(tmp_path):
    toml = """
        [artifacts]
        files = ["a.md", "b.md"]

        [[artifacts.quantity]]
        name = "judgment category count"
        pattern = '(?i)(three|four) categories require judgment'
    """
    write(tmp_path / "a.md", "Three categories require judgment here.")
    write(tmp_path / "b.md", "Four categories require judgment there.")
    findings = cross_artifact_agreement(cfg_for(tmp_path, toml))
    assert [f.severity for f in findings] == ["fail"]


def test_artifacts_supports_alternation_patterns(tmp_path):
    """A quantity phrased differently in two documents needs an alternation pattern, where
    only one branch's group participates per match. The other group is None, not a crash."""
    toml = """
        [artifacts]
        files = ["prose.md", "generated.md"]

        [[artifacts.quantity]]
        name = "category count"
        pattern = 'mechanical: (5) categories|, (5) are mechanically checkable'
    """
    write(tmp_path / "prose.md", "Of the 10 categories, 5 are mechanically checkable here.")
    write(tmp_path / "generated.md", "- mechanical: 5 categories, weight 20")
    assert cross_artifact_agreement(cfg_for(tmp_path, toml)) == []


def test_a_crashed_gate_never_reads_as_a_passed_gate(tmp_path, monkeypatch):
    """The failure this whole tool exists to prevent, applied to itself: an unhandled
    exception in a gate must surface as an error and a non-zero exit, never as success."""
    import research_gates.cli as cli_mod

    def explode(_cfg):
        raise RuntimeError("boom")

    monkeypatch.setitem(cli_mod.GATES, "provenance", explode)
    write(tmp_path / "gen.py", "open('out.txt','w').write('ok\\n')")
    write(tmp_path / "out.txt", "ok\n")
    write(tmp_path / "gates.toml", PROV_TOML)
    code = cli_mod.main(["-c", str(tmp_path / "gates.toml")])
    assert code == 2
