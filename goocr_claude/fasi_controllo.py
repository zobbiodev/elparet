"""elParet: registri del gruppo Controllo del menù (non sono fasi del flusso, non hanno numero): Errori e Manutenzione.
Si appoggiano alla stessa pagina di fase (fase.pagina) e agli stessi fornitori; le azioni di riga sono quelle di fase.AZIONI.

- errori: i lavori finiti in errore negli ultimi 7 giorni, con «Riprova» dove rieseguire è sicuro (solo la trascrizione:
  aggiunge una versione, non cancella nulla; la segmentazione riscrive le righe e non si rilancia da qui).
- manutenzione: controlli in sola lettura (record orfani, età della tabella dei lavori, code, disco) e un pulsante che
  chiude gli orfani (accodamento.chiudi_orfani: chiude solo i record «in coda» senza più messaggio in Redis)."""
from datetime import timedelta

from django.core.cache import cache
from django.db.models import Count, Min
from django.db.models.functions import Right
from django.utils import timezone

from .fase import AZIONI, CONTEGGI, FORNITORI, LIMITE_RIGHE, NOME_TIPO, SENZA_PAGINA, _dispositivo, _nome_breve


def _locale(dt):
    return timezone.localtime(dt).strftime('%Y-%m-%d %H:%M') if dt else ''


# ---------------------------------------------------------------- Errori
def _righe_errori(user, docs, opz):
    from reporting.models import TaskReport
    limite = opz.get('limite', LIMITE_RIGHE) or 0
    qs = (TaskReport.objects.filter(workflow_state=TaskReport.WORKFLOW_STATE_ERROR, queued_at__gte=timezone.now() - timedelta(days=7),
                                    document__in=docs)
          .order_by('-queued_at').annotate(coda=Right('messages', 500))
          .values('pk', 'method', 'document_part_id', 'document_id', 'document__name', 'document_part__order', 'ocr_model__name',
                  'queued_at', 'coda'))
    elenco = list(qs[:limite + 1] if limite else qs)
    altre = bool(limite) and len(elenco) > limite
    elenco = elenco[:limite] if limite else elenco
    righe = []
    for r in elenco:
        righe_msg = [x for x in (r['coda'] or '').strip().splitlines() if x.strip()]
        ultimo = next((x for x in reversed(righe_msg) if not x.startswith('goocr:')), righe_msg[-1] if righe_msg else '')
        righe.append({
            'id': str(r['pk']), 'parte': r['document_part_id'], 'documento': r['document_id'],
            'tipo': NOME_TIPO.get(r['method'], r['method'].rsplit('.', 1)[-1]), 'registro': _nome_breve(r['document__name'] or ''),
            'pagina': r['document_part__order'] + 1 if r['document_part__order'] is not None else '',
            'modello': r['ocr_model__name'] or '', 'dispositivo': _dispositivo(r['method'], r['coda']),
            'messaggio': ultimo[:200], 'quando': _locale(r['queued_at']),
        })
    return {
        'colonne_input': [{'k': 'tipo', 'n': 'Lavoro', 'cls': 'b'}, {'k': 'registro', 'n': 'Registro'}, {'k': 'pagina', 'n': 'Pag.', 'cls': 'num'}],
        'colonne_parametri': [{'k': 'modello', 'n': 'Modello'}, {'k': 'dispositivo', 'n': 'Disp.'}],
        'colonne_output': [{'k': 'messaggio', 'n': 'Errore', 'cls': 'wr'}, {'k': 'quando', 'n': 'Quando'}],
        'righe': righe, 'altre': altre, 'hover': 'pagina', 'immagine': 'anteprima', 'ordina': 'quando', 'dir': -1,
        'azioni': [{'k': 'riprova', 'n': '↻', 't': 'Riprova (solo trascrizioni)'}],
    }


def _riprova(user, dati):
    from core.models import Transcription
    from core.tasks import transcribe
    from reporting.models import TaskReport
    from .accodamento import accoda
    r = (TaskReport.objects.filter(document_part_id=dati['parte'], method='core.tasks.transcribe', ocr_model__isnull=False,
                                   workflow_state=TaskReport.WORKFLOW_STATE_ERROR).select_related('ocr_model', 'document')
         .order_by('-queued_at').first())
    if r is None:
        raise ValueError('Riprova è disponibile solo per le trascrizioni in errore')
    m = r.ocr_model
    if not m.file or not m.file.storage.exists(m.file.name):
        raise ValueError(f'il modello «{m.name}» non ha più il file: scegli un altro modello')
    t, _ = Transcription.objects.get_or_create(document=r.document, name=f'kraken:{m.name}', archived=False)
    nuovo = accoda(transcribe.si(instance_pks=[dati['parte']], model_pk=m.pk, user_pk=user.pk, transcription_pk=t.pk), 'live')
    return {'messaggio': 'riaccodata' if nuovo else 'già in coda'}


FORNITORI['errori'] = _righe_errori
CONTEGGI['errori'] = lambda docs: {}
AZIONI['errori'] = _riprova


# ---------------------------------------------------------------- Manutenzione
def _righe_manutenzione(user, docs, opz):
    import shutil

    from django.conf import settings
    from django.db import connection
    from reporting.models import TaskReport
    ora = timezone.now()
    righe = []

    def voce(k, controllo, stato, valore, nota=''):
        righe.append({'id': k, 'controllo': controllo, 'stato': stato, 'valore': valore, 'nota': nota})

    with connection.cursor() as c:                       # stima rapida: non conta le righe una per una
        c.execute("select reltuples::bigint from pg_class where relname = 'reporting_taskreport'")
        stima = int(c.fetchone()[0])
    vecchio = TaskReport.objects.aggregate(m=Min('queued_at'))['m']
    voce('ritenzione', 'Tabella dei lavori (TaskReport)', 'attenzione' if stima > 400000 else 'ok', f'{stima:,} righe'.replace(',', '.'),
         f'più vecchia del {vecchio:%d/%m/%Y}: tenerne 60 giorni la farebbe scendere sotto le 200.000 righe (LAVORI.md, voce I)' if vecchio else '')
    vecchi_coda = TaskReport.objects.filter(workflow_state=TaskReport.WORKFLOW_STATE_QUEUED, queued_at__lt=ora - timedelta(hours=6)).count()
    voce('orfani', 'Record «in coda» da più di 6 ore', 'attenzione' if vecchi_coda else 'ok', vecchi_coda,
         'possibili orfani: il pulsante chiude solo quelli senza più il messaggio in Redis')
    lunghi = TaskReport.objects.filter(workflow_state=TaskReport.WORKFLOW_STATE_STARTED, started_at__lt=ora - timedelta(hours=2)).count()
    voce('lunghi', 'Lavori «in corso» da più di 2 ore', 'attenzione' if lunghi else 'ok', lunghi, 'un lavoro normale dura secondi o minuti')
    dati = cache.get('elparet:cruscotto') or {}
    for coda, n in (dati.get('code') or {}).items():
        voce(f'coda-{coda}', f'Coda «{coda}»', 'ok' if n < 20000 else 'attenzione', f'{n:,}'.replace(',', '.'), 'messaggi in Redis (dal cruscotto)')
    voce('cruscotto', 'Dati del cruscotto', 'ok' if dati and ora.timestamp() - dati.get('quando', 0) < 600 else 'attenzione',
         f"{round((ora.timestamp() - dati['quando']) / 60)} min fa" if dati.get('quando') else 'assenti', 'si aggiorna ogni 2 minuti dal worker')
    try:
        u = shutil.disk_usage(settings.MEDIA_ROOT)
        voce('disco', 'Disco dei file (media)', 'ok' if u.free > 20 * 2**30 else 'attenzione', f'{u.free / 2**30:.0f} GB liberi su {u.total / 2**30:.0f}', str(settings.MEDIA_ROOT))
    except OSError:
        voce('disco', 'Disco dei file (media)', 'attenzione', 'non leggibile', str(settings.MEDIA_ROOT))
    return {
        'colonne_input': [{'k': 'controllo', 'n': 'Controllo', 'cls': 'b'}],
        'colonne_parametri': [],
        'colonne_output': [{'k': 'stato', 'n': 'Stato'}, {'k': 'valore', 'n': 'Valore', 'cls': 'num'}, {'k': 'nota', 'n': 'Nota', 'cls': 'wr muted'}],
        'righe': righe, 'altre': False, 'hover': None, 'immagine': None, 'ordina': 'controllo',
        'azioni': [{'k': 'chiudi', 'n': '✓', 't': 'Chiudi gli orfani (solo sulla riga dei record in coda)'}],
    }


def _chiudi_orfani(user, dati):
    if dati.get('id') != 'orfani':
        raise ValueError('questa riga non ha azioni: il pulsante vale per «Record in coda da più di 6 ore»')
    from .accodamento import chiudi_orfani
    n = chiudi_orfani()
    return {'valore': 'chiusi ' + str(n), 'stato': 'ok'}


FORNITORI['manutenzione'] = _righe_manutenzione
CONTEGGI['manutenzione'] = lambda docs: {}
AZIONI['manutenzione'] = _chiudi_orfani
SENZA_PAGINA.add('manutenzione')
