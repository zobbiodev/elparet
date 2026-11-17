"""elParet: riceve le pagine di un registro di Antenati scaricate DAL BROWSER dell'utente e le mette nel lotto.

Perché così: né il server né una pagina di elParet possono leggere le immagini (il server dei file, dam-antenati, è dietro Cloudflare e dà 403
a chi non arriva dal sito Antenati). Lo può fare solo il preferito «Scarica registri», che gira sul sito Antenati: manda le pagine alla finestra
«Ricevo da Antenati» di elParet (ricevi_da_antenati.js, messaggio tra finestre), che le invia qui una alla volta (POST autenticato con la sessione
dell'utente). Qui le pagine si accumulano in una cartella temporanea del lotto; quando ci sono tutte si
compone lo zip con il nome che il lotto riconosce (<registro>_pag1-N.zip) e si scrive accanto un file .json con archivio, fondo,
segnatura e link del registro (il lotto lo legge per i metadati). Si riprende da dove si era arrivati: stato_registro dice quali pagine ci sono già.
Nessun dato lascia elParet: le immagini vanno dal portale al browser e dal browser al server dell'utente."""
import json
import os
import re
import shutil
import zipfile

from django.contrib.auth.decorators import login_required
from django.http import Http404, JsonResponse

DIR_PARTI = 'antenati_parti'
MAX_PAGINE = 5000
MAX_BYTE = 60 * 1024 * 1024
_RX_ARK = re.compile(r'^an_ua\d+$')
_RX_NOME = re.compile(r'^[\w\sÀ-ÿ.-]{3,200}$')


def _cartella(user):
    from .lotto import _cartella as cartella_lotto
    return cartella_lotto(user)


def _valida(g):
    """(ark, nome, tot) validati o ValueError: il nome diventa un nome di file, quindi niente percorsi."""
    ark, nome = str(g.get('ark') or ''), str(g.get('nome') or '').strip()
    try:
        tot = int(g.get('tot'))
    except (TypeError, ValueError):
        raise ValueError('numero di pagine non valido')
    if not _RX_ARK.match(ark):
        raise ValueError('codice del registro non valido')
    if not _RX_NOME.match(nome) or '..' in nome:
        raise ValueError('nome del registro non valido')
    if not 1 <= tot <= MAX_PAGINE:
        raise ValueError('numero di pagine non valido')
    return ark, nome, tot


def _nome_pag(nome, n):
    return f'{nome}_pag{n:03d}.jpg'


def _zip_pronto(cart, nome):
    return next((f for f in sorted(os.listdir(cart)) if f.startswith(nome + '_pag') and f.lower().endswith('.zip')), '')


def _presenti(parti, nome):
    if not os.path.isdir(parti):
        return []
    rx = re.compile(re.escape(nome) + r'_pag(\d+)\.jpg$')
    return sorted(int(m.group(1)) for m in (rx.match(f) for f in os.listdir(parti)) if m)


@login_required
def stato_registro(request):
    """Cosa c'è già sul server per questo registro: lo zip finito, oppure le pagine già ricevute."""
    try:
        ark, nome, tot = _valida(request.GET)
    except ValueError as e:
        return JsonResponse({'errore': str(e)}, status=400)
    cart = _cartella(request.user)
    pronto = _zip_pronto(cart, nome)
    return JsonResponse({'pronto': pronto, 'presenti': [] if pronto else _presenti(os.path.join(cart, DIR_PARTI, ark), nome)})


@login_required
def pagina(request):
    """Riceve una pagina (JPEG). Alla pagina che completa il registro compone lo zip nel lotto."""
    if request.method != 'POST':
        raise Http404
    try:
        ark, nome, tot = _valida(request.POST)
        n = int(request.POST.get('n'))
        if not 1 <= n <= tot:
            raise ValueError('pagina fuori dal registro')
    except (TypeError, ValueError) as e:
        return JsonResponse({'errore': str(e) or 'dati non validi'}, status=400)
    f = request.FILES.get('file')
    if f is None or f.size > MAX_BYTE:
        return JsonResponse({'errore': 'immagine mancante o troppo grande'}, status=400)
    dati = f.read()
    if not dati.startswith(b'\xff\xd8'):
        return JsonResponse({'errore': 'non è un JPEG'}, status=400)
    cart = _cartella(request.user)
    pronto = _zip_pronto(cart, nome)
    if pronto:
        return JsonResponse({'zip': pronto, 'presenti': tot})
    parti = os.path.join(cart, DIR_PARTI, ark)
    os.makedirs(parti, exist_ok=True)
    percorso = os.path.join(parti, _nome_pag(nome, n))
    with open(percorso + '.part', 'wb') as out:
        out.write(dati)
    os.replace(percorso + '.part', percorso)
    presenti = _presenti(parti, nome)
    if len(set(presenti)) < tot:
        return JsonResponse({'zip': '', 'presenti': len(presenti)})
    # registro completo: zip nel lotto (scritto in un file temporaneo e rinominato: il lotto non vede mai uno zip a metà)
    file = f'{nome}_pag1-{tot}.zip'
    destinazione = os.path.join(cart, file)
    with zipfile.ZipFile(destinazione + '.part', 'w', zipfile.ZIP_STORED) as z:
        for k in range(1, tot + 1):
            z.write(os.path.join(parti, _nome_pag(nome, k)), _nome_pag(nome, k))
    try:                                                      # metadati veri del registro (il lotto non li ricava dal nome)
        meta = json.loads(request.POST.get('meta') or '{}')
        meta = {k: str(meta.get(k) or '')[:300] for k in ('archivio', 'fondo', 'segnatura', 'ark', 'link', 'comune') if meta.get(k)}
        if meta:
            with open(os.path.join(cart, f'{nome}_pag1-{tot}.json'), 'w', encoding='utf-8') as m:
                json.dump(meta, m, ensure_ascii=False)
    except ValueError:
        pass
    os.replace(destinazione + '.part', destinazione)
    shutil.rmtree(parti, ignore_errors=True)
    from .models import RegistroAntenati
    RegistroAntenati.objects.filter(ark=ark).update(tot_pagine=tot)      # il manifest ha dato il numero esatto di pagine
    return JsonResponse({'zip': file, 'presenti': tot})
