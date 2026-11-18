"""elParet: riceve le pagine di un registro di Antenati scaricate DAL BROWSER dell'utente e le mette nel lotto.

Perché così: né il server né una pagina di elParet possono leggere le immagini (il server dei file, dam-antenati, è dietro Cloudflare e dà 403
a chi non arriva dal sito Antenati). Lo può fare solo il preferito «Scarica registri», che gira sul sito Antenati: manda le pagine alla finestra
«Ricevo da Antenati» di elParet (ricevi_da_antenati.js, messaggio tra finestre), che le invia qui una alla volta (POST autenticato con la sessione
dell'utente). Qui le pagine si accumulano in una cartella temporanea del lotto; quando ci sono tutte si
compone lo zip con il nome che il lotto riconosce (<registro>_pag1-N.zip) e si scrive accanto un file .json con archivio, fondo,
segnatura e link del registro (il lotto lo legge per i metadati). Si riprende da dove si era arrivati: stato_registro dice quali pagine ci sono già.
Nessun dato lascia elParet: le immagini vanno dal portale al browser e dal browser al server dell'utente."""
import json
import logging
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


def _gia(user, cart, nome, tot):
    """Il registro è già completo: in attesa di importazione nel lotto (cartella o zip), oppure già importato come documento di elParet."""
    in_attesa = next((f for f in sorted(os.listdir(cart)) if f.startswith(nome + '_pag') and (f.lower().endswith('.zip') or os.path.isdir(os.path.join(cart, f)))), '')
    if in_attesa:
        return in_attesa
    from .archivio import _documenti
    return next(iter(_documenti(user).filter(name=f'{nome}_pag1-{tot}').values_list('name', flat=True)[:1]), '')


def _presenti(parti, nome):
    """Pagine già a posto: scaricate (jpg) oppure saltate perché il portale non le dà (marcatore .salta)."""
    if not os.path.isdir(parti):
        return []
    rx = re.compile(re.escape(nome) + r'_pag(\d+)\.(jpg|salta)$')
    return sorted({int(m.group(1)) for m in (rx.match(f) for f in os.listdir(parti)) if m})


def _saltate(parti, nome):
    if not os.path.isdir(parti):
        return []
    rx = re.compile(re.escape(nome) + r'_pag(\d+)\.salta$')
    return sorted(int(m.group(1)) for m in (rx.match(f) for f in os.listdir(parti)) if m)


@login_required
def stato_registro(request):
    """Cosa c'è già sul server per questo registro: lo zip finito, oppure le pagine già ricevute."""
    try:
        ark, nome, tot = _valida(request.GET)
    except ValueError as e:
        return JsonResponse({'errore': str(e)}, status=400)
    cart = _cartella(request.user)
    pronto = _gia(request.user, cart, nome, tot)
    return JsonResponse({'pronto': pronto, 'presenti': [] if pronto else _presenti(os.path.join(cart, DIR_PARTI, ark), nome)})


@login_required
def pagina(request):
    """Riceve una pagina (JPEG), oppure la segnalazione di una pagina che il portale non dà (salta=1). Alla pagina che completa
    il registro compone il registro nel lotto: le pagine saltate restano fuori e sono scritte nei metadati."""
    if request.method != 'POST':
        raise Http404
    try:
        ark, nome, tot = _valida(request.POST)
        n = int(request.POST.get('n'))
        if not 1 <= n <= tot:
            raise ValueError('pagina fuori dal registro')
    except (TypeError, ValueError) as e:
        return JsonResponse({'errore': str(e) or 'dati non validi'}, status=400)
    cart = _cartella(request.user)
    pronto = _gia(request.user, cart, nome, tot)
    if pronto:
        return JsonResponse({'zip': pronto, 'presenti': tot})
    parti = os.path.join(cart, DIR_PARTI, ark)
    os.makedirs(parti, exist_ok=True)
    if request.POST.get('salta'):
        open(os.path.join(parti, f'{nome}_pag{n:03d}.salta'), 'w').close()
        logging.getLogger('goocr').warning('goocr: pagina %s del registro %s saltata: il portale non la restituisce', n, ark)
    else:
        f = request.FILES.get('file')
        if f is None or f.size > MAX_BYTE:
            return JsonResponse({'errore': 'immagine mancante o troppo grande'}, status=400)
        dati = f.read()
        if not dati.startswith(b'\xff\xd8'):
            inizio = re.sub(rb'[^\x20-\x7e]+', b' ', dati[:80]).decode('ascii', 'replace').strip()
            logging.getLogger('goocr').warning('goocr: pagina %s del registro %s rifiutata: %d byte, inizio %r', n, ark, len(dati), inizio)
            return JsonResponse({'errore': f'non è un JPEG ({len(dati)} byte' + (f', inizia con «{inizio}»' if inizio else '') + ')'}, status=400)
        if b'\xff\xd9' not in dati[-32:]:
            return JsonResponse({'errore': f'JPEG troncato ({len(dati)} byte, manca la fine del file)'}, status=400)
        percorso = os.path.join(parti, _nome_pag(nome, n))
        with open(percorso + '.part', 'wb') as out:
            out.write(dati)
        os.replace(percorso + '.part', percorso)
    presenti = _presenti(parti, nome)
    if len(presenti) < tot:
        return JsonResponse({'zip': '', 'presenti': len(presenti)})
    # registro completo: la cartella di pagine diventa il registro da importare (niente zip), con accanto il .json dei metadati e del comune
    from . import antenati_import
    from .models import RegistroAntenati
    nome_reg = f'{nome}_pag1-{tot}'
    finale = os.path.join(cart, nome_reg)
    try:
        meta = json.loads(request.POST.get('meta') or '{}')
    except ValueError:
        meta = {}
    saltate = _saltate(parti, nome)
    meta = {k: str(meta.get(k) or '')[:300] for k in ('archivio', 'fondo', 'segnatura', 'ark', 'link', 'comune') if meta.get(k)}
    if saltate:
        meta['pagine_saltate'] = ', '.join(str(x) for x in saltate)
    o = RegistroAntenati.objects.filter(ark=ark).first()
    localita = (o.localita if o else '') or meta.get('comune', '')
    meta['progetto'] = antenati_import.progetto_per(request.user, localita, nome.split('_')[0])
    for m in glob_marcatori(parti, nome):
        os.remove(m)
    with open(finale + '.json', 'w', encoding='utf-8') as m:
        json.dump(meta, m, ensure_ascii=False)
    os.replace(parti, finale)
    if o:
        o.tot_pagine = tot
        o.save(update_fields=['tot_pagine'])
    importazione = antenati_import.avvia_se_serve(request.user)
    return JsonResponse({'zip': nome_reg, 'presenti': tot, 'saltate': saltate, 'progetto': meta['progetto'], 'importazione': importazione})


def glob_marcatori(parti, nome):
    if not os.path.isdir(parti):
        return []
    return [os.path.join(parti, f) for f in os.listdir(parti) if f.startswith(nome + '_pag') and f.endswith('.salta')]
