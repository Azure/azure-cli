# --------------------------------------------------------------------------------------------
# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See License.txt in the project root for license information.
# --------------------------------------------------------------------------------------------

from pathlib import Path
import shutil
import subprocess

import pytest
import yaml


PWSH = shutil.which("pwsh")
SCRIPT = Path(__file__).resolve().parents[1] / "ParseSquadMappingList.ps1"
pytestmark = pytest.mark.skipif(PWSH is None, reason="PowerShell 7 (pwsh) is required")

POLICY = """\
- if:
  - payloadType: Pull_Request
  then:
  - addLabel:
      label: Compute
  - addLabel:
      label: Compute - VM
  - addLabel:
      label: act-identity-squad
  - requestReview:
      reviewer: Azure/act-identity-squad
  description: Compute pull requests
- if:
  - hasLabel:
      label: Compute
  then:
  - mentionUsers:
      mentionees:
      - owner
      - Azure/act-identity-squad
  description: Compute issues
"""


def synchronize(root, rows):
    return subprocess.run(
        [PWSH, "-NoLogo", "-NoProfile", "-NonInteractive", "-Command", r"""
            $ErrorActionPreference = 'Stop'
            $wiki = [Console]::In.ReadToEnd()
            function Invoke-RestMethod { @{ content = $wiki } }
            & .\tools\Github\ParseSquadMappingList.ps1 -AccessToken offline
        """],
        cwd=root,
        input="| Label | Squad Label |\n| --- | --- |\n" + rows,
        capture_output=True,
        encoding="utf-8",
        timeout=30,
        check=False,
    )


@pytest.fixture
def policy(tmp_path):
    tools = tmp_path / "tools" / "Github"
    tools.mkdir(parents=True)
    shutil.copyfile(SCRIPT, tools / SCRIPT.name)
    path = tmp_path / ".github" / "policies" / "resourceManagement.yml"
    path.parent.mkdir(parents=True)
    path.write_bytes(POLICY.encode())
    return path


@pytest.mark.parametrize("row", [
    "| Compute | OtherOrg/act-observability-squad |",
    "| Compute | act-observability-squad | extra |",
    "| | act-observability-squad |",
    "| Compute | |",
    "| compute | act-identity-squad |",
])
def test_rejects_bad_or_conflicting_rows_before_writing(tmp_path, policy, row):
    result = synchronize(tmp_path, "| Compute | act-observability-squad |\n" + row)
    assert result.returncode != 0
    assert "row 2" in result.stderr
    assert policy.read_bytes() == POLICY.encode()


def test_normalizes_equivalent_mapping_and_updates_only_squad_values(tmp_path, policy):
    rows = ("| Compute | act-observability-squad |\n"
            "| Compute | act-observability-squad |\n"
            "| Compute - VM | Azure/act-observability-squad |")
    result = synchronize(tmp_path, rows)
    assert result.returncode == 0, result.stderr
    updated = policy.read_bytes()
    assert yaml.safe_load(updated) == yaml.safe_load(POLICY.replace("act-identity-squad", "act-observability-squad"))

    result = synchronize(tmp_path, rows)
    assert result.returncode == 0, result.stderr
    assert policy.read_bytes() == updated
