"""elParet: autopilota dell'addestramento (R6). Spento di default.

Regole decise:
- lavora solo in locale: nessuna chiamata all'Oracolo;
- il confronto dei modelli è con i riferimenti: trascrizione Oracolo e correzioni a mano («Manuale - …»);
- un modello nuovo diventa predefinito in automatico solo se fa meno errori del predefinito attuale.

Lo stato sta in un file JSON nella cartella media, così resta anche dopo un riavvio del container.
"""
import json
import os
import time

from django.conf import settings

SOGLIA_PAGINE = 10       # pagine nuove (con riferimenti) prima di un nuovo addestramento
ETICHETTA = 'Autopilota'


def _percorso():
    return os.path.join(settings.MEDIA_ROOT, 'elparet_autopilota.json')


def stato():
    try:
        with open(_percorso(), encoding='utf-8') as f:
            s = json.load(f)
    except (OSError, ValueError):
        s = {}
    s.setdefault('attivo', False)
    s.setdefault('predefinito', None)
    s.setdefault('pagine_addestrate', 0)
    s.setdefault('storico', [])
    return s


def _salva(s):
    tmp = _percorso() + '.part'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(s, f, ensure_ascii=False, indent=1)
    os.replace(tmp, _percorso())


def imposta(attivo):
    s = stato()
    s['attivo'] = bool(attivo)
    s['storico'].insert(0, {'quando': time.strftime('%d/%m %H:%M'),
                            'evento': 'acceso' if attivo else 'spento'})
    s['storico'] = s['storico'][:50]
    _salva(s)
    return s


def decide(ris, predefinito):
    """ris: confronto dei modelli, dal migliore (vedi addestra._confronto). Restituisce (nome da promuovere, motivo)."""
    if not ris:
        return None, 'nessun modello confrontato'
    migliore = ris[0]
    if predefinito is None:
        return migliore[1], f'primo modello di riferimento ({migliore[0]:.2f}% di errore)'
    attuale = next((r for r in ris if r[1] == predefinito), None)
    if attuale is None:
        return None, f'{predefinito} non è ancora stato confrontato su tutte le pagine di prova'
    if migliore[1] == predefinito:
        return None, f'{predefinito} è già il migliore'
    if migliore[0] < attuale[0]:
        return migliore[1], f'{migliore[1]} fa {migliore[0]:.2f}% di errore, {predefinito} {attuale[0]:.2f}%'
    return None, f'nessun modello batte {predefinito} ({attuale[0]:.2f}% di errore)'


def html_interruttore(s, token):
    """Riquadro dell'interruttore, per la pagina Addestramento."""
    import html as h
    on = s['attivo']
    pred = h.escape(s['predefinito'] or 'nessuno')
    return ('<div class="box"><b>Autopilota</b> ' + ('<span class="pill uso">acceso</span>' if on else 'spento') +
            f' · modello predefinito: {pred}. Lavora solo in locale (nessuna chiamata all\'Oracolo); '
            'un modello nuovo diventa predefinito solo se fa meno errori di quello attuale, '
            'confrontando con l\'Oracolo e con le correzioni a mano.'
            f'<form method="post" style="margin-top:6px"><input type="hidden" name="csrfmiddlewaretoken" value="{token}">'
            f'<input type="hidden" name="azione" value="autopilota">'
            f'<input type="hidden" name="acceso" value="{"" if on else "1"}">'
            f'<button>{"Spegni l\'autopilota" if on else "Accendi l\'autopilota"}</button></form></div>')


def _utente():
    from django.contrib.auth import get_user_model
    return get_user_model().objects.filter(is_superuser=True).order_by('pk').first()


def passo():
    """Un giro dell'autopilota. Acceso: valuta l'ultimo modello, poi avvia un nuovo addestramento se servono.
    Non fa nulla quando è spento. Restituisce una frase di stato (per il registro)."""
    from django.core.cache import cache
    from core.models import LineTranscription, OcrModel, Transcription, DocumentPart
    from core.tasks import transcribe
    from . import gpu
    from .addestra import _chiave, _confronto, _pagine_claude, lancia_addestramento
    s = stato()
    if not s['attivo']:
        return 'spento'
    user = _utente()
    if user is None:
        return 'nessun utente amministratore'
    prove = cache.get(_chiave(user)) or []
    ultima = prove[0] if prove else None
    # 1) l'ultimo modello: quando il training è finito, lo provo sulle pagine di prova
    if ultima and not ultima.get('valutata') and ultima.get('modello'):
        nome = ultima['modello']
        m = OcrModel.objects.filter(name=nome).exclude(file='').first()
        if m is None or gpu.addestramento_in_corso():
            return f'{nome}: addestramento in corso'
        if not ultima.get('trascritta'):
            for pk in ultima['parti']:
                pg = DocumentPart.objects.select_related('document').get(pk=pk)
                t, _ = Transcription.objects.get_or_create(document=pg.document, name=f'kraken:{m.name}', archived=False)
                transcribe.si(instance_pks=[pg.pk], model_pk=m.pk, user_pk=user.pk, transcription_pk=t.pk).apply_async()
            ultima['trascritta'] = True
            cache.set(_chiave(user), prove[:10], timeout=None)
            return f'{nome}: trascrizione delle pagine di prova avviata'
        fatte = LineTranscription.objects.filter(line__document_part_id__in=ultima['parti'],
                                                 transcription__name=f'kraken:{m.name}').exclude(content='').count()
        totale = sum(DocumentPart.objects.get(pk=pk).lines.count() for pk in ultima['parti'])
        if totale and fatte < 0.8 * totale:
            return f'{nome}: prova in corso ({fatte}/{totale} righe)'
        ris, _, _ = _confronto(ultima['parti'])
        da_promuovere, motivo = decide(ris, s['predefinito'])
        if da_promuovere:
            s['predefinito'] = da_promuovere
        s['storico'].insert(0, {'quando': time.strftime('%d/%m %H:%M'), 'evento': 'valutato', 'dettaglio': motivo})
        s['storico'] = s['storico'][:50]
        ultima['valutata'] = True
        cache.set(_chiave(user), prove[:10], timeout=None)
        _salva(s)
        return f'{nome}: {motivo}'
    # 2) nuovo addestramento solo se non c'è niente in corso (né addestramento né coda di segmentazione)
    if gpu.addestramento_in_corso():
        return 'addestramento in corso'
    from .lotto import _stato_lotto
    if _stato_lotto(user)['attivo']:
        return 'coda dei registri in corso: aspetto'
    from .addestra import pagine_coerenti
    pagine, _esclusi = pagine_coerenti(_pagine_claude(user, 5, True))
    nuove = len(pagine) - s['pagine_addestrate']
    if nuove < SOGLIA_PAGINE:
        return f'nessuna pagina nuova ({nuove} su {SOGLIA_PAGINE})'
    nome = 'Autopilota-' + time.strftime('%Y%m%d-%H%M')
    prove, msg = lancia_addestramento(user, pagine, '', nome, 10, None, prove)
    prove[0]['modello'] = nome
    cache.set(_chiave(user), prove[:10], timeout=None)
    s['pagine_addestrate'] = len(pagine)
    s['storico'].insert(0, {'quando': time.strftime('%d/%m %H:%M'), 'evento': 'addestramento avviato', 'dettaglio': nome})
    s['storico'] = s['storico'][:50]
    _salva(s)
    return f'addestramento {nome} avviato'
