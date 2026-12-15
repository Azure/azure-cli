# ----------------------------------------------------------------------------------
#
# Copyright Microsoft Corporation
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
# http://www.apache.org/licenses/LICENSE-2.0
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.
# ----------------------------------------------------------------------------------

<#
.SYNOPSIS
    Sync ADO Wiki Squad Mapping to resourceManagement.yml by adding squad labels
    wherever a mapped label is added.
#>
param(
    [Parameter(Mandatory = $true)]
    [string] $AccessToken
)

function GetIndentLength {
    [CmdletBinding()]
    param(
        [string] $Line
    )

    return ([regex]::Match($Line, '^\s*').Value).Length
}

function TryParseLabelValue {
    [CmdletBinding()]
    param(
        [string] $Line
    )

    if ($Line -match '^\s*label:\s*(.+)\s*$') {
        $value = $Matches[1].Trim()
        if (($value.StartsWith('"') -and $value.EndsWith('"')) -or ($value.StartsWith("'") -and $value.EndsWith("'"))) {
            $value = $value.Substring(1, $value.Length - 2)
        }
        return $value
    }

    return $null
}

function NormalizeMentioneeValue {
    [CmdletBinding()]
    param(
        [string] $Mentionee
    )

    if ([string]::IsNullOrWhiteSpace($Mentionee)) {
        return $Mentionee
    }

    if ($Mentionee -match '^[^/]+/[^/]+$') {
        return $Mentionee
    }

    if ($Mentionee -match '^act-[a-z0-9-]+-squad$') {
        return "Azure/$Mentionee"
    }

    return $Mentionee
}

function GetSquadMappingFromWiki {
    [CmdletBinding()]
    param(
        [string] $AccessToken
    )

    $username = ""
    $password = $AccessToken
    $pair = "{0}:{1}" -f ($username, $password)
    $bytes = [System.Text.Encoding]::ASCII.GetBytes($pair)
    $token = [System.Convert]::ToBase64String($bytes)
    $headers = @{ Authorization = "Basic {0}" -f ($token) }

    $response = Invoke-RestMethod 'https://dev.azure.com/azclitools/internal/_apis/wiki/wikis/internal.wiki/pages?path=/Squad%20Mapping&includeContent=true' -Headers $headers -ErrorAction Stop
    $rows = ($response.content -split '\r?\n') | Where-Object { $_ -like '|*' } | Select-Object -Skip 2

    $mapping = @{}
    $rowNumber = 0
    foreach ($row in $rows) {
        $rowNumber++
        if ($row -notmatch '^\|([^|]+)\|([^|]+)\|?[ \t]*$') {
            throw "Expected two cells in Squad Mapping data row $rowNumber."
        }

        $label = $Matches[1].Trim()
        $squad = $Matches[2].Trim()
        if ($label -cnotmatch '^[A-Za-z0-9][A-Za-z0-9 .&()/_-]*$' -or !(IsSquadValue -Value $squad)) {
            throw "Invalid service label or squad in Squad Mapping data row $rowNumber."
        }

        $squad = ToSquadLabel -Squad $squad
        if ($mapping.ContainsKey($label) -and $mapping[$label] -ne $squad) {
            throw "Conflicting squad for the same service in Squad Mapping data row $rowNumber."
        }
        $mapping[$label] = $squad
    }

    return $mapping
}

function EnsureSquadLabelsInActions {
    [CmdletBinding()]
    param(
        [object] $ActionList,
        [hashtable] $LabelToSquad
    )

    if ($null -eq $ActionList -or $ActionList -is [string]) {
        return $ActionList
    }

    $isSingleAction = $ActionList -is [System.Collections.IDictionary] -or $ActionList -is [PSCustomObject]
    $list = [System.Collections.Generic.List[object]]::new()
    if ($isSingleAction) {
        $list.Add($ActionList)
    } else {
        foreach ($action in $ActionList) {
            $list.Add($action)
        }
    }

    $labelsPresent = @{}
    foreach ($action in $list) {
        if ($null -eq $action) {
            continue
        }

        $label = $null
        if ($action -is [System.Collections.IDictionary]) {
            if ($action.Contains("addLabel")) {
                $labelNode = $action["addLabel"]
                if ($labelNode -is [System.Collections.IDictionary]) {
                    $label = $labelNode["label"]
                } else {
                    $label = $labelNode.label
                }
            }
        } elseif ($action.PSObject.Properties.Name -contains "addLabel") {
            $label = $action.addLabel.label
        }

        if (![string]::IsNullOrWhiteSpace($label)) {
            $labelsPresent[$label] = $true
        }
    }

    $labelsToCheck = @($labelsPresent.Keys)
    $didAdd = $false
    foreach ($label in $labelsToCheck) {
        if ($LabelToSquad.ContainsKey($label)) {
            $squadLabel = $LabelToSquad[$label]
            if (-not $labelsPresent.ContainsKey($squadLabel)) {
                $list.Add([PSCustomObject]@{ addLabel = [PSCustomObject]@{ label = $squadLabel } })
                $labelsPresent[$squadLabel] = $true
                $didAdd = $true
            }
        }
    }

    if (-not $didAdd) {
        return $ActionList
    }

    return $list.ToArray()
}

function UpdateNode {
    [CmdletBinding()]
    param(
        [object] $Node,
        [hashtable] $LabelToSquad
    )

    if ($null -eq $Node) {
        return
    }

    if ($Node -is [System.Collections.IDictionary]) {
        foreach ($entry in $Node.GetEnumerator()) {
            $name = $entry.Key
            $value = $entry.Value

            if ($name -in @('then', 'actions')) {
                $Node[$name] = EnsureSquadLabelsInActions -ActionList $value -LabelToSquad $LabelToSquad
            }

            UpdateNode -Node $value -LabelToSquad $LabelToSquad
        }
        return
    }

    if ($Node -is [PSCustomObject]) {
        foreach ($property in $Node.PSObject.Properties) {
            $name = $property.Name
            $value = $property.Value

            if ($name -in @('then', 'actions')) {
                $Node.$name = EnsureSquadLabelsInActions -ActionList $value -LabelToSquad $LabelToSquad
            }

            UpdateNode -Node $value -LabelToSquad $LabelToSquad
        }
        return
    }

    if ($Node -is [System.Collections.IEnumerable] -and -not ($Node -is [string])) {
        foreach ($item in $Node) {
            UpdateNode -Node $item -LabelToSquad $LabelToSquad
        }
    }
}

function GetLabelsFromConditions {
    [CmdletBinding()]
    param([string[]] $Lines, [int] $ThenLineIndex, [int] $BaseIndentLength)
    $labels = [System.Collections.Generic.List[string]]::new()
    $ifLineIndex = -1
    for ($p = $ThenLineIndex - 1; $p -ge 0; $p--) {
        $lineAtP = $Lines[$p]
        $indentAtP = GetIndentLength -Line $lineAtP
        if ($lineAtP -match '^\s*-\s+if:\s*$' -and $indentAtP -le $BaseIndentLength) { $ifLineIndex = $p; break }
        if ($indentAtP -lt $BaseIndentLength - 2) { break }
    }
    if ($ifLineIndex -lt 0) { return $labels }
    for ($q = $ifLineIndex + 1; $q -lt $ThenLineIndex; $q++) {
        $candidate = TryParseLabelValue -Line $Lines[$q]
        if ($null -ne $candidate -and -not [string]::IsNullOrWhiteSpace($candidate)) {
            if (-not $labels.Contains($candidate)) { $labels.Add($candidate) }
        }
    }
    return $labels
}

function IsSquadValue {
    [CmdletBinding()]
    param(
        [string] $Value
    )

    if ([string]::IsNullOrWhiteSpace($Value)) {
        return $false
    }

    return $Value.Trim() -match '^(Azure/)?act-[a-z0-9-]+-squad$'
}

function ToSquadLabel {
    [CmdletBinding()]
    param(
        [string] $Squad
    )

    if ($Squad -match '^Azure/(act-[a-z0-9-]+-squad)$') {
        return $Matches[1]
    }

    return $Squad
}

function FormatSquadYamlLine {
    param([string] $Prefix, [string] $Value, [string] $ExistingLine)

    if ($ExistingLine -ceq ($Prefix + $Value)) {
        return $ExistingLine
    }

    # JSON strings are valid YAML scalars. Encode only changed values to preserve the rest of the policy.
    return $Prefix + (ConvertTo-Json -InputObject $Value -Compress)
}

function NormalizeSquadTeamForms {
    [CmdletBinding()]
    param(
        [string[]] $Lines
    )

    $result = [string[]]::new($Lines.Length)
    for ($i = 0; $i -lt $Lines.Length; $i++) {
        $line = $Lines[$i]

        if ($line -match '^(\s*)reviewer:\s*(act-[a-z0-9-]+-squad)\s*$') {
            $line = "$($Matches[1])reviewer: Azure/$($Matches[2])"
        }
        elseif ($line -match '^(\s*)-\s+(act-[a-z0-9-]+-squad)\s*$') {
            $line = "$($Matches[1])- Azure/$($Matches[2])"
        }

        $result[$i] = $line
    }

    return $result
}

function AddSquadLabelsToYaml {
    [CmdletBinding()]
    param(
        [string[]] $Lines,
        [hashtable] $LabelToSquad
    )

    $work = [System.Collections.Generic.List[string]]::new()
    $work.AddRange($Lines)

    $edits = [System.Collections.Generic.List[object]]::new()

    for ($i = 0; $i -lt $work.Count; $i++) {
        $line = $work[$i]
        if ($line -notmatch '^(\s*)(then|actions):\s*$') {
            continue
        }
        $baseIndentLength = $Matches[1].Length

        $j = $i + 1
        while ($j -lt $work.Count -and $work[$j].Trim().Length -eq 0) {
            $j++
        }
        if ($j -ge $work.Count) {
            continue
        }

        $listLine = $work[$j]
        $listIndentLength = GetIndentLength -Line $listLine
        if ($listIndentLength -lt $baseIndentLength -or -not ($listLine -match '^\s*-\s+')) {
            continue
        }

        $k = $j
        while ($k -lt $work.Count) {
            $lineAtK = $work[$k]
            if ($lineAtK.Trim().Length -ne 0 -and (GetIndentLength -Line $lineAtK) -lt $baseIndentLength) {
                break
            }
            # Also break if we hit a `description:` at the same level as `then:`
            if ($lineAtK -match '^\s*description:' -and (GetIndentLength -Line $lineAtK) -eq $baseIndentLength) {
                break
            }
            $k++
        }

        $componentLabels = [System.Collections.Generic.List[string]]::new()
        $actionHeaders = @{}
        $addLabelSquadLines = [System.Collections.Generic.List[int]]::new()
        $lastAddLabelLine = -1
        $reviewerSquadLines = [System.Collections.Generic.List[int]]::new()
        $lastReviewerLine = -1
        $mentioneeSquadLines = [System.Collections.Generic.List[int]]::new()
        $lastMentionLine = -1
        $mentionItemIndent = -1
        $hasMentionees = $false

        for ($b = $j; $b -lt $k; $b++) {
            $lineAtB = $work[$b]
            $indentAtB = GetIndentLength -Line $lineAtB

            if ($lineAtB -match '^\s*-\s+addLabel:\s*$' -and $indentAtB -eq $listIndentLength) {
                for ($c = $b + 1; $c -lt $k; $c++) {
                    $lineAtC = $work[$c]
                    if ($lineAtC -match '^\s*-\s+' -and (GetIndentLength -Line $lineAtC) -eq $listIndentLength) {
                        break
                    }
                    $labelValue = TryParseLabelValue -Line $lineAtC
                    if ($null -ne $labelValue) {
                        $lastAddLabelLine = $c
                        if (IsSquadValue -Value $labelValue) {
                            $addLabelSquadLines.Add($c)
                            $actionHeaders[$c] = $b
                        } elseif (-not [string]::IsNullOrWhiteSpace($labelValue) -and -not $componentLabels.Contains($labelValue)) {
                            $componentLabels.Add($labelValue)
                        }
                        break
                    }
                }
                continue
            }

            if ($lineAtB -match '^\s*-\s+requestReview:\s*$' -and $indentAtB -eq $listIndentLength) {
                for ($c = $b + 1; $c -lt $k; $c++) {
                    $lineAtC = $work[$c]
                    if ($lineAtC -match '^\s*-\s+' -and (GetIndentLength -Line $lineAtC) -eq $listIndentLength) {
                        break
                    }
                    if ($lineAtC -match '^\s*reviewer:\s*(.+?)\s*$') {
                        $reviewerValue = $Matches[1].Trim()
                        if (($reviewerValue.StartsWith("'") -and $reviewerValue.EndsWith("'")) -or ($reviewerValue.StartsWith('"') -and $reviewerValue.EndsWith('"'))) {
                            $reviewerValue = $reviewerValue.Substring(1, $reviewerValue.Length - 2).Trim()
                        }
                        $lastReviewerLine = $c
                        if (IsSquadValue -Value $reviewerValue) {
                            $reviewerSquadLines.Add($c)
                            $actionHeaders[$c] = $b
                        }
                        break
                    }
                }
                continue
            }

            if ($lineAtB -match '^\s*-\s+mentionUsers:\s*$' -and $indentAtB -eq $listIndentLength) {
                $hasMentionees = $true
                for ($c = $b + 1; $c -lt $k; $c++) {
                    $lineAtC = $work[$c]
                    $indentAtC = GetIndentLength -Line $lineAtC
                    if ($lineAtC.Trim().Length -ne 0 -and $indentAtC -le $listIndentLength -and $lineAtC -match '^\s*-\s+') {
                        break
                    }
                    if ($lineAtC -match '^\s*-\s+(\S+)\s*$') {
                        if ($mentionItemIndent -lt 0) { $mentionItemIndent = $indentAtC }
                        $lastMentionLine = $c
                        if (IsSquadValue -Value $Matches[1].Trim('"', "'")) {
                            $mentioneeSquadLines.Add($c)
                        }
                    }
                }
                continue
            }
        }

        $labelsFromConditions = GetLabelsFromConditions -Lines $Lines -ThenLineIndex $i -BaseIndentLength $baseIndentLength
        foreach ($condLabel in $labelsFromConditions) {
            if (-not [string]::IsNullOrWhiteSpace($condLabel) -and -not (IsSquadValue -Value $condLabel) -and -not $componentLabels.Contains($condLabel)) {
                $componentLabels.Add($condLabel)
            }
        }

        $targets = [System.Collections.Generic.List[string]]::new()
        $mappedLabels = 0
        foreach ($componentLabel in $componentLabels) {
            if ($LabelToSquad.ContainsKey($componentLabel)) {
                $mappedLabels++
                $squad = $LabelToSquad[$componentLabel]
                if ($targets -notcontains $squad) {
                    $targets.Add($squad)
                }
            }
        }

        if ($targets.Count -eq 0) {
            continue
        }

        # When services converge on one squad, retire the redundant slots for those services.
        foreach ($slots in ($addLabelSquadLines, $reviewerSquadLines, $mentioneeSquadLines)) {
            $limit = [Math]::Min($mappedLabels, $slots.Count)
            for ($t = $targets.Count; $t -lt $limit; $t++) {
                $index = $slots[$t]
                $edits.Add([PSCustomObject]@{ Index = $index; Lines = $null })
                if ($actionHeaders.ContainsKey($index)) {
                    $edits.Add([PSCustomObject]@{ Index = $actionHeaders[$index]; Lines = $null })
                }
            }
        }

        $isPR = $false
        for ($p = $i - 1; $p -ge 0; $p--) {
            if ($Lines[$p] -match '^\s*description:') { break }
            if ($Lines[$p] -match 'payloadType:\s*Pull_Request') { $isPR = $true; break }
        }

        $labelExtraLines = [System.Collections.Generic.List[string]]::new()
        for ($t = 0; $t -lt $targets.Count; $t++) {
            $squadLabel = $targets[$t]
            if ($t -lt $addLabelSquadLines.Count) {
                $lineIndex = $addLabelSquadLines[$t]
                $indent = " " * (GetIndentLength -Line $work[$lineIndex])
                $work[$lineIndex] = FormatSquadYamlLine -Prefix "${indent}label: " -Value $squadLabel -ExistingLine $work[$lineIndex]
            } elseif ($lastAddLabelLine -ge 0) {
                $indent = " " * $listIndentLength
                $labelExtraLines.Add("${indent}- addLabel:")
                $labelExtraLines.Add((FormatSquadYamlLine -Prefix "${indent}    label: " -Value $squadLabel))
            }
        }
        if ($labelExtraLines.Count -gt 0) {
            $edits.Add([PSCustomObject]@{ Index = $lastAddLabelLine + 1; Lines = $labelExtraLines })
        }

        $reviewerAnchor = if ($lastReviewerLine -ge 0) { $lastReviewerLine } else { $lastAddLabelLine }
        $reviewerExtraLines = [System.Collections.Generic.List[string]]::new()
        for ($t = 0; $t -lt $targets.Count; $t++) {
            $reviewerTeam = NormalizeMentioneeValue -Mentionee $targets[$t]
            if ($t -lt $reviewerSquadLines.Count) {
                $lineIndex = $reviewerSquadLines[$t]
                $indent = " " * (GetIndentLength -Line $work[$lineIndex])
                $work[$lineIndex] = FormatSquadYamlLine -Prefix "${indent}reviewer: " -Value $reviewerTeam -ExistingLine $work[$lineIndex]
            } elseif ($isPR -and $reviewerAnchor -ge 0) {
                $indent = " " * ($listIndentLength + 4)
                $reviewerExtraLines.Add((" " * $listIndentLength) + "- requestReview:")
                $reviewerExtraLines.Add((FormatSquadYamlLine -Prefix "${indent}reviewer: " -Value $reviewerTeam))
            }
        }
        if ($reviewerExtraLines.Count -gt 0) {
            $edits.Add([PSCustomObject]@{ Index = $reviewerAnchor + 1; Lines = $reviewerExtraLines })
        }

        $mentionIndent = if ($mentionItemIndent -ge 0) { $mentionItemIndent } else { $listIndentLength + 4 }
        $mentionExtraLines = [System.Collections.Generic.List[string]]::new()
        for ($t = 0; $t -lt $targets.Count; $t++) {
            $mentionTeam = NormalizeMentioneeValue -Mentionee $targets[$t]
            if ($t -lt $mentioneeSquadLines.Count) {
                $lineIndex = $mentioneeSquadLines[$t]
                $indent = " " * (GetIndentLength -Line $work[$lineIndex])
                $work[$lineIndex] = FormatSquadYamlLine -Prefix "${indent}- " -Value $mentionTeam -ExistingLine $work[$lineIndex]
            } elseif ($hasMentionees -and $lastMentionLine -ge 0) {
                $indent = " " * $mentionIndent
                $mentionExtraLines.Add((FormatSquadYamlLine -Prefix "${indent}- " -Value $mentionTeam))
            }
        }
        if ($mentionExtraLines.Count -gt 0) {
            $edits.Add([PSCustomObject]@{ Index = $lastMentionLine + 1; Lines = $mentionExtraLines })
        }
    }

    # Keep the original indexes valid and remove a replaced line before inserting at its index.
    foreach ($edit in ($edits | Sort-Object Index -Descending -Stable)) {
        if ($null -eq $edit.Lines) {
            $work.RemoveAt($edit.Index)
        } else {
            $work.InsertRange($edit.Index, $edit.Lines)
        }
    }

    return $work.ToArray()
}

$labelToSquad = GetSquadMappingFromWiki -AccessToken $AccessToken
if ($labelToSquad.Count -eq 0) {
    throw "No squad mappings found in the wiki."
}

$yamlConfigPath = $PSScriptRoot | Split-Path | Split-Path | Join-Path -ChildPath ".github" | Join-Path -ChildPath "policies" | Join-Path -ChildPath "resourceManagement.yml"
$yamlContent = [System.IO.File]::ReadAllText($yamlConfigPath)
$lineEnding = "`n"
if ($yamlContent.Contains("`r`n")) {
    $lineEnding = "`r`n"
}
$endsWithNewline = $yamlContent.EndsWith("`n")
$yamlLines = [regex]::Split($yamlContent, "\r?\n", [System.Text.RegularExpressions.RegexOptions]::None)
$updatedLines = AddSquadLabelsToYaml -Lines $yamlLines -LabelToSquad $labelToSquad
$updatedLines = NormalizeSquadTeamForms -Lines $updatedLines
$updatedContent = [string]::Join($lineEnding, $updatedLines)
if (-not $endsWithNewline -and $updatedContent.EndsWith($lineEnding)) {
    $updatedContent = $updatedContent.Substring(0, $updatedContent.Length - $lineEnding.Length)
}
[System.IO.File]::WriteAllText($yamlConfigPath, $updatedContent)
