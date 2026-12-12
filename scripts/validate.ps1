#requires -Version 7.0
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest
$root = Split-Path $PSScriptRoot -Parent
function Read-StarterFile([string]$relative) {
    $path = Join-Path $root $relative
    if (-not (Test-Path -LiteralPath $path -PathType Leaf)) { throw "不足ファイル $relative" }
    return [IO.File]::ReadAllText($path)
}
if ((Read-StarterFile 'AGENTS.md') -match 'SKILL\.md|\.agents/|optional-skills|\$(verification|requirements|project-bootstrap|systematic-debugging|code-review)') {
    throw '共通規約にスキルの参照が含まれています。'
}
$docs = @('README.md','CHANGELOG.md','docs/getting-started.md','docs/skill-selection.md','docs/skill-usage-guide.md','docs/existing-project.md')
$optional = 'systematic-debugging','code-review','development-loop','skill-extraction','skill-evaluation','ui-design-review','impeccable','webapp-testing'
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
        if ($body -cnotmatch "(?m)^name: $name\r?$" -or $body -notmatch '(?m)^description: \S') { throw "スキル定義の不備 $dir" }
        if ($yaml -cnotmatch '(?m)^policy:\r?\n  allow_implicit_invocation: false\r?$' -or
            [regex]::Matches($yaml,'allow_implicit_invocation:').Count -ne 1) { throw "明示指定の設定不備 $dir" }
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
Write-Output '配布構成の検査に合格しました。標準6件、任意8件、選定対象13件、依存関係、明示指定、内部リンク、出典と著作権表示を確認しました。'
