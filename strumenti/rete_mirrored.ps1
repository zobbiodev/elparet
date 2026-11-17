# elParet: passa WSL2 alla rete «mirrored»: WSL usa direttamente l'indirizzo del PC Windows, la porta 8080 di nginx
# è raggiungibile dalla rete locale senza inoltri (niente più rete_windows.ps1 dopo ogni riavvio).
# DA LANCIARE COME AMMINISTRATORE, quando nessuno lavora: ferma WSL (tutti i container) per 1-3 minuti.
#   powershell -ExecutionPolicy Bypass -File \\wsl.localhost\Ubuntu\home\bruno\progetti\goocr\strumenti\rete_mirrored.ps1
# Per tornare indietro: rete_mirrored_annulla.ps1 (ripristina .wslconfig e l'inoltro).
$ErrorActionPreference = 'Stop'
$cfg = "$env:USERPROFILE\.wslconfig"
$wslVm = '{40E0AC32-46A5-438A-A0B2-2B479E8F2E90}'   # VMCreatorId di WSL per il firewall Hyper-V
Copy-Item $cfg "$cfg.prima" -Force
$testo = Get-Content $cfg -Raw
if ($testo -notmatch 'networkingMode') {
  $testo = $testo -replace '\[wsl2\]', "[wsl2]`nnetworkingMode=mirrored"
} else {
  $testo = $testo -replace 'networkingMode\s*=\s*\w+', 'networkingMode=mirrored'
}
Set-Content $cfg $testo -NoNewline
"1. .wslconfig aggiornato (copia in .wslconfig.prima)"
netsh interface portproxy delete v4tov4 listenaddress=0.0.0.0 listenport=8080 2>$null | Out-Null
"2. inoltro 8080 rimosso (in mirrored farebbe conflitto)"
if (-not (Get-NetFirewallHyperVRule -Name 'elParet-8080' -ErrorAction SilentlyContinue)) {
  New-NetFirewallHyperVRule -Name 'elParet-8080' -DisplayName 'elParet 8080 (WSL mirrored)' -Direction Inbound `
    -VMCreatorId $wslVm -Protocol TCP -LocalPorts 8080 -Action Allow | Out-Null
}
"3. regola del firewall Hyper-V per la porta 8080 presente"
"4. fermo WSL (tutti i container)..."
wsl --shutdown
Start-Sleep -Seconds 8
"5. riavvio Docker e i container..."
wsl -d Ubuntu -u bruno -- bash -lc 'cd ~/progetti/goocr && docker compose up -d 2>&1 | tail -1 && hostname -I'
"6. attendo il web (fino a 10 minuti; ogni 30 s lo stato visto da dentro WSL e da Windows)..."
$ok = $false
foreach ($i in 1..20) {
  Start-Sleep -Seconds 30
  $dentro = (wsl -d Ubuntu -u bruno -- bash -lc 'curl -s -m 5 -o /dev/null -w "%{http_code}" http://localhost:8080/login/; echo " web=$(docker inspect -f {{.State.Health.Status}} goocr-web-1 2>/dev/null)"') -join ''
  $fuori = 'no'
  try { $r = Invoke-WebRequest -UseBasicParsing -TimeoutSec 5 'http://localhost:8080/login/'; $fuori = $r.StatusCode } catch {}
  "   $($i*30) s: dentro WSL -> $dentro | da Windows localhost -> $fuori"
  if ("$fuori" -eq '200') { $ok = $true; break }
  if ($dentro -like '200*' -and $i -ge 4) {
    "   DIAGNOSI: dentro WSL il web risponde ma Windows non vede la porta 8080 di Docker in modalita' mirrored."
    "   Non e' un problema di lentezza: annullare con rete_mirrored_annulla.ps1 e restare con l'inoltro."
    exit 2
  }
}
if (-not $ok) { "il web non risponde neppure dentro WSL dopo 10 minuti: controllare 'docker compose ps' e 'docker logs goocr-web-1'; per tornare indietro: rete_mirrored_annulla.ps1"; exit 1 }
$ip = (Get-NetIPConfiguration | ? { $_.IPv4DefaultGateway } | select -First 1).IPv4Address.IPAddress
try { $r = Invoke-WebRequest -UseBasicParsing -TimeoutSec 8 "http://$ip:8080/login/"; "7. OK: dalla rete locale usare http://$ip:8080/ (risponde $($r.StatusCode))" }
catch { "7. localhost va ma http://$ip:8080/ no: controllare il firewall Hyper-V (Get-NetFirewallHyperVRule -Name elParet-8080) o annullare con rete_mirrored_annulla.ps1" }
