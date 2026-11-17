# elParet: annulla la rete «mirrored» di WSL2 e ripristina l'inoltro della porta 8080. Come amministratore.
$ErrorActionPreference = 'Stop'
$cfg = "$env:USERPROFILE\.wslconfig"
if (Test-Path "$cfg.prima") { Copy-Item "$cfg.prima" $cfg -Force; ".wslconfig ripristinato" }
else { (Get-Content $cfg -Raw) -replace 'networkingMode\s*=\s*mirrored\r?\n?', '' | Set-Content $cfg -NoNewline; "riga networkingMode tolta" }
wsl --shutdown
Start-Sleep -Seconds 8
wsl -d Ubuntu -u bruno -- bash -lc 'cd ~/progetti/goocr && docker compose up -d 2>&1 | tail -1'
# l'IP di WSL si legge solo quando la distribuzione e' su: riprova fino a 30 s (il 17/11 usci' vuoto)
foreach ($i in 1..6) { $ip = (wsl -d Ubuntu -- hostname -I).Trim().Split(' ')[0]; if ($ip) { break }; Start-Sleep -Seconds 5 }
& "$PSScriptRoot\rete_windows.ps1"
