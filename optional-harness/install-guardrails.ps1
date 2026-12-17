[CmdletBinding()]
param(
    [string]$TargetPath = '.',
    [string]$PolicyPath = (Join-Path $PSScriptRoot 'policy.example.json'),
    [switch]$Update,
    [switch]$Apply
)
$ErrorActionPreference = 'Stop'
$operation = 'install'
if ($Update) { $operation = 'update' }
$arguments = @('-B','-X','utf8',(Join-Path $PSScriptRoot 'manage.py'),$operation,$TargetPath)
$arguments += @('--policy',$PolicyPath)
if ($Apply) { $arguments += '--apply' }
& python @arguments
exit $LASTEXITCODE
