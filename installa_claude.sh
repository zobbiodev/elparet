#!/bin/bash
# goocr: installa lo scambio rapido con Claude (abbonamento, senza API). Da lanciare in ~/progetti/goocr
set -e
cd ~/progetti/goocr
rm -f goocr_claude/claude_ocr.py   # residuo della versione con API, se presente
rm -f installa_claude.sh.bak

grep -q "goocr_claude" override/settings.py || cat >> override/settings.py <<'PY'

# goocr: scambio rapido con Claude
INSTALLED_APPS += ['goocr_claude']
PY

docker compose config --quiet
docker compose up -d
echo "Attendo l'avvio..."; sleep 30

# rimuove l'eventuale modello "Claude" creato dalla versione con API
docker compose exec -T web python manage.py shell -c "from core.models import OcrModel; print('modelli Claude rimossi:', OcrModel.objects.filter(name='Claude', file_size=0).delete()[0])"
docker compose exec -T web python -c "import urllib.request as u; r=u.urlopen('http://localhost:8000/goocr/claude/'); print('pagina /goocr/claude/ OK', r.status)" || true
echo "Fatto: apri http://localhost:8080/goocr/claude/"
