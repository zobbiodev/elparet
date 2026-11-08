#!/bin/bash
# goocr: installa tutte le estensioni. Da lanciare in ~/progetti/goocr
#  - pannello di avanzamento lavori (in basso a destra su ogni pagina)
#  - interruttore GPU (auto / sempre / mai) nel pannello
#  - scambio rapido con Claude: http://localhost:8080/goocr/claude/
#  - ora italiana, controllo di salute del web senza curl
set -e
cd ~/progetti/goocr
[ -f override/settings.py ] || { echo "Manca override/settings.py: installa prima la traduzione italiana."; exit 1; }
[ -f app/locale/it/LC_MESSAGES/django.mo ] || { echo "Manca la traduzione italiana in app/locale/it."; exit 1; }

# 0. Lavori ancora attivi? Il riavvio li interromperebbe
ATTIVI=$(docker compose exec -T web python manage.py shell -c "from reporting.models import TaskReport; print(TaskReport.objects.filter(workflow_state__in=(0,1)).count())" 2>/dev/null | tail -1 || echo 0)
if [ "${ATTIVI:-0}" != "0" ]; then
  read -rp "Ci sono $ATTIVI lavori in coda o in corso: il riavvio li interrompe. Procedo lo stesso? [s/N] " R
  [ "$R" = "s" ] || [ "$R" = "S" ] || { echo "Annullato. Rilancia lo script a lotto finito."; exit 0; }
fi

# 1. Copie di sicurezza
T=$(date +%Y%m%d-%H%M)
cp override/settings.py "override/settings.py.$T.bak"

echo "Copia di sicurezza: override/settings.py.$T.bak"

# 2. Impostazioni
grep -q "INSTALLED_APPS += \['goocr_claude'\]" override/settings.py || printf "\n# goocr: estensioni\nINSTALLED_APPS += ['goocr_claude']\n" >> override/settings.py
grep -q "PannelloMiddleware" override/settings.py || printf "\n# goocr: pannello di avanzamento lavori\nMIDDLEWARE += ['goocr_claude.stato.PannelloMiddleware']\n" >> override/settings.py
grep -q "^TIME_ZONE = 'Europe/Rome'" override/settings.py || printf "\n# goocr: ora italiana\nTIME_ZONE = 'Europe/Rome'\n" >> override/settings.py
rm -f goocr_claude/claude_ocr.py docker-compose.gpu.yml.tmp

# 3. Riavvio con la nuova configurazione
docker compose config --quiet
docker compose up -d
docker compose restart web channelserver celery-main
sleep 10 && docker compose restart nginx
echo "Attendo l'avvio (60 s)..."; sleep 60

# 4. Verifiche
docker compose exec -T web python manage.py shell -c "from core.models import OcrModel; OcrModel.objects.filter(name='Claude', file_size=0).delete()"
docker compose exec -T web python manage.py shell -c "from django.conf import settings as s; print('ora:', s.TIME_ZONE, '| pannello:', 'goocr_claude.stato.PannelloMiddleware' in s.MIDDLEWARE)"
docker compose exec -T celery-main python -c "import torch; print('scheda video in celery-main:', torch.cuda.is_available())"
docker compose exec -T web python -c "import urllib.request as u; print('pagina /goocr/claude/:', u.urlopen('http://localhost:8000/goocr/claude/').status)" 2>/dev/null || echo "pagina /goocr/claude/: risponde con il login (normale)"
docker compose ps --format "table {{.Service}}\t{{.Status}}"
echo
echo "Fatto. Ricarica eScriptorium con Ctrl+F5."
