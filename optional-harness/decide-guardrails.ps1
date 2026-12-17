[CmdletBinding()]
param(
    [string]$TargetPath = '.',
    [Parameter(Mandatory)][string]$AnswersPath,
    [switch]$Apply
)
$ErrorActionPreference = 'Stop'
$operation = 'decide'
$arguments = @('-B','-X','utf8',(Join-Path $PSScriptRoot 'manage.py'),$operation,$TargetPath)
$arguments += @('--answers',$AnswersPath)
if ($Apply) { $arguments += '--apply' }
& python @arguments
exit $LASTEXITCODE
