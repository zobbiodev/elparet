"""Prova di un registro di fase con il client di test Django (nessun browser):
  docker compose exec -T web python manage.py shell < strumenti/test_fase.py
Cambiare CH (chiave della fase) e il nome del registro cercato (name__icontains)."""
import json, time
from django.test import Client
from django.contrib.auth import get_user_model
from core.models import Document
u = get_user_model().objects.filter(is_superuser=True).first()
c = Client(); c.force_login(u)
nome = "Battesimi"   # parte del nome del registro; se non trovato, il primo
d = (Document.objects.filter(name__icontains=nome).first() if nome else None) or Document.objects.first()
CH = "tra"
print('doc', d.pk, d.name, 'project', d.project_id)
r = c.get(f'/goocr/claude/fase/{CH}/'); print('pagina', r.status_code, len(r.content), 'fs-livello' in r.content.decode())
r = c.get(f'/goocr/claude/fase/{CH}/registri.json?comune={d.project_id}'); print('registri', r.status_code, [x for x in r.json()['registri'] if x['id']==d.pk])
for liv, lim in (('riga', 5000), ('riga', 0), ('pagina', 5000)):
    t = time.time(); r = c.get(f'/goocr/claude/fase/{CH}/righe.json?comune={d.project_id}&registro={d.pk}&livello={liv}&limite={lim}')
    j = r.json(); print(liv, lim, r.status_code, 'righe', len(j['righe']), 'altre', j.get('altre'), 'secondi', j['secondi'], 'tot', round(time.time()-t,2), 'gruppi', [len(j[k]) for k in ('colonne_input','colonne_parametri','colonne_output')])
    print('   es.', json.dumps(j['righe'][0], ensure_ascii=False)[:300] if j['righe'] else '-')
