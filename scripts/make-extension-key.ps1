# Generates the extension's fixed identity key and writes the PUBLIC key into extension/manifest.json ("key").
# Run once, with PowerShell 7:  pwsh -File scripts/make-extension-key.ps1
# It must be pwsh (.NET Core): ExportSubjectPublicKeyInfo does not exist in Windows PowerShell 5.1.
# The private key is never written to disk; it is discarded when this script exits. The extension is
# loaded unpacked and never published, so it only needs a stable id, not a signing key.
$ErrorActionPreference = "Stop"
$manifestPath = Join-Path $PSScriptRoot "..\extension\manifest.json"
$rsa = [System.Security.Cryptography.RSA]::Create(2048)
$b64 = [Convert]::ToBase64String($rsa.ExportSubjectPublicKeyInfo())
$rsa.Dispose()
$m = Get-Content -Raw -Path $manifestPath | ConvertFrom-Json
$m | Add-Member -NotePropertyName key -NotePropertyValue $b64 -Force
$m | ConvertTo-Json -Depth 10 | Set-Content -Path $manifestPath -Encoding utf8
Write-Output "Wrote key to $manifestPath"
