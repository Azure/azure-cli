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
ROOT = Path(__file__).resolve().parents[3]
SCRIPT = ROOT / "tools" / "Github" / "ParseSquadMappingList.ps1"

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


def load_pipeline(name):
    return yaml.safe_load((ROOT / ".azure-pipelines" / f"sync-{name}.yml").read_bytes())


@pytest.mark.parametrize("name, script, cron", [
    ("squad-mapping", "ParseSquadMappingList.ps1", "20 16 * * 0"),
    ("alias", "ParseServiceContactsList.ps1", "50 15 * * 0"),
])
def test_sync_pipeline_keeps_schedule_and_reads_job_input_in_powershell_74(name, script, cron):
    pipeline = load_pipeline(name)
    schedule, = pipeline["schedules"]
    assert schedule["cron"] == cron
    assert schedule["branches"]["include"] == ["dev"]

    steps = pipeline["jobs"][0]["steps"]
    install, sync = (step for step in steps if "dotnet tool " in step.get("pwsh", ""))
    assert "dotnet tool install powershell --version 7.4.*" in install["pwsh"].splitlines()
    assert sync["env"]["SYSTEM_ACCESSTOKEN"] == "$(System.AccessToken)"
    command, = (line for line in sync["pwsh"].splitlines() if line.startswith("dotnet tool run pwsh "))
    assert command.endswith(f"-Command '& ./tools/Github/{script} -AccessToken $env:SYSTEM_ACCESSTOKEN'")

    azure, = (step for step in steps if step.get("task") == "AzurePowerShell@5")
    assert azure["inputs"]["azureSubscription"] == "$(AZURE_SDK_INFRA_SUB_CONNECTED_SERVICE)"


def test_squad_pipeline_publishes_only_changed_policy_to_dev():
    commit, publish = load_pipeline("squad-mapping")["jobs"][0]["steps"][-2:]
    assert commit["condition"] == publish["condition"] == "and(succeeded(), eq(variables['ChangesDetected'], 'true'))"
    branch = "sync_squad_mapping_$env:Build_BuildId"
    assert f'git checkout -b "{branch}"' in commit["pwsh"]
    assert "git add -- .github/policies/resourceManagement.yml &&" in commit["pwsh"]
    inline = publish["inputs"]["Inline"]
    assert f'$branch = "{branch}"' in inline
    assert 'head = "azclibot:$branch"' in inline
    assert "base = 'dev'" in inline


def test_alias_pipeline_keeps_publish_branch_and_pr_target():
    push, pr = load_pipeline("alias")["jobs"][0]["steps"][-2:]
    branch = "sync_alias_$env:Build_BuildId"
    assert f'git checkout -b "{branch}"' in push["pwsh"]
    assert f'git push azclibot "{branch}" --force' in push["pwsh"]
    assert f'$HeadBranch = "azclibot:{branch}"' in pr["pwsh"]
    assert '$BaseBranch = "dev"' in pr["pwsh"]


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
    if PWSH is None:
        pytest.skip("PowerShell 7 (pwsh) is required")
    tools = tmp_path / "tools" / "Github"
    tools.mkdir(parents=True)
    shutil.copyfile(SCRIPT, tools / SCRIPT.name)
    path = tmp_path / ".github" / "policies" / "resourceManagement.yml"
    path.parent.mkdir(parents=True)
    path.write_bytes(POLICY.encode())
    return path


@pytest.mark.parametrize("row", [
    "| Compute - VM | OtherOrg/act-observability-squad |",
    "| Compute | act-observability-squad | extra |",
    "| | act-observability-squad |",
    "| Compute - VM | |",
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
            "| Compute | Azure/act-observability-squad |\n"
            "| Compute - VM | Azure/act-observability-squad |")
    result = synchronize(tmp_path, rows)
    assert result.returncode == 0, result.stderr
    updated = policy.read_bytes()
    expected = POLICY.replace("label: act-identity-squad", 'label: "act-observability-squad"')
    expected = expected.replace("Azure/act-identity-squad", '"Azure/act-observability-squad"')
    assert updated == expected.encode()
    assert yaml.safe_load(updated) == yaml.safe_load(POLICY.replace("act-identity-squad", "act-observability-squad"))

    result = synchronize(tmp_path, rows)
    assert result.returncode == 0, result.stderr
    assert policy.read_bytes() == updated
