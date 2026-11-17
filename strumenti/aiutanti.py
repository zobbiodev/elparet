"""Crea gli account di chi aiuta dalla rete locale (pagina /goocr/claude/lavora/ e correzione).
Lanciare con:  NOMI="anna luca" docker compose exec -T -e NOMI web python manage.py shell < strumenti/aiutanti.py
- gruppo «aiutanti»: tutti i progetti e i registri dell'amministratore sono condivisi con il gruppo (eScriptorium
  mostra a un utente solo ciò che possiede o che gli è condiviso);
- un utente non amministratore per nome, password provvisoria uguale al nome (da cambiare in /profile/);
- rilanciabile: non duplica nulla, aggiunge solo i nomi nuovi e le condivisioni mancanti."""
import os
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from core.models import Document, Project

U = get_user_model()
gruppo, _ = Group.objects.get_or_create(name='aiutanti')
admin = U.objects.filter(is_superuser=True).order_by('pk').first()
np = nd = 0
for p in Project.objects.filter(owner=admin):
    if not p.shared_with_groups.filter(pk=gruppo.pk).exists():
        p.shared_with_groups.add(gruppo); np += 1
for d in Document.objects.filter(owner=admin):
    if not d.shared_with_groups.filter(pk=gruppo.pk).exists():
        d.shared_with_groups.add(gruppo); nd += 1
print(f'gruppo «aiutanti»: condivisi {np} progetti e {nd} registri nuovi')
for nome in (os.getenv('NOMI') or '').split():
    nome = nome.strip().lower()
    u, creato = U.objects.get_or_create(username=nome, defaults={'is_staff': False, 'is_superuser': False, 'email': f'{nome}@elparet.locale'})   # l'email è unica in eScriptorium
    if creato:
        u.set_password(nome); u.save()
    u.groups.add(gruppo)
    print(f'utente {nome}: {"creato, password provvisoria = " + nome if creato else "già esistente"}')
print('fatto. Accesso: http://<IP-WIFI>:8080/login/ poi /goocr/claude/lavora/')
