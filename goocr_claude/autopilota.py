"""elParet: autopilota dell'addestramento (R6). Spento di default.

Regole decise:
- lavora solo in locale: nessuna chiamata all'Oracolo;
- il confronto dei modelli è con i riferimenti: trascrizione Oracolo e correzioni a mano («Manuale - …»);
- il modello da applicare si sceglie a mano nelle Impostazioni (tendina «Modello dell'autopilota»). L'autopilota non lo
  cambia mai da solo: se un modello addestrato da lui va meglio, lo scrive nello storico e basta (21/11: prima usava
  l'ultimo modello addestrato, anche quelli di prova, e trascriveva tutti i registri con quello).

Lo stato sta in un file JSON nella cartella media, così resta anche dopo un riavvio del container.
"""
import json
import os
import time

from django.conf import settings

SOGLIA_PAGINE = 10       # pagine nuove (con riferimenti), usata solo come informazione
# Righe nuove da Oracolo o da utente prima di un nuovo addestramento. Fonti: studi di fine-tuning HTR
# su 16 e 256 righe (arxiv.org/abs/2503.19546 e arxiv.org/html/2302.06308v2): con 16 righe il guadagno
# comincia, con 256 è di circa il 25-50% di errore in meno. Non è una misura diretta su Kraken.
SOGLIA_RIGHE = 256
TRASCRIZIONE = 'Claude'      # trascrizione dell'Oracolo (come in addestra.py)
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
    s.setdefault('fase', 'lavoro')
    s.setdefault('batch', [])
    s.setdefault('batch_t', 0)
    s.setdefault('righe_addestrate', None)
    s.setdefault('da_indicizzare', False)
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


ULTIMO = '__latest__'   # scelta «latest»: l'ultimo modello di trascrizione addestrato (il comportamento di prima del 21/11)


def imposta_modello(nome):
    """Sceglie il modello dell'autopilota (nome di un OcrModel di trascrizione con file), o nessuno con nome vuoto."""
    s = stato()
    nome = (nome or '').strip() or None
    if nome and nome != ULTIMO and not any(m.name == nome for m in modelli_disponibili()):
        raise ValueError(f'modello {nome} non trovato o senza file')
    if nome != s.get('predefinito'):
        s['predefinito'] = nome
        s['storico'].insert(0, {'quando': time.strftime('%d/%m %H:%M'), 'evento': 'modello scelto a mano',
                                'dettaglio': ('ultimo modello addestrato (latest)' if nome == ULTIMO else nome) or 'nessuno: non trascrive'})
        s['storico'] = s['storico'][:50]
        _salva(s)
    return s


def modelli_disponibili():
    """Modelli di trascrizione con il file presente sul disco, dal più recente."""
    from core.models import OcrModel
    return [m for m in OcrModel.objects.filter(job=OcrModel.MODEL_JOB_RECOGNIZE).exclude(file='').order_by('-pk')
            if os.path.exists(m.file.path)]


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
    pred = h.escape(s['predefinito'] or 'nessuno (sceglilo nelle Impostazioni)')
    return ('<div class="box"><b>Autopilota</b> ' + ('<span class="pill uso">acceso</span>' if on else 'spento') +
            f' · modello: {pred}. Lavora solo in locale (nessuna chiamata all\'Oracolo). '
            'Il modello si sceglie nelle <a href="/goocr/claude/impostazioni/">Impostazioni</a>: l\'autopilota non lo cambia da solo.'
            f'<form method="post" style="margin-top:6px"><input type="hidden" name="csrfmiddlewaretoken" value="{token}">'
            f'<input type="hidden" name="azione" value="autopilota">'
            f'<input type="hidden" name="acceso" value="{"" if on else "1"}">'
            f'<button>{"Spegni l\'autopilota" if on else "Accendi l\'autopilota"}</button></form></div>')


def _utente():
    from django.contrib.auth import get_user_model
    return get_user_model().objects.filter(is_superuser=True).order_by('pk').first()


STATI_SEGMENTATE = (6, 7, 8, 9)
BLOCCO_TRASCRIZIONE = 40      # pagine per giro, così la coda non si riempie
ATTESA_BLOCCO = 3600         # secondi: dopo, il blocco si considera chiuso anche se qualche pagina manca


def _docs(user):
    from core.models import Document
    return Document.objects.for_user(user)


def _modello(s):
    """Il modello scelto nelle Impostazioni, se il suo file c'è. Con la scelta «latest» (ULTIMO) è l'ultimo modello di
    trascrizione addestrato, anche se di prova; altrimenti nessun ripiego."""
    from core.models import OcrModel
    if not s.get('predefinito'):
        return None
    if s['predefinito'] == ULTIMO:
        disponibili = modelli_disponibili()
        return disponibili[0] if disponibili else None
    m = OcrModel.objects.filter(name=s['predefinito']).exclude(file='').first()
    return m if m and os.path.exists(m.file.path) else None


def _righe_riferimento(user):
    """Righe con un riferimento: trascrizione Oracolo o correzione a mano."""
    from django.db.models import Q
    from core.models import LineTranscription
    return (LineTranscription.objects.filter(line__document_part__document__in=_docs(user))
            .filter(Q(transcription__name=TRASCRIZIONE) | Q(transcription__name__startswith='Manuale - '))
            .exclude(content='').count())


def _da_segmentare(user):
    from core.models import DocumentPart
    return DocumentPart.objects.filter(document__in=_docs(user)).exclude(workflow_state__in=STATI_SEGMENTATE)


def _da_trascrivere(user, m):
    from core.models import DocumentPart, LineTranscription
    fatte = LineTranscription.objects.filter(transcription__name=f'kraken:{m.name}').exclude(content='') \
        .values('line__document_part_id')
    # 20/11: escluse le pagine senza righe e quelle già passate da questo modello senza testo: non daranno mai testo,
    # e tenevano la fase di trascrizione aperta per sempre (la segmentazione non ripartiva più)
    from core.models import Line
    from reporting.models import TaskReport
    tentate = TaskReport.objects.filter(method='core.tasks.transcribe', ocr_model=m,
                                        workflow_state=TaskReport.WORKFLOW_STATE_DONE).values('document_part_id')
    con_righe = Line.objects.values('document_part_id')
    # i Battesimi parrocchiali 1738-1816 hanno un'altra scrittura: il modello generale li legge male (20/11: confidenza 0,71)
    return (DocumentPart.objects.filter(document__in=_docs(user), workflow_state__in=STATI_SEGMENTATE, pk__in=con_righe)
            .exclude(document__name__icontains='Battesimi', document__name__contains='1738')
            .exclude(pk__in=fatte).exclude(pk__in=tentate)
            .exclude(pk__in=TaskReport.objects.filter(method='core.tasks.transcribe', done_at__isnull=True, workflow_state__in=(0, 1)).values('document_part_id')))


def _fase_lavoro(user, m):
    """Fase 1: segmenta tutte le immagini che mancano (con la coda del lotto, in tutti i comuni).
    SOSPESA il 20/11: il recupero del lotto risegmentava con sovrascrittura pagine già segmentate (righe e testo cancellati
    su 213 pagine). Torna attiva solo dopo che lotto_antenati non tocca più le pagine che hanno righe."""
    return None
    import json
    from types import SimpleNamespace
    from .lotto import lotto_avvia
    if _da_segmentare(user).count() == 0:
        return None
    r = lotto_avvia(SimpleNamespace(method='POST', user=user,
                                    body=json.dumps({'recupera': True, 'modello': m.name}).encode()))
    return 'segmentazione avviata: ' + json.loads(r.content).get('messaggio', '')


def _fase_applica(user, s, m):
    """Fase 2: trascrive le pagine con l'ultimo modello, a blocchi. Restituisce None quando ha finito."""
    from core.models import DocumentPart, Transcription
    from core.tasks import transcribe
    if s.get('batch') and time.time() - s.get('batch_t', 0) < ATTESA_BLOCCO:
        ancora = _da_trascrivere(user, m).filter(pk__in=s['batch']).count()
        if ancora:
            return f'{ancora} pagine ancora in trascrizione con {m.name}'
    todo = list(_da_trascrivere(user, m).values_list('pk', flat=True)[:BLOCCO_TRASCRIZIONE])
    if not todo:
        return None
    from .accodamento import accoda
    for pk in todo:
        pg = DocumentPart.objects.select_related('document').get(pk=pk)
        t, _ = Transcription.objects.get_or_create(document=pg.document, name=f'kraken:{m.name}', archived=False)
        # coda live, senza doppi: la coda default resta alla segmentazione
        accoda(transcribe.si(instance_pks=[pk], model_pk=m.pk, user_pk=user.pk, transcription_pk=t.pk), 'live')
    s['batch'], s['batch_t'], s['da_indicizzare'] = todo, time.time(), True
    _salva(s)
    return f'{len(todo)} pagine inviate a trascrizione con {m.name}'


def _fase_indice(user):
    """Fase 2, fine: l'archivio si aggiorna con le trascrizioni nuove."""
    from .indice import aggiorna
    c, _m, _r = aggiorna(list(_docs(user)), log=lambda *a: None)
    return f'archivio aggiornato: {c} eventi'


def passo():
    """Un giro dell'autopilota. Ciclo: 1) segmenta tutto, 2) applica l'ultimo modello e aggiorna l'archivio,
    3) prova e addestra un modello nuovo, 4) ricomincia. Spento: non fa nulla.
    Restituisce una frase di stato (per il registro)."""
    from django.core.cache import cache
    from core.models import LineTranscription, OcrModel, DocumentPart
    from core.tasks import transcribe  # noqa: F401  (registra il task)
    from . import gpu
    from .addestra import _chiave, _confronto, _pagine_claude, lancia_addestramento, pagine_coerenti
    from .lotto import _stato_lotto
    s = stato()
    if not s['attivo']:
        return 'spento'
    user = _utente()
    if user is None:
        return 'nessun utente amministratore'
    if s.get('righe_addestrate') is None:
        s['righe_addestrate'] = _righe_riferimento(user)   # punto di partenza: nessun addestramento da rifare
        _salva(s)
    # una cosa alla volta: niente se la segmentazione o un addestramento sono in corso
    if _stato_lotto(user)['attivo']:
        return 'segmentazione in corso: aspetto'
    if gpu.addestramento_in_corso():
        return 'addestramento in corso: aspetto'
    prove = cache.get(_chiave(user)) or []
    ultima = prove[0] if prove else None
    fase = s.get('fase', 'lavoro')

    if fase == 'attesa':
        nuove = _righe_riferimento(user) - (s['righe_addestrate'] or 0)
        if nuove < SOGLIA_RIGHE and not _da_segmentare(user).exists():
            return f'in attesa di dati nuovi: {nuove} righe su {SOGLIA_RIGHE} necessarie'
        s['fase'] = 'lavoro'
        _salva(s)
        fase = 'lavoro'

    if fase == 'lavoro':
        m = _modello(s)
        if m is None:
            return 'nessun modello scelto nelle Impostazioni (o file mancante): non trascrivo'
        esito = _fase_lavoro(user, m)
        if esito:
            s['storico'].insert(0, {'quando': time.strftime('%d/%m %H:%M'), 'evento': 'segmentazione', 'dettaglio': esito})
            _salva(s)
            return esito
        s['fase'], s['batch'] = 'applica', []
        _salva(s)
        fase = 'applica'

    if fase == 'applica':
        m = _modello(s)
        if m is None:
            s['fase'] = 'addestra'
            _salva(s)
            fase = 'addestra'
        else:
            esito = _fase_applica(user, s, m)
            if esito:
                return esito
            esito = _fase_indice(user) if s.get('da_indicizzare') else 'nulla di nuovo da indicizzare'
            s['da_indicizzare'] = False
            s['storico'].insert(0, {'quando': time.strftime('%d/%m %H:%M'), 'evento': 'applicato ' + m.name, 'dettaglio': esito})
            s['fase'] = 'addestra'
            _salva(s)
            return esito

    # fase addestra: valuta l'ultimo modello, poi ne addestra uno nuovo se ci sono dati nuovi
    if ultima and not ultima.get('valutata') and ultima.get('modello'):
        nome = ultima['modello']
        m = OcrModel.objects.filter(name=nome).exclude(file='').first()
        if m is None:
            return f'{nome}: addestramento in corso'
        if not ultima.get('trascritta'):
            from .accodamento import accoda
            for pk in ultima['parti']:
                pg = DocumentPart.objects.select_related('document').get(pk=pk)
                from core.models import Transcription
                t, _ = Transcription.objects.get_or_create(document=pg.document, name=f'kraken:{m.name}', archived=False)
                accoda(transcribe.si(instance_pks=[pg.pk], model_pk=m.pk, user_pk=user.pk, transcription_pk=t.pk), 'live')
            ultima['trascritta'] = True
            cache.set(_chiave(user), prove[:10], timeout=None)
            return f'{nome}: trascrizione delle pagine di prova avviata'
        fatte = LineTranscription.objects.filter(line__document_part_id__in=ultima['parti'],
                                                 transcription__name=f'kraken:{m.name}').exclude(content='').count()
        totale = sum(DocumentPart.objects.get(pk=pk).lines.count() for pk in ultima['parti'])
        if totale and fatte < 0.8 * totale:
            return f'{nome}: prova in corso ({fatte}/{totale} righe)'
        ris, _, _ = _confronto(ultima['parti'])
        migliore, motivo = decide(ris, s['predefinito'])
        if migliore:
            # non si cambia da solo: lo segnala, la scelta resta nelle Impostazioni
            motivo += f' — da valutare: scegli {migliore} nelle Impostazioni se vuoi usarlo'
        s['storico'].insert(0, {'quando': time.strftime('%d/%m %H:%M'), 'evento': 'valutato', 'dettaglio': motivo})
        s['storico'] = s['storico'][:50]
        ultima['valutata'] = True
        cache.set(_chiave(user), prove[:10], timeout=None)
        s['fase'] = 'lavoro'          # giro finito: si ricomincia dalla segmentazione
        _salva(s)
        return f'{nome}: {motivo}'
    totale = _righe_riferimento(user)
    nuove = totale - (s['righe_addestrate'] or 0)
    if nuove < SOGLIA_RIGHE:
        s['fase'] = 'attesa'           # niente di nuovo da addestrare: si aspetta, senza girare a vuoto
        _salva(s)
        return f'in attesa di dati nuovi: {nuove} righe su {SOGLIA_RIGHE} necessarie'
    pagine, _esclusi = pagine_coerenti(_pagine_claude(user, 5, True))
    nome = 'Autopilota-' + time.strftime('%Y%m%d-%H%M')
    prove, msg = lancia_addestramento(user, pagine, '', nome, 10, None, prove)
    prove[0]['modello'] = nome
    cache.set(_chiave(user), prove[:10], timeout=None)
    s['pagine_addestrate'] = len(pagine)
    s['righe_addestrate'] = totale
    s['storico'].insert(0, {'quando': time.strftime('%d/%m %H:%M'), 'evento': 'addestramento avviato', 'dettaglio': nome})
    s['storico'] = s['storico'][:50]
    _salva(s)
    return f'addestramento {nome} avviato'


def autopilota_json(request):
    """GET: stato; POST {attivo: bool} e/o {modello: nome|''}: cambia. Solo amministratori."""
    from django.http import JsonResponse
    if not (request.user.is_authenticated and request.user.is_superuser):
        return JsonResponse({'errore': 'solo per amministratori'}, status=403)
    messaggio = ''
    if request.method == 'POST':
        try:
            d = json.loads(request.body or b'{}')
            if 'attivo' in d:
                imposta(bool(d['attivo']))
                messaggio = 'Autopilota acceso.' if d['attivo'] else 'Autopilota spento.'
            if 'modello' in d:
                imposta_modello(d['modello'])
                messaggio = f"Modello dell'autopilota: {d['modello'] or 'nessuno'}."
        except (ValueError, TypeError) as e:
            messaggio = f'Errore: {e}'
    s = stato()
    return JsonResponse({'attivo': s['attivo'], 'modello': s.get('predefinito') or '', 'fase': s.get('fase'),
                         'storico': s['storico'][:8], 'messaggio': messaggio})
