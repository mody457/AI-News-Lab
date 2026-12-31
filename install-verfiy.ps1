param()
$ErrorActionPreference='Stop'
$source=Join-Path $PSScriptRoot 'skills/verfiy/SKILL.md'
$target=Join-Path $HOME '.agents/skills/verfiy/SKILL.md'
if (Test-Path -LiteralPath $target) {
    if ((Get-FileHash -LiteralPath $target).Hash -ne (Get-FileHash -LiteralPath $source).Hash) {throw "Existing skill differs: $target"}
} else {
    [IO.Directory]::CreateDirectory([IO.Path]::GetDirectoryName($target)) | Out-Null
    [IO.File]::Copy($source,$target,$false)
}
if ((Get-FileHash -LiteralPath $target).Hash -ne (Get-FileHash -LiteralPath $source).Hash) {throw 'Installation verification failed'}
Write-Output $target
