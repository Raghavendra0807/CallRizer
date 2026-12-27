param(
    [Parameter(Mandatory)][ValidatePattern('^[0-9A-Fa-f]{40}$')][string]$CertificateThumbprint,
    [Parameter(Mandatory)][uri]$TimestampUrl,
    [string]$SignTool = 'signtool.exe'
)

$ErrorActionPreference = 'Stop'
if (!$TimestampUrl.IsAbsoluteUri -or $TimestampUrl.Scheme -ne 'https') {
    throw 'Supply an HTTPS RFC 3161 timestamp URL from your signing provider.'
}
$certificate = Get-ChildItem Cert:/CurrentUser/My -CodeSigningCert |
    Where-Object { $_.Thumbprint -eq $CertificateThumbprint -and $_.HasPrivateKey } |
    Select-Object -First 1
if (!$certificate) { throw 'The selected code-signing certificate and private key are unavailable.' }
$signToolPath = (Get-Command $SignTool -CommandType Application).Source
$frontendPath = Join-Path $PSScriptRoot 'frontend'
$tauriPath = Join-Path $frontendPath 'src-tauri'
$tauriConfig = Get-Content (Join-Path $tauriPath 'tauri.conf.json') -Raw | ConvertFrom-Json
$version = $tauriConfig.version
$backend = Join-Path $PSScriptRoot 'backend/dist/callrizer-backend/callrizer-backend.exe'
$setup = Join-Path $tauriPath "target/release/bundle/nsis/Callrizer_${version}_x64-setup.exe"
$app = Join-Path $tauriPath 'target/release/frontend.exe'
$signConfig = @{bundle=@{windows=@{certificateThumbprint=$certificate.Thumbprint; digestAlgorithm='sha256';
            timestampUrl=$TimestampUrl.AbsoluteUri; tsp=$true}}} | ConvertTo-Json -Depth 5 -Compress

& (Join-Path $PSScriptRoot 'package_backend.ps1')
if ($LASTEXITCODE -ne 0) { throw 'Backend packaging failed.' }
& $signToolPath sign /fd SHA256 /sha1 $certificate.Thumbprint /tr $TimestampUrl.AbsoluteUri /td SHA256 $backend
if ($LASTEXITCODE -ne 0) { throw 'Backend signing failed.' }

Push-Location $frontendPath
try {
    & npm.cmd run tauri build -- --bundles nsis --config $signConfig
    if ($LASTEXITCODE -ne 0) { throw 'Tauri signing or bundling failed.' }
} finally {
    Pop-Location
}

foreach ($artifact in @($backend, $app, $setup)) {
    $signature = Get-AuthenticodeSignature -LiteralPath $artifact
    if ($signature.Status -ne 'Valid' -or $signature.SignerCertificate.Thumbprint -ne $certificate.Thumbprint -or
        !$signature.TimeStamperCertificate) {
        throw "Trusted publisher or timestamp verification failed for $artifact ($($signature.Status))."
    }
    & $signToolPath verify /pa $artifact
    if ($LASTEXITCODE -ne 0) { throw "Authenticode verification failed for $artifact." }
}

$hash = Get-FileHash -LiteralPath $setup -Algorithm SHA256
"$($hash.Hash.ToLowerInvariant())  $(Split-Path -Leaf $setup)" | Set-Content -LiteralPath "$setup.sha256" -Encoding ascii
Write-Output "Verified signed installer: $setup"
