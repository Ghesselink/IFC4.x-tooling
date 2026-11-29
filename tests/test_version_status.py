import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

CODE_DIR = Path(__file__).resolve().parents[1]
VERSION = {
    "version": [4, 4, 0, 0],
    "@status-options": {"PREVIEW": "preview", "DEVELOPMENT": "draft", "OFFICIAL": "official"},
    "status": "DEVELOPMENT",
}


def read_version(tmp_path, **env):
    (tmp_path / "version.json").write_text(json.dumps(VERSION))
    process = subprocess.run(
        [sys.executable, "-c", "import version; print(version.status, version.status_number, version.schema_name)"],
        cwd=CODE_DIR, env={**os.environ, "REPO_DIR": str(tmp_path), "VERSION_STATUS": "", **env},
        text=True, capture_output=True,
    )
    return process.returncode, process.stdout.strip(), process.stderr


@pytest.mark.parametrize("override, expected", [
    ("", "DEVELOPMENT 1 IFC4X4_DEV_"),
    ("PREVIEW", "PREVIEW 0 IFC4X4_PREVIEW_"),
])
def test_status_comes_from_version_json_unless_overridden(tmp_path, override, expected):
    code, out, err = read_version(tmp_path, VERSION_STATUS=override)
    assert code == 0, err
    assert out.startswith(expected)


def test_unknown_status_is_refused(tmp_path):
    code, _, err = read_version(tmp_path, VERSION_STATUS="BETA")
    assert code != 0
    assert "Status 'BETA' is not one of PREVIEW, DEVELOPMENT, OFFICIAL" in err
