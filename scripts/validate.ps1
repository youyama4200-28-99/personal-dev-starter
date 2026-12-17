#requires -Version 7.0
[CmdletBinding()]
param(
    [ValidateNotNullOrEmpty()]
    [string] $TargetPath,
    [ValidateNotNullOrEmpty()]
    [string[]] $Skills,
    [switch] $Json
)

$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest
. (Join-Path $PSScriptRoot 'skill-format.ps1')
if (!$TargetPath -and ($PSBoundParameters.ContainsKey('Skills') -or $Json)) {
    throw '-Skills と -Json は -TargetPath と一緒に指定してください。'
}
$root = Split-Path $PSScriptRoot -Parent
function Read-StarterFile([string]$relative) {
    $path = Join-Path $root $relative
    if (-not (Test-Path -LiteralPath $path -PathType Leaf)) { throw "不足ファイル $relative" }
    return [IO.File]::ReadAllText($path)
}
if ((Read-StarterFile 'AGENTS.md') -match 'SKILL\.md|\.agents/|optional-skills|\$(verification|requirements|project-bootstrap|feature-development|systematic-debugging|code-review)') {
    throw '共通規約にスキルの参照が含まれています。'
}
$docs = @('README.md','CHANGELOG.md','docs/getting-started.md','docs/skill-selection.md','docs/skill-usage-guide.md','docs/existing-project.md','optional-harness/README.md')
foreach ($resource in @('gate.py','manage.py','receipts.py','demo.py','install-guardrails.ps1','decide-guardrails.ps1','check-guardrails.ps1','uninstall-guardrails.ps1',
                        'test_contracts.py','test_receipts.py','test_turns.py','test_deadline.py','policy.example.json',
                        'examples/migrate.policy.json','examples/migrate.answers.json','examples/replace.policy.json','examples/replace.answers.json')) {
    $content = Read-StarterFile "optional-harness/$resource"
    if (!$content.Trim()) { throw "空のハーネスファイル $resource" }
    if ($resource.EndsWith('.json')) { $null = $content | ConvertFrom-Json -ErrorAction Stop }
}
$optional = 'feature-development','systematic-debugging','code-review','development-loop','skill-extraction','skill-evaluation','ui-design-review','impeccable','webapp-testing'
$adaptations = @{
    impeccable = @('pbakaus/impeccable/tree/bc91dceb9443dfa14e8c2f4b1e50cfeb30a8d382', 'Copyright 2025 Paul Bakaus')
    'webapp-testing' = @('anthropics/skills/tree/c82f95bc9d46711013adb11f692bcd915f559ce0', 'Copyright 2026 Anthropic, PBC.')
}
$standard = 'skill-selector','project-bootstrap','requirements','verification','personal-ui-design','desktop-app-design'
$installed = @(Get-ChildItem -LiteralPath (Join-Path $root '.agents/skills') -Directory -Force).Name
foreach ($name in $installed) {
    if ($name -cnotin ($standard + $optional)) { throw "未登録のスキル $name" }
}
$catalog = Read-StarterFile '.agents/skills/skill-selector/references/catalog.json' | ConvertFrom-Json -NoEnumerate
$expected = @($standard + $optional | Where-Object { $_ -ne 'skill-selector' })
if ($catalog -isnot [array] -or $catalog.Count -ne $expected.Count -or
    (Compare-Object $expected $catalog.name -CaseSensitive)) { throw 'カタログと選定対象が一致しません。' }
foreach ($entry in $catalog) {
    foreach ($field in 'name','use','exclude') {
        if ($entry.$field -isnot [string] -or [string]::IsNullOrWhiteSpace($entry.$field)) {
            throw "カタログ項目の不備 $field"
        }
    }
    $deps = $entry.requires
    if ($deps -isnot [array] -or
        ($entry.name -eq 'development-loop' -and ($deps.Count -ne 1 -or $deps[0] -cne 'skill-extraction')) -or
        ($entry.name -ne 'development-loop' -and $deps.Count -ne 0)) {
        throw "インポート時の依存関係と不一致 $($entry.name)"
    }
}
$optionalNames = @(Get-ChildItem -LiteralPath (Join-Path $root 'optional-skills') -Directory -Force).Name
if (Compare-Object $optional $optionalNames) { throw '任意スキルの一覧が配布構成と一致しません。' }
foreach ($name in ($standard + $optional)) {
    $folders = @('.agents/skills')
    if ($name -in $optional) {
        $folders = @('optional-skills')
        if (Test-Path -LiteralPath (Join-Path $root ".agents/skills/$name")) { $folders += '.agents/skills' }
    }
    foreach ($folder in $folders) {
        $dir = "$folder/$name"
        $docs += "$dir/SKILL.md"
        $body = Read-StarterFile "$dir/SKILL.md"
        if ($name -in 'personal-ui-design','desktop-app-design') {
            if ((Read-StarterFile "$dir/LICENSE.txt") -notmatch 'END OF TERMS AND CONDITIONS' -or $body -notmatch 'anthropics/skills/tree/c82f95bc9d46711013adb11f692bcd915f559ce0/skills/frontend-design') { throw "デザインスキルの出典不備 $dir" }
        }
        if ($adaptations.ContainsKey($name)) {
            $origin, $copyright = $adaptations[$name]
            $license = Read-StarterFile "$dir/LICENSE.txt"
            if (!$body.Contains($origin) -or !$body.Contains('改変') -or
                $license -notmatch 'END OF TERMS AND CONDITIONS' -or
                !$license.Contains($copyright)) {
                throw "固定版の出典、改変表示、ライセンスを確認してください $dir"
            }
        }
        $yaml = Read-StarterFile "$dir/agents/openai.yaml"
        Assert-StarterSkillFormat $name $body $yaml
    }
}
foreach ($file in $docs) {
    $parent = Split-Path (Join-Path $root $file) -Parent
    foreach ($link in [regex]::Matches((Read-StarterFile $file),'\]\(([^)#]+)')) {
        $url = $link.Groups[1].Value
        if ($url -notmatch '^https?://' -and !(Test-Path -LiteralPath (Join-Path $parent $url))) { throw "リンク切れ $file → $url" }
    }
}
$source = (Read-StarterFile 'third-party/sources.json') | ConvertFrom-Json
if ($source.commit -ne '22f0b463e7a5e579904dd6211a520321035526f7' -or $source.license -ne 'MIT' -or
    (Read-StarterFile "third-party/$($source.licenseFile)") -notmatch 'Copyright \(c\) 2025 Jesse Vincent') { throw '出典またはライセンスの不備' }
foreach ($entry in $source.adaptations) { $null = Read-StarterFile $entry.local }
$null = Read-StarterFile 'scripts/import-skills.ps1'
if (!$Json) {
    Write-Output "配布構成の検査に合格しました。標準$($standard.Count)件、任意$($optional.Count)件、選定対象$($expected.Count)件、カタログの依存関係、明示指定、内部リンク、出典と著作権表示を確認しました。"
}
if ($TargetPath) {
    $verifyArgs = @{ TargetPath = $TargetPath; Verify = $true; Json = $Json }
    if ($PSBoundParameters.ContainsKey('Skills')) { $verifyArgs.Skills = $Skills }
    & (Join-Path $root 'scripts/import-skills.ps1') @verifyArgs
}
