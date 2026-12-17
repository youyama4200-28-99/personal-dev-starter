[CmdletBinding()]
param(
    [string]$TargetPath = '.'
)
$ErrorActionPreference = 'Stop'
$operation = 'check'
$arguments = @('-B','-X','utf8',(Join-Path $PSScriptRoot 'manage.py'),$operation,$TargetPath)
& python @arguments
exit $LASTEXITCODE
