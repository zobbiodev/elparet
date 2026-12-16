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


def _documenti_con_nome(user, nome_doc):
    """[(nome, ark o '')] dei documenti con quel nome: l'ark viene dal metadato «Link Antenati»."""
    from core.models import DocumentMetadata
    from .archivio import _documenti
    pks = list(_documenti(user).filter(name=nome_doc).values_list('pk', flat=True))
    ark = {d: (re.findall(r'an_ua\d+', v or '') or [''])[-1] for d, v in
           DocumentMetadata.objects.filter(document__in=pks, key__name='Link Antenati').values_list('document_id', 'value')}
    return [(nome_doc, ark.get(d, '')) for d in dict.fromkeys(pks)]


def _in_attesa(cart, nome):
    """[(file, ark o '')] dei registri completi che aspettano l'importazione nel lotto, con l'ark letto dal .json accanto."""
    r = []
    for f in sorted(os.listdir(cart)):
        if not (f.startswith(nome + '_pag') and (f.lower().endswith('.zip') or os.path.isdir(os.path.join(cart, f)))):
            continue
        try:
            with open(os.path.join(cart, re.sub(r'\.zip$', '', f, flags=re.I) + '.json'), encoding='utf-8') as m:
                r.append((f, str(json.load(m).get('ark') or '')))
        except (OSError, ValueError, AttributeError):
            r.append((f, ''))
    return r


_RX_PARTE = re.compile(r'^\W*(parte\s+\w+|suppl\.?\s*\w+|(?:seconda|terza)\s+copia)\b', re.I)


def _nome_unico(user, cart, ark, nome, tot):
    """Il nome del registro, distinto da quello dei gemelli. Il nome del portale è solo comune, anno e tipo: «Parte 1» e «Parte 2», o il
    supplemento, hanno lo stesso, e il secondo risultava «già in elParet» senza essere mai scaricato. Se nel catalogo c'è un gemello si
    aggiunge la parte; se il nome è comunque occupato da un altro ark si aggiunge il codice del registro."""
    from core.models import DocumentMetadata
    from .archivio import _documenti
    from .models import RegistroAntenati
    # già importato (anche con il vecchio nome, prima che si aggiungesse la parte): il nome resta quello
    mio = DocumentMetadata.objects.filter(key__name='Link Antenati', value__endswith='/' + ark, document__in=_documenti(user).values('pk'),
                                          document__name__startswith=nome, document__name__endswith=f'_pag1-{tot}').values_list('document__name', flat=True).first()
    if mio:
        return mio[:-len(f'_pag1-{tot}')]
    o = RegistroAntenati.objects.filter(ark=ark).first()
    if o and RegistroAntenati.objects.filter(localita=o.localita, titolo=o.titolo, conservato=o.conservato).exclude(ark=ark).exists():
        m = _RX_PARTE.match(o.fondo or '')
        if m:
            nome += '_' + re.sub(r'\W+', '_', m.group(1))
    altri = [a for _, a in _documenti_con_nome(user, f'{nome}_pag1-{tot}') + _in_attesa(cart, nome)]
    if any(a and a != ark for a in altri):
        nome += '_reg' + ark[len('an_ua'):]
    return nome


def _gia(user, cart, nome, tot):
    """Il registro (nome già reso unico) è completo: in attesa nel lotto, oppure già importato come documento di elParet."""
    trovati = _in_attesa(cart, nome) or _documenti_con_nome(user, f'{nome}_pag1-{tot}')
    return trovati[0][0] if trovati else ''


def _pagine(parti, estensioni):
    """La cartella è di un solo registro (ha il nome dell'ark): conta il numero di pagina, non il nome davanti."""
    if not os.path.isdir(parti):
        return []
    rx = re.compile(r'_pag(\d+)\.(%s)$' % estensioni)
    return sorted({int(m.group(1)) for m in (rx.search(f) for f in os.listdir(parti)) if m})


def _presenti(parti):
    """Pagine già a posto: scaricate (jpg) oppure saltate perché il portale non le dà (marcatore .salta)."""
    return _pagine(parti, 'jpg|salta')


def _saltate(parti):
    return _pagine(parti, 'salta')


@login_required
def stato_registro(request):
    """Cosa c'è già sul server per questo registro: lo zip finito, oppure le pagine già ricevute."""
    try:
        ark, nome, tot = _valida(request.GET)
    except ValueError as e:
        return JsonResponse({'errore': str(e)}, status=400)
    cart = _cartella(request.user)
    nome = _nome_unico(request.user, cart, ark, nome, tot)
    pronto = _gia(request.user, cart, nome, tot)
    return JsonResponse({'pronto': pronto, 'presenti': [] if pronto else _presenti(os.path.join(cart, DIR_PARTI, ark))})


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
    nome = _nome_unico(request.user, cart, ark, nome, tot)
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
    presenti = _presenti(parti)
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
    saltate = _saltate(parti)
    meta = {k: str(meta.get(k) or '')[:300] for k in ('archivio', 'fondo', 'segnatura', 'ark', 'link', 'comune') if meta.get(k)}
    if saltate:
        meta['pagine_saltate'] = ', '.join(str(x) for x in saltate)
    o = RegistroAntenati.objects.filter(ark=ark).first()
    localita = (o.localita if o else '') or meta.get('comune', '')
    meta['progetto'] = antenati_import.progetto_per(request.user, localita, nome.split('_')[0])
    for m in glob_marcatori(parti):
        os.remove(m)
    with open(finale + '.json', 'w', encoding='utf-8') as m:
        json.dump(meta, m, ensure_ascii=False)
    os.replace(parti, finale)
    if o:
        o.tot_pagine = tot
        o.save(update_fields=['tot_pagine'])
    importazione = antenati_import.avvia_se_serve(request.user)
    return JsonResponse({'zip': nome_reg, 'presenti': tot, 'saltate': saltate, 'progetto': meta['progetto'], 'importazione': importazione})


def glob_marcatori(parti):
    if not os.path.isdir(parti):
        return []
    return [os.path.join(parti, f) for f in os.listdir(parti) if f.endswith('.salta')]
