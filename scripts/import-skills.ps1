#requires -Version 7.0
[CmdletBinding()]
param(
    [Parameter(Mandatory)]
    [ValidateNotNullOrEmpty()]
    [string] $TargetPath,

    [ValidateNotNullOrEmpty()]
    [ValidateSet('skill-selector', 'project-bootstrap', 'requirements', 'verification', 'personal-ui-design', 'desktop-app-design', 'feature-development', 'systematic-debugging', 'code-review', 'development-loop', 'skill-extraction', 'skill-evaluation', 'ui-design-review', 'impeccable', 'webapp-testing', IgnoreCase = $false)]
    [string[]] $Skills = @('skill-selector', 'project-bootstrap', 'requirements', 'verification', 'personal-ui-design', 'desktop-app-design'),

    [switch] $Apply,
    [switch] $Verify,
    [switch] $Json
)

Set-StrictMode -Version Latest
. (Join-Path $PSScriptRoot 'skill-format.ps1')
$ErrorActionPreference = 'Stop'
if ($Apply -and $Verify) { throw '-Apply と -Verify は同時に指定できません。' }
$includePolicy = !$PSBoundParameters.ContainsKey('Skills')
$template = [IO.Directory]::GetParent($PSScriptRoot).FullName
$target = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($TargetPath)

# リンク先をたどる前に、ルートから順に検査する。切れたリンクも拒否する。
function Get-ImportPathKind([string] $Path) {
    $parent = [IO.Path]::GetDirectoryName($Path)
    if ($parent) {
        $kind = Get-ImportPathKind $parent
        if ($kind -eq 'Missing') { return 'Missing' }
        if ($kind -ne 'Directory') { return 'Blocked' }
    }
    try {
        $attributes = [IO.File]::GetAttributes($Path)
    } catch [IO.FileNotFoundException], [IO.DirectoryNotFoundException] {
        return 'Missing'
    }
    if ($attributes -band [IO.FileAttributes]::ReparsePoint) {
        throw "リンクまたはジャンクションは使用できません。 $Path"
    }
    if ($attributes -band [IO.FileAttributes]::Directory) { return 'Directory' }
    return 'File'
}

function Get-ImportEntry([string] $From, [string] $To) {
    $source = [IO.Path]::Combine($template, $From)
    $destination = [IO.Path]::Combine($target, $To)
    if ((Get-ImportPathKind $source) -ne 'File') { throw "配布ファイルが見つかりません。 $From" }
    $kind = Get-ImportPathKind $destination
    $status = 'Conflict'
    if ($kind -eq 'Missing') {
        $status = 'Add'
    } elseif ($kind -eq 'File' -and
        [string]::Equals([IO.File]::ReadAllText($source).Replace("`r`n", "`n"),
                         [IO.File]::ReadAllText($destination).Replace("`r`n", "`n"),
                         [StringComparison]::Ordinal)) {
        $status = 'Same'
    }
    [pscustomobject]@{ Source = $source; Destination = $destination; Relative = $To; Status = $status }
}


function Get-SkillEntries([string] $Name) {
    $folder = if ($Name -in 'feature-development', 'systematic-debugging', 'code-review', 'development-loop', 'skill-extraction', 'skill-evaluation', 'ui-design-review', 'impeccable', 'webapp-testing') { 'optional-skills' } else { '.agents/skills' }
    $files = @()
    if ($Name -in 'personal-ui-design', 'desktop-app-design', 'impeccable', 'webapp-testing') { $files += 'LICENSE.txt' }
    if ($Name -eq 'skill-selector') { $files += 'references/catalog.json' }
    if ($Name -eq 'systematic-debugging') {
        $files += @('references/condition-based-waiting.md', 'references/defense-in-depth.md', 'references/root-cause-tracing.md')
    }
    $body = Get-ImportEntry "$folder/$Name/SKILL.md" ".agents/skills/$Name/SKILL.md"
    $config = Get-ImportEntry "$folder/$Name/agents/openai.yaml" ".agents/skills/$Name/agents/openai.yaml"
    Assert-StarterSkillFormat $Name ([IO.File]::ReadAllText($body.Source)) ([IO.File]::ReadAllText($config.Source))
    $body
    $config
    foreach ($file in $files) {
        Get-ImportEntry "$folder/$Name/$file" ".agents/skills/$Name/$file"
    }
}

function Resolve-SkillRequirements([string] $Name, [string[]] $Chain = @()) {
    if ($Name -cnotmatch '\A[a-z][a-z0-9]*(?:-[a-z0-9]+)*\z') { throw "依存スキル名の形式が不正です。 $Name" }
    if ($Name -in $Chain) { throw "スキルの依存関係が循環しています。 $Name" }
    if ($Name -ne 'skill-selector') {
        $entry = @($catalog | Where-Object name -CEQ $Name)
        if ($entry.Count -ne 1) { throw "カタログ項目を特定できません。 $Name" }
        if ($entry[0].requires -isnot [array]) { throw "依存関係の定義が不正です。 $Name" }
        if ($Name -cne 'development-loop' -and $entry[0].requires.Count) {
            throw "配布版にない依存関係です。 $Name"
        }
        if ($Name -ceq 'development-loop' -and
            ($entry[0].requires.Count -ne 1 -or $entry[0].requires[0] -cne 'skill-extraction')) {
            throw '開発ループの依存先が不正です。'
        }
        foreach ($dependency in $entry[0].requires) {
            Resolve-SkillRequirements $dependency ($Chain + $Name)
        }
    }
    $Name
}

function Add-ImportEntries($Entries) {
    $added = @()
    try {
        foreach ($entry in $Entries) {
            if ((Get-ImportPathKind $entry.Destination) -ne 'Missing') {
                throw "確認後に取り込み先が変わりました。 $($entry.Relative)"
            }
            [void][IO.Directory]::CreateDirectory([IO.Path]::GetDirectoryName($entry.Destination))
            # CreateNew で所有権が確定したファイルだけを、途中失敗時の取り消し対象にする。
            $destination = [IO.File]::Open($entry.Destination, 'CreateNew', 'Write', 'None')
            $added += $entry
            try {
                $source = [IO.File]::OpenRead($entry.Source)
                try {
                    $source.CopyTo($destination)
                } finally {
                    $source.Dispose()
                }
            } finally {
                $destination.Dispose()
            }
            if ((Get-FileHash -Algorithm SHA256 -LiteralPath $entry.Destination).Hash -cne
                (Get-FileHash -Algorithm SHA256 -LiteralPath $entry.Source).Hash) {
                throw "適用後の照合に失敗しました。 $($entry.Relative)"
            }
        }
    } catch {
        foreach ($entry in $added) {
            try {
                if ((Get-ImportPathKind $entry.Destination) -eq 'File') {
                    [IO.File]::Delete($entry.Destination)
                }
            } catch {
                Write-Warning "作成したファイルを取り消せませんでした。 $($entry.Relative)"
            }
        }
        throw
    }
}

if ((Get-ImportPathKind $target) -ne 'Directory') { throw "既存のディレクトリを指定してください。 $TargetPath" }
$catalogPath = [IO.Path]::Combine($template, '.agents/skills/skill-selector/references/catalog.json')
if ((Get-ImportPathKind $catalogPath) -ne 'File') { throw '配布元のカタログが見つかりません。' }
$catalog = [IO.File]::ReadAllText($catalogPath) | ConvertFrom-Json -NoEnumerate
$metadata = 'third-party/licenses/superpowers-MIT.txt', 'third-party/sources.json'
$completedPaths = [Collections.Generic.HashSet[string]]::new([StringComparer]::Ordinal)

$results = foreach ($name in ($Skills | Select-Object -Unique)) {
    $group = @()
    $adds = @()
    $details = @()
    try {
        $group = @(Resolve-SkillRequirements $name | Select-Object -Unique)
        $entries = @(
            foreach ($path in $metadata) { Get-ImportEntry $path $path }
            foreach ($member in $group) { Get-SkillEntries $member }
        )
        # 既定導入だけで共通規約を扱う。既存の通常ファイルは内容にかかわらず保持する。
        if ($includePolicy -and !$completedPaths.Contains('AGENTS.md')) {
            $policy = Get-ImportEntry 'AGENTS.md' 'AGENTS.md'
            if ((Get-ImportPathKind $policy.Destination) -ne 'File') { $entries += $policy }
        }
        $conflicts = @($entries | Where-Object Status -eq Conflict)
        $missing = @($entries | Where-Object Status -eq Add)
        if ($conflicts.Count) {
            $status = 'Conflict'
            $details = @($conflicts.Relative)
        } elseif ($Verify -and $missing.Count) {
            $status = 'Missing'
            $details = @($missing.Relative)
        } else {
            $adds = @($missing | Where-Object { !$completedPaths.Contains($_.Relative) })
            if ($Apply -and $adds.Count) { Add-ImportEntries $adds }
            foreach ($entry in $adds) { [void]$completedPaths.Add($entry.Relative) }
            $status = if ($Apply -and $adds.Count) { 'Applied' } elseif ($adds.Count) { 'Planned' } else { 'Present' }
        }
    } catch {
        $status = 'Error'
        $details = @($_.Exception.Message)
    }
    [pscustomobject]@{
        skill = $name
        status = $status
        dependencies = @($group | Where-Object { $_ -cne $name })
        files = @($adds | ForEach-Object Relative)
        details = $details
    }
}

if ($Json) {
    ConvertTo-Json -InputObject @($results) -Depth 4
} else {
    if (!$Apply -and !$Verify) { Write-Output 'プレビューのみ。追加するには -Apply を指定してください。' }
    foreach ($result in $results) {
        $action = if ($Apply) { '追加' } else { '追加予定' }
        if ($result.status -in 'Applied','Planned') {
            foreach ($file in $result.files) { Write-Output "$action  $file" }
        }
        $detail = if ($result.details.Count) { ' ' + ($result.details -join ', ') } else { '' }
        Write-Output "$($result.skill) $($result.status)$detail"
    }
}
if (@($results | Where-Object { $_.status -in 'Conflict','Missing','Error' }).Count) { throw '取り込みまたは確認を完了できない要求があります。' }
