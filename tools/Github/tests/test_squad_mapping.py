# --------------------------------------------------------------------------------------------
# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See License.txt in the project root for license information.
# --------------------------------------------------------------------------------------------

import json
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


@pytest.mark.skipif(PWSH is None, reason="PowerShell 7 (pwsh) is required")
@pytest.mark.parametrize("name, push_status, branch", [
    ("squad-mapping", 0, "sync_squad_mapping_123"),
    ("squad-mapping", 1, "sync_squad_mapping_123"),
    ("alias", 0, "sync_alias_123"),
])
def test_pipeline_opens_pr_only_for_the_pushed_branch(tmp_path, name, push_status, branch):
    commit, publish = load_pipeline(name)["jobs"][0]["steps"][-2:]
    assert commit["condition"] == publish["condition"] == "and(succeeded(), eq(variables['ChangesDetected'], 'true'))"
    scripts = {
        "commit": commit["pwsh"].replace("$(GithubToken)", "offline"),
        "publish": publish.get("pwsh") or publish["inputs"]["Inline"],
        "status": push_status,
    }
    scripts["publish"] = scripts["publish"].replace("$(GithubToken)", "offline")
    result = subprocess.run(
        [PWSH, "-NoLogo", "-NoProfile", "-NonInteractive", "-Command", r"""
            $ErrorActionPreference = 'Stop'
            $data = [Console]::In.ReadToEnd() | ConvertFrom-Json
            $env:Build_BuildId = '123'
            $calls = @{}
            function Get-AzKeyVaultSecret {
                @{ SecretValue = ConvertTo-SecureString 'offline' -AsPlainText -Force }
            }
            function git {
                if ($args[0] -eq 'checkout') { $calls.branch = $args[-1] }
                if ($args[0] -eq 'add') { $calls.path = $args[-1] }
                if ($args -contains 'push') {
                    $calls.pushed = $args[$args.IndexOf('push') + 2]
                    $global:LASTEXITCODE = $data.status
                }
            }
            function Invoke-WebRequest {
                param($Method, $Body)
                $calls.method = $Method
                $calls.pr = $Body | ConvertFrom-Json
            }
            & ([scriptblock]::Create($data.commit))
            try { & ([scriptblock]::Create($data.publish)) }
            catch { $calls.error = $_.Exception.Message }
            $calls | ConvertTo-Json -Compress
        """],
        cwd=tmp_path,
        input=json.dumps(scripts),
        capture_output=True, encoding="utf-8", timeout=30, check=True,
    )
    calls = json.loads(result.stdout)
    if name == "squad-mapping":
        assert calls["path"] == ".github/policies/resourceManagement.yml"
    assert calls["branch"] == calls["pushed"] == branch
    if push_status:
        assert "error" in calls and "pr" not in calls
    else:
        assert calls["method"] == "POST"
        assert calls["pr"]["head"] == "azclibot:" + calls["pushed"]
        assert calls["pr"]["base"] == "dev"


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


def test_inserts_each_new_squad_once(tmp_path, policy):
    rules = yaml.safe_load(POLICY)
    rules[0]["then"] = rules[0]["then"][:2] + [{"requestReview": {"reviewer": "owner"}}]
    rules[1]["if"].append({"hasLabel": {"label": "Compute - VM"}})
    policy.write_text(yaml.safe_dump(rules, sort_keys=False), encoding="utf-8")

    rows = "| Compute | act-identity-squad |\n| Compute - VM | Azure/act-observability-squad |"
    result = synchronize(tmp_path, rows)
    assert result.returncode == 0, result.stderr
    updated = policy.read_bytes()
    split = yaml.safe_load(updated)
    labels = [action["addLabel"]["label"] for action in split[0]["then"] if "addLabel" in action]
    assert labels == ["Compute", "Compute - VM", "act-identity-squad", "act-observability-squad"]
    reviewers = [action["requestReview"]["reviewer"] for action in split[0]["then"] if "requestReview" in action]
    assert reviewers == ["owner", "Azure/act-identity-squad", "Azure/act-observability-squad"]
    mentionees = split[1]["then"][0]["mentionUsers"]["mentionees"]
    assert mentionees == ["owner", "Azure/act-identity-squad", "Azure/act-observability-squad"]

    result = synchronize(tmp_path, rows)
    assert result.returncode == 0, result.stderr
    assert policy.read_bytes() == updated


def test_partial_mapping_keeps_squads_of_unmapped_services(tmp_path, policy):
    rules = yaml.safe_load(POLICY)
    rules[0]["then"][2:2] = [{"addLabel": {"label": "Network"}}]
    rules[0]["then"] += [
        {"addLabel": {"label": "act-observability-squad"}},
        {"addLabel": {"label": "act-platform-engineering-squad"}},
        {"requestReview": {"reviewer": "Azure/act-observability-squad"}},
        {"requestReview": {"reviewer": "Azure/act-platform-engineering-squad"}},
    ]
    policy.write_text(yaml.safe_dump(rules, sort_keys=False), encoding="utf-8")
    original = policy.read_bytes()

    rows = "| Compute | act-identity-squad |\n| Compute - VM | act-identity-squad |"
    for _ in range(2):
        result = synchronize(tmp_path, rows)
        assert result.returncode == 0, result.stderr
        assert policy.read_bytes() == original
