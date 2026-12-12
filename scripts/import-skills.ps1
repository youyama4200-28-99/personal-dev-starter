#requires -Version 7.0
[CmdletBinding()]
param(
    [Parameter(Mandatory)]
    [ValidateNotNullOrEmpty()]
    [string] $TargetPath,

    [ValidateNotNullOrEmpty()]
    [ValidateSet('skill-selector', 'project-bootstrap', 'requirements', 'verification', 'personal-ui-design', 'desktop-app-design', 'systematic-debugging', 'code-review', 'development-loop', 'skill-extraction', 'skill-evaluation', 'ui-design-review', 'impeccable', 'webapp-testing', IgnoreCase = $false)]
    [string[]] $Skills = @('skill-selector', 'project-bootstrap', 'requirements', 'verification', 'personal-ui-design', 'desktop-app-design'),

    [switch] $Apply
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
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

if ((Get-ImportPathKind $target) -ne 'Directory') { throw "既存のディレクトリを指定してください。 $TargetPath" }
if (-not $Apply) { Write-Output 'プレビューのみ。追加するには -Apply を指定してください。' }

# 出典一覧はテンプレート内のパスを含む原本をそのまま保持する。
$metadata = foreach ($path in 'third-party/licenses/superpowers-MIT.txt', 'third-party/sources.json') {
    $entry = Get-ImportEntry $path $path
    if ($entry.Status -eq 'Conflict') { throw "競合のため取り込みを停止しました。手動で確認してください。 $path" }
    $entry
}

$plan = @()
$selection = @($Skills)
if ('development-loop' -in $selection) { $selection = @('skill-extraction') + $selection }
$blocked = @()
foreach ($name in ($selection | Select-Object -Unique)) {
    if ($name -eq 'development-loop' -and 'skill-extraction' -in $blocked) {
        Write-Warning '知見抽出の競合を解消してから開発ループを追加してください。'
        continue
    }
    $folder = if ($name -in 'systematic-debugging', 'code-review', 'development-loop', 'skill-extraction', 'skill-evaluation', 'ui-design-review', 'impeccable', 'webapp-testing') { 'optional-skills' } else { '.agents/skills' }
    $files = @('SKILL.md', 'agents/openai.yaml')
    if ($name -in 'personal-ui-design', 'desktop-app-design', 'impeccable', 'webapp-testing') { $files += 'LICENSE.txt' }
    if ($name -eq 'skill-selector') { $files += 'references/catalog.json' }
    if ($name -eq 'systematic-debugging') {
        $files += @('references/condition-based-waiting.md', 'references/defense-in-depth.md', 'references/root-cause-tracing.md')
    }
    $entries = foreach ($file in $files) {
        Get-ImportEntry "$folder/$name/$file" ".agents/skills/$name/$file"
    }
    $conflicts = @($entries | Where-Object Status -eq Conflict)
    if ($conflicts.Count) {
        $blocked += $name
        Write-Warning "競合のため $name 全体をスキップします。 $($conflicts.Relative -join ', ')"
        continue
    }
    $plan += $entries
}
if (-not $plan.Count) { return }
$plan = $metadata + $plan
if (-not $PSBoundParameters.ContainsKey('Skills')) {
    $policy = Get-ImportEntry 'AGENTS.md' 'AGENTS.md'
    if ($policy.Status -eq 'Add') {
        $plan += $policy
    } else {
        Write-Output '既存の AGENTS.md を保持します。必要な規約は手動で統合してください。'
    }
}

foreach ($entry in $plan) {
    if ($entry.Status -eq 'Same') { Write-Output "同一のため保持  $($entry.Relative)"; continue }
    if (-not $Apply) { Write-Output "追加予定  $($entry.Relative)"; continue }
    if ((Get-ImportPathKind $entry.Destination) -ne 'Missing') {
        throw "確認後に取り込み先が変わりました。 $($entry.Relative)"
    }
    [void][IO.Directory]::CreateDirectory([IO.Path]::GetDirectoryName($entry.Destination))
    [IO.File]::Copy($entry.Source, $entry.Destination, $false)
    Write-Output "追加  $($entry.Relative)"
}
