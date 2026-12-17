#requires -Version 7.0
[CmdletBinding()]
param([string] $ScratchRoot = [IO.Path]::GetTempPath())

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $false
$distribution = Split-Path $PSScriptRoot -Parent
$pwsh = (Get-Process -Id $PID).Path
$scratchParent = (Resolve-Path -LiteralPath $ScratchRoot).Path
$relativeScratchParent = [IO.Path]::GetRelativePath($distribution, $scratchParent)
if (![IO.Path]::IsPathRooted($relativeScratchParent) -and $relativeScratchParent -notmatch '^\.\.(?:[\\/]|$)') {
    throw 'ScratchRoot には配布ディレクトリの外を指定してください。'
}
$scratch = Join-Path $scratchParent "starter-test-$([guid]::NewGuid())"
$null = New-Item -ItemType Directory -Path $scratch

function Assert-InstallTest([bool] $Condition, [string] $Label) {
    if (!$Condition) { throw "FAIL $Label" }
    Write-Output "PASS $Label"
}

function New-TestTarget([string] $Name) {
    (New-Item -ItemType Directory -Path (Join-Path $scratch $Name)).FullName
}

function Get-TestSnapshot([string] $Path) {
    (Get-ChildItem -LiteralPath $Path -File -Recurse -Force | Sort-Object FullName | ForEach-Object {
        $_.FullName + (Get-FileHash -LiteralPath $_.FullName).Hash + $_.LastWriteTimeUtc.Ticks
    }) -join '|'
}

function Invoke-TestScript([string] $Script, [string] $Target, [string[]] $Skills, [string] $Mode, [string] $Root = $distribution) {
    $quotedScript = (Join-Path $Root "scripts/$Script").Replace("'", "''")
    $command = "& '$quotedScript'"
    if ($Target) {
        $quotedTarget = $Target.Replace("'", "''")
        $command += " -TargetPath '$quotedTarget' -Json"
    }
    if ($Skills.Count) { $command += ' -Skills ' + ($Skills -join ',') }
    if ($Mode) { $command += " -$Mode" }
    $encoded = [Convert]::ToBase64String([Text.Encoding]::Unicode.GetBytes($command))
    $out = & $pwsh -NoProfile -NonInteractive -EncodedCommand $encoded 2> (Join-Path $scratch 'stderr.txt')
    $code = $LASTEXITCODE
    $steps = if ($Target -and $out) { ($out -join "`n") | ConvertFrom-Json -NoEnumerate } else { @() }
    [pscustomobject]@{ code = $code; steps = @($steps) }
}

try {
    $import = 'import-skills.ps1'
    $validate = 'validate.ps1'
    $loopBody = '.agents/skills/development-loop/SKILL.md'
    $extractBody = '.agents/skills/skill-extraction/SKILL.md'
    $extractConfig = '.agents/skills/skill-extraction/agents/openai.yaml'

    $target = New-TestTarget 'standard'
    $policy = Join-Path $target 'AGENTS.md'
    Set-Content -LiteralPath $policy -Value 'local policy'
    $before = Get-TestSnapshot $target
    $preview = Invoke-TestScript $import $target @() ''
    Assert-InstallTest ($preview.code -eq 0 -and $preview.steps.Count -eq 6 -and $before -ceq (Get-TestSnapshot $target)) 'default preview is read-only'
    $applied = Invoke-TestScript $import $target @() Apply
    $verified = Invoke-TestScript $validate $target @() ''
    Assert-InstallTest ($applied.code -eq 0 -and $verified.code -eq 0 -and $verified.steps.Count -eq 6 -and
        $verified.steps.status -notcontains 'Missing' -and (Get-Content -LiteralPath $policy) -ceq 'local policy') 'standard dependencies and local policy'
    $before = Get-TestSnapshot $target
    $repeat = Invoke-TestScript $import $target @() Apply
    Assert-InstallTest ($repeat.code -eq 0 -and @($repeat.steps | Where-Object status -ne Present).Count -eq 0 -and
        $before -ceq (Get-TestSnapshot $target)) 'reapply preserves contents and modification times'

    $target = New-TestTarget 'fresh'
    $fresh = Invoke-TestScript $import $target @() Apply
    Assert-InstallTest ($fresh.code -eq 0 -and (Test-Path -LiteralPath (Join-Path $target 'AGENTS.md') -PathType Leaf)) 'fresh default install creates AGENTS.md'
    $target = New-TestTarget 'all'
    $skills = @('skill-selector') + @(Get-Content -LiteralPath (Join-Path $distribution '.agents/skills/skill-selector/references/catalog.json') -Raw |
        ConvertFrom-Json | ForEach-Object name)
    $all = Invoke-TestScript $import $target $skills Apply
    $allVerified = Invoke-TestScript $validate $target $skills ''
    Assert-InstallTest ($all.code -eq 0 -and $allVerified.code -eq 0 -and $allVerified.steps.Count -eq 15 -and
        @($allVerified.steps | Where-Object status -ne Present).Count -eq 0) 'all 15 skills can be installed and verified'

    $target = New-TestTarget 'loop'
    $loop = Invoke-TestScript $import $target @('development-loop') Apply
    $verifyLoop = Invoke-TestScript $validate $target @('development-loop') ''
    Assert-InstallTest ($loop.code -eq 0 -and $loop.steps[0].dependencies[0] -ceq 'skill-extraction' -and
        $verifyLoop.code -eq 0 -and !(Test-Path -LiteralPath (Join-Path $target 'AGENTS.md'))) 'explicit loop adds its dependency without AGENTS.md'
    $noConfig = Join-Path $target $extractConfig
    Remove-Item -LiteralPath $noConfig
    $before = Get-TestSnapshot $target
    $incomplete = Invoke-TestScript $validate $target @('development-loop') ''
    Assert-InstallTest ($incomplete.code -ne 0 -and $incomplete.steps[0].status -ceq 'Missing' -and
        $incomplete.steps[0].details -contains $extractConfig -and $before -ceq (Get-TestSnapshot $target)) 'target verification reports a missing dependency without writes'
    $repaired = Invoke-TestScript $import $target @('development-loop') Apply
    Assert-InstallTest ($repaired.code -eq 0 -and (Test-Path -LiteralPath $noConfig -PathType Leaf)) 'retry fills missing dependency files'
    Add-Content -LiteralPath $noConfig -Value 'invalid_document: ['
    $before = Get-TestSnapshot $target
    $brokenTarget = Invoke-TestScript $validate $target @('development-loop') ''
    Assert-InstallTest ($brokenTarget.code -ne 0 -and $brokenTarget.steps[0].status -ceq 'Conflict' -and
        $brokenTarget.steps[0].details -contains $extractConfig -and $before -ceq (Get-TestSnapshot $target)) 'malformed installed dependency is reported and preserved'

    foreach ($conflictingFile in $loopBody,$extractBody) {
        $target = New-TestTarget (Split-Path (Split-Path $conflictingFile -Parent) -Leaf)
        $conflictPath = Join-Path $target $conflictingFile
        $null = New-Item -ItemType Directory -Path (Split-Path $conflictPath -Parent)
        Set-Content -LiteralPath $conflictPath -Value 'installed local version'
        $before = Get-TestSnapshot $target
        $failed = Invoke-TestScript $import $target @('development-loop') Apply
        Assert-InstallTest ($failed.code -ne 0 -and $failed.steps[0].status -ceq 'Conflict' -and
            $before -ceq (Get-TestSnapshot $target)) "conflict preserves the entire target ($conflictingFile)"
    }

    $target = Join-Path $scratch 'development-loop'
    $mixed = Invoke-TestScript $import $target @('development-loop','code-review') Apply
    Assert-InstallTest ($mixed.code -ne 0 -and $mixed.steps[0].status -ceq 'Conflict' -and
        $mixed.steps[1].status -ceq 'Applied' -and !(Test-Path -LiteralPath (Join-Path $target $extractBody))) 'independent request succeeds and failure remains visible'

    $copy = Join-Path $scratch 'distribution'
    $null = New-Item -ItemType Directory -Path $copy
    foreach ($item in '.agents','scripts','optional-skills','optional-harness','docs','third-party','AGENTS.md','README.md','CHANGELOG.md','release-manifest.json') {
        Copy-Item -LiteralPath (Join-Path $distribution $item) -Destination $copy -Recurse -Force
    }
    $valid = Invoke-TestScript $validate '' @() '' $copy
    Assert-InstallTest ($valid.code -eq 0) 'valid distribution control before injecting faults'
    $config = Join-Path $copy '.agents/skills/requirements/agents/openai.yaml'
    $original = Get-Content -LiteralPath $config -Raw
    $malformed = [ordered]@{
        'trailing invalid YAML' = $original + "unexpected: [`n"
        'wrong interface key' = $original -replace 'interface:', 'interfaces:'
        'implicit invocation' = $original -replace 'allow_implicit_invocation: false', 'allow_implicit_invocation: true'
        'duplicate policy' = $original + "policy:`n  allow_implicit_invocation: false`n"
        'blank display name' = $original -replace 'display_name: ".*"', 'display_name: "  "'
    }
    foreach ($case in $malformed.Keys) {
        Set-Content -LiteralPath $config -Value $malformed[$case] -NoNewline
        $invalid = Invoke-TestScript $validate '' @() '' $copy
        Assert-InstallTest ($invalid.code -ne 0) "reject $case"
    }
    $target = New-TestTarget 'invalid-source'
    $result = Invoke-TestScript $import $target @('requirements') Apply $copy
    Assert-InstallTest ($result.code -ne 0 -and !(Get-TestSnapshot $target)) 'malformed config cannot be installed'
    Set-Content -LiteralPath $config -Value $original -NoNewline
    $body = Join-Path $copy '.agents/skills/requirements/SKILL.md'
    $originalBody = Get-Content -LiteralPath $body -Raw
    Set-Content -LiteralPath $body -Value ($originalBody -replace 'description: .*', 'description: [') -NoNewline
    $invalid = Invoke-TestScript $validate '' @() '' $copy
    Assert-InstallTest ($invalid.code -ne 0) 'reject malformed front matter scalar'
    $missingDelimiter = $originalBody -replace '(?m)(?<!\A)^---\r?\n', ''
    Set-Content -LiteralPath $body -Value $missingDelimiter -NoNewline
    $invalid = Invoke-TestScript $validate '' @() '' $copy
    Assert-InstallTest ($invalid.code -ne 0) 'reject unclosed front matter'
} finally {
    $resolved = (Resolve-Path -LiteralPath $scratch).Path
    if ($resolved -eq $scratch -and (Split-Path $resolved -Leaf) -match '^starter-test-[0-9a-f-]{36}$') {
        Remove-Item -LiteralPath $resolved -Recurse -Force
    }
}
