[CmdletBinding()]
param(
    [string]$TargetPath = '.',
    [switch]$Apply
)
$ErrorActionPreference = 'Stop'
$operation = 'uninstall'
$arguments = @('-B','-X','utf8',(Join-Path $PSScriptRoot 'manage.py'),$operation,$TargetPath)
if ($Apply) { $arguments += '--apply' }
& python @arguments
exit $LASTEXITCODE
