#!/bin/sh
# elParet: riavvio totale su richiesta dal sito (v13, R3).
# Avvio sull'host, in sottofondo:
#   nohup strumenti/riavvio_totale.sh >> strumenti/riavvio_totale.log 2>&1 &
# Ogni 10 s controlla il file segnale dentro il contenitore web. Se c'è, lo cancella e riavvia i servizi
# (stessa lista del CLAUDE.md, con tempi massimi). Nessun comando parte senza il segnale.
# Ogni chiamata a docker compose ha un timeout: un client appeso non blocca lo script.
set -u
cd "$(dirname "$0")/.." || exit 1
SEGNALE=/usr/src/app/media/elparet_riavvio.segnale
SERVIZI="${RIAVVIO_SERVIZI:-web channelserver celery-main celery-gpu celery-live celery-low-priority celery-intensive-inference}"

log() { echo "$(date '+%Y-%m-%d %H:%M:%S') $*"; }

log "in ascolto del segnale di riavvio"
while true; do
  if timeout -s KILL 30 docker compose exec -T web test -f "$SEGNALE" 2>/dev/null; then
    timeout -s KILL 30 docker compose exec -T web rm -f "$SEGNALE" 2>/dev/null
    log "richiesta di riavvio totale ricevuta: riavvio dei servizi"
    # shellcheck disable=SC2086
    if timeout -s KILL 600 docker compose restart $SERVIZI; then
      log "riavvio completato"
    else
      log "riavvio: errore o tempo scaduto (codice $?)"
    fi
    timeout -s KILL 60 docker compose ps --format '{{.Service}} {{.Status}}' 2>/dev/null | while read -r riga; do log "  $riga"; done
  fi
  sleep 10
done
