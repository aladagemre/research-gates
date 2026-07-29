"""research-gates — executable exit gates for research artifacts.

Four invariants, each a check that blocks rather than a checklist item that asks:

    number provenance              every reported number regenerates from a stored result
    cross-artifact agreement       every document reports the same value for the same quantity
    upload-set integrity           the files submitted are the files that passed verification
    promise-to-file correspondence every change a response letter claims is in the submitted file

Reference implementation for the Viewpoint "Mechanical Integrity Gates for AI-Assisted
Research: From the Manuscript Snapshot to the Revision Round".
"""

__version__ = "0.1.0"

from .checks import (  # noqa: F401
    Finding,
    cross_artifact_agreement,
    number_provenance,
    promise_to_file,
    upload_set_integrity,
)
from .config import Config, ConfigError, load  # noqa: F401
