# Launch Chrome or Edge with remote debugging enabled on port 9222
# so Marco's Instagram bot can attach to your existing browser profile in a dedicated tab.

param(
    [ValidateSet("chrome", "edge")]
    [string]$Browser = "chrome",
    [int]$Port = 9222
)

if ($Browser -eq "chrome") {
    $candidates = @(
        "$env:ProgramFiles\Google\Chrome\Application\chrome.exe",
        "${env:ProgramFiles(x86)}\Google\Chrome\Application\chrome.exe",
        "$env:LocalAppData\Google\Chrome\Application\chrome.exe"
    )
} else {
    $candidates = @(
        "${env:ProgramFiles(x86)}\Microsoft\Edge\Application\msedge.exe",
        "$env:ProgramFiles\Microsoft\Edge\Application\msedge.exe"
    )
}

$exe = $candidates | Where-Object { Test-Path $_ } | Select-Object -First 1
if (-not $exe) {
    Write-Error "Could not find $Browser executable. Please check installation path."
    exit 1
}

Write-Host "Starting $Browser with remote debugging on http://127.0.0.1:$Port ..."
Start-Process -FilePath $exe -ArgumentList "--remote-debugging-port=$Port"
