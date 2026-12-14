"""The command that the types of the dashboard are generated from."""

import json
import os
import subprocess
import sys
from pathlib import Path


def test_the_api_description_needs_no_settings(tmp_path: Path) -> None:
    environment = {
        name: value for name, value in os.environ.items() if not name.startswith("SUPPORTOPS_")
    }
    finished = subprocess.run(
        [sys.executable, "-m", "support_ops", "openapi"],
        cwd=tmp_path,
        env=environment,
        capture_output=True,
        check=True,
    )
    assert "/v1/approvals/{approval_id}/decision" in json.loads(finished.stdout)["paths"]
