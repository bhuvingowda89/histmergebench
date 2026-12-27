"""Read-only five-domain approval gate, before any final file or seed use."""

import json
from pathlib import Path
import re
import sys

from histmergebench.campaign import TT_IDS, authorize_execution
from histmergebench.model import ValidationError
from scripts.phase4fh import ART, ROOT, validate

SCOPES = {"primary": TT_IDS, "synthetic": ("synthetic_factorial",),
          "temporal": ("temporal_migration",), "resource": ("resource_campaign",),
          "secondary": ("secondary_local",)}


def preflight(run_id, approval_dir, output_root):
    if not re.fullmatch(r"[A-Za-z0-9:_-]+", run_id):
        raise ValidationError("unsafe run ID")
    for path in (approval_dir, output_root):
        if not path.is_absolute() or path.is_symlink() or path.resolve() != path:
            raise ValidationError("approval/output root must be canonical absolute paths")
    validated = validate(freeze=True)
    freeze_sha = (ART / "FREEZE_MANIFEST.sha256").read_text().strip()
    for domain, scope in SCOPES.items():
        authorize_execution(ROOT, ART / "FREEZE_MANIFEST.json", freeze_sha,
                            approval_dir / (domain + ".json"), scope, run_id)
    return {"schema": "phase5.preflight.v1", "run_id": run_id, "freeze_sha256": freeze_sha,
            "plan_cases": validated["validated_cases"], "approved_domains": list(SCOPES)}


if __name__ == "__main__":
    if len(sys.argv) != 4:
        raise SystemExit("Usage: preflight_phase5.py RUN_ID APPROVAL_DIR OUTPUT_ROOT")
    print(json.dumps(preflight(sys.argv[1], Path(sys.argv[2]), Path(sys.argv[3])), sort_keys=True))
