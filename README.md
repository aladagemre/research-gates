# research-gates

Executable exit gates for research artifacts. Four invariants, each a check that **blocks**
rather than a checklist item that asks:

| Gate | Invariant |
|---|---|
| `provenance` | Every reported number is regenerable from a stored result rather than transcribed. |
| `artifacts` | Main text, tables, and appendices report identical values for the same quantity. |
| `uploads` | The files submitted are the files that passed verification. |
| `promises` | Every change a response letter claims is present in the submitted file. |

Automated checking in scholarly publishing is established practice — statistical
recomputation, reporting-guideline completion, publisher-side screening. All of it inspects a
single document at a single moment. The last two gates above operate across *artifacts* and
across *revision rounds*, which is where the checking stops today.

This is the reference implementation for the Viewpoint *"Mechanical Integrity Gates for
AI-Assisted Research: From the Manuscript Snapshot to the Revision Round"*. It is small on
purpose: the argument is that these checks are cheap, and a large implementation would
undercut it.

## Install

```bash
pip install research-gates          # or: uv tool install research-gates
```

No dependencies beyond the standard library. Python 3.11+.

## Use

Declare the gates your project needs in `gates.toml`, then run them — in CI, in a `make`
target, or in a pre-submission hook.

```bash
research-gates                  # every declared gate
research-gates provenance       # one gate
research-gates -c paper/gates.toml
```

Exit codes are the contract:

| Code | Meaning |
|---|---|
| `0` | every requested gate ran and found nothing |
| `1` | at least one invariant is violated |
| `2` | at least one gate **could not run** |

`2` outranks `1` deliberately. "The check did not run" must never share an exit code with
"the check passed" — that equivalence is how gates quietly stop gating.

## Configuration

```toml
# Every reported number regenerates from a stored result.
[provenance]
generators = [
  { command = "make paper-tables",  outputs = ["analysis/table1.md", "analysis/shares.md"] },
  { command = "make paper-figures", outputs = ["analysis/figure1-labels.txt"] },
]

# The same quantity reads identically in every document.
[artifacts]
files = ["manuscript.md", "appendix.md", "response.md"]
require_in_all = false          # true: flag documents where the quantity is missing entirely

[[artifacts.quantity]]
name = "mechanical share"
pattern = 'mechanically checkable[^0-9]{0,40}([0-9]+\.[0-9])%'

# The uploaded set is the verified set. Manifest is `sha256sum` output.
[uploads]
manifest = "upload-manifest.txt"
root = "submission"

# Every claim in the response letter is present in the submitted file.
[promises]
letter = "response.md"
current = "revisions/revision2"
previous = "revisions/revision1"
```

Generate the upload manifest with the tool everyone already has:

```bash
cd submission && find . -type f | sort | xargs sha256sum > ../upload-manifest.txt
```

### Making a response letter checkable

The letter keeps its prose for the editor. Each claim additionally carries a small block of
assertions, so the claim is *addressable*:

```markdown
## Claim 3
We have added a subsection on statistical power, as the reviewer requested.

file: manuscript.md
expect: "Statistical power"
changed: yes
```

| Field | Assertion |
|---|---|
| `file:` | which file in the current round the claim is about |
| `expect:` | text that must now be present (repeatable) |
| `absent:` | text that must no longer be present (repeatable) |
| `changed:` | the file must differ from the previous round |

A claim with a `file:` but no assertion is reported as an **error**, not a pass: an
unverifiable claim is indistinguishable from an unkept one.

## Worked example

`example/` is a small tree where provenance passes and the other three gates each carry the
exact defect they exist to catch:

```console
$ research-gates -c example/gates.toml
research-gates 0.1.0 — example/gates.toml
  pass  number provenance
  FAIL  cross-artifact agreement
          [fail] mechanical share
                  disagreeing values across artifacts: ['54.8', '55.0'] (appendix.md=['55.0']; manuscript.md=['54.8'])
  FAIL  upload-set integrity
          [fail] appendix.md
                  content differs from the verified version (manifest 066b5feec368…, uploaded 17c5cbad17f7…)
  FAIL  promise-to-file correspondence
          [fail] claim 1 → manuscript.md
                  letter claims this change, but the file does not contain: 'Statistical power'
          [fail] claim 1 → manuscript.md
                  letter claims this file changed, but it is byte-identical to the previous round

4 gate(s) run — 4 invariant violation(s), 0 gate error(s)
$ echo $?
1
```

The three defects: the appendix reports a stale value the manuscript no longer reports; the
uploaded appendix was replaced after the manifest was written; and the response letter claims a
change to a file that was never touched.

## What this does not do

The gate checks that the assertion holds. It does not judge whether the prose answers the
reviewer — that is the editor's job, and no gate replaces it. Three concern categories in the
paper's classification admit no artifact-level check at all: whether conclusions exceed what
the design supports, whether a construct measures what its name claims, and whether corpus
selection and confounds are justified. Two more are detectable but not remediable by machine:
re-identification risk, and the reading of a non-significant result as evidence of equivalence.
Those need a reader who understands the substance. The value of drawing the line is knowing
which side of it you are on.

## Development

```bash
uv run --with pytest python -m pytest      # 33 tests
```

Every gate is tested twice: once on a compliant tree, once on the exact defect it exists to
catch. A gate with only a happy-path test is a gate nobody knows fires.

## Citing

If you use this, please cite the Viewpoint rather than the repository; the citation will be
added here on publication.

## License

MIT.
