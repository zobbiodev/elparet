# elParet: rende raggiungibile la porta 8080 (nginx in WSL2) dalla rete locale.
# Da lanciare come amministratore in PowerShell dopo ogni riavvio di WSL (l'IP di WSL cambia):
#   powershell -ExecutionPolicy Bypass -File \\wsl.localhost\Ubuntu\home\bruno\progetti\goocr\strumenti\rete_windows.ps1
# Errore noto (17/11): un portproxy 0.0.0.0:8080 -> 127.0.0.1:8080 rimanda a se stesso (ERR_EMPTY_RESPONSE).
$ip = ''
foreach ($i in 1..6) { $ip = (wsl -d Ubuntu -- hostname -I).Trim().Split(' ')[0]; if ($ip) { break }; Start-Sleep -Seconds 5 }
if (-not $ip) { throw 'IP di WSL non trovato (WSL non parte?)' }
netsh interface portproxy delete v4tov4 listenaddress=0.0.0.0 listenport=8080 | Out-Null
netsh interface portproxy add v4tov4 listenaddress=0.0.0.0 listenport=8080 connectaddress=$ip connectport=8080
if (-not (Get-NetFirewallRule -DisplayName 'elParet 8080' -ErrorAction SilentlyContinue)) {
  New-NetFirewallRule -DisplayName 'elParet 8080' -Direction Inbound -Protocol TCP -LocalPort 8080 -Action Allow | Out-Null
}
netsh interface portproxy show v4tov4
"inoltro 8080 -> $ip:8080 attivo"
