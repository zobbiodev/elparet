"""elParet: registro di fase. Ogni fase del flowchart ha una voce numerata nel menù e un registro tabellare:
una riga per unità di lavoro della fase, con le colonne in tre gruppi, INPUT · PARAMETRI · OUTPUT (ciò che entra,
ciò che trasforma, ciò che esce), per navigare il dato e tenere sotto controllo il processo. Il registro si sceglie
per comune e registro (con «tutti» per vedere tutto, anche se lento); all'apertura è proposto il registro al lavoro in
quel momento, o l'ultimo fatto.

Struttura:
- FASI: catalogo delle 20 fasi (numero, chiave, gruppo, titolo, automatica o umana, input → output, metodi Celery).
- pagina(request, chiave): guscio elParet con intestazione, riepilogo (dalla cache del cruscotto, zero query),
  filtri, tabella ElTab a tre gruppi, pannello di dettaglio, anteprima al passaggio del mouse.
- registri_json: i registri di un comune con (fatte/totali) per la fase. righe_json: le righe della fase.
- Fornitori: FORNITORI[chiave] = funzione(user, docs, opz) -> {'colonne_input', 'colonne_parametri',
  'colonne_output', 'righe', 'altre' (True se troncato), 'hover' ('pagina'|'riga')}; opz = {'livello', 'limite'}.
  LIVELLI[chiave] = [(valore, etichetta)] se la fase ha più livelli di dettaglio (es. riga / pagina).
  CONTEGGI[chiave] = funzione(docs) -> {doc_id: (fatte, totali)}. Scritti: 'tra' (Trascrizione), modello per le altre.
"""
import collections
import html
import json
import logging
import math
import re

from django.contrib.auth.decorators import login_required
from django.core.cache import cache
from django.http import Http404, JsonResponse

log = logging.getLogger('goocr')

GRUPPI = [('Caricamento', '#2e6fbf'), ('Elaborazione', '#e67e22'), ('Addestramento', '#8e44ad'),
          ('Consultazione', '#27ae60')]
# i tre gruppi di colonne di ogni registro (ElTab opzione `gruppi`): INPUT grigio, PARAMETRI nel colore del gruppo della fase
# (lo stesso del menù laterale, impostato in pagina()), OUTPUT primario
GRUPPI_COLONNE = [{'k': 'in', 'n': 'INPUT', 'colore': '#5f6368'}, {'k': 'par', 'n': 'PARAMETRI', 'colore': '#5f6368'},
                  {'k': 'out', 'n': 'OUTPUT', 'colore': 'var(--p)'}]
LIMITE_RIGHE = 5000

# numero, chiave, gruppo, titolo, automatica, unità della riga, input, output, metodi Celery (per il riepilogo)
FASI = [
    (1, 'scarico', 'Caricamento', 'Scarico zip', False, 'pacchetto', 'link Antenati, comune, anno', 'zip, pagine, esito', []),
    (2, 'carico', 'Caricamento', 'Caricamento', False, 'documento', 'zip', 'registro eScriptorium, pagine create', ['core.tasks.document_import']),
    (3, 'conv', 'Caricamento', 'Conversione', True, 'pagina', 'file originale (formato, MB)', 'immagine, miniatura', ['core.tasks.convert', 'core.tasks.lossless_compression', 'core.tasks.generate_part_thumbnails']),
    (4, 'class', 'Caricamento', 'Classificazione pagina', True, 'pagina', 'immagine', 'tipo di pagina (copertina, indice, atto, vuota)', []),
    (5, 'rete', 'Elaborazione', 'Rete neurale', True, 'segmentazione', 'pagina (anteprima)', 'baseline e regioni, tempo, dispositivo', ['core.tasks.segment']),
    (6, 'vett', 'Elaborazione', 'Vettorizzazione', True, 'segmentazione', 'baseline', 'linee e poligoni, tempo', ['core.tasks.segment']),
    (7, 'pul', 'Elaborazione', 'Pulizia pagina', True, 'pulizia', 'linee', 'linee tolte (strisce, ritagli), opzioni', ['goocr_claude.pulizia']),
    (8, 'ctrl', 'Elaborazione', 'Controllo segmentazione', False, 'pagina', 'anteprima con le linee', 'esito umano: ok, risegmenta, nota', []),
    (9, 'tra', 'Elaborazione', 'Trascrizione', True, 'riga', 'striscia della riga e modello', 'testo, confidenza', ['core.tasks.transcribe']),
    (10, 'ind', 'Elaborazione', 'Indicizzazione', True, 'pagina', 'testo della pagina', 'eventi estratti, avvisi, run', ['goocr_claude.indicizza']),
    (11, 'scrit', 'Elaborazione', 'Mano estensore', True, 'riga', 'striscia della riga (firma della scrittura)', 'scrittore assegnato, atto', []),
    (12, 'corr', 'Addestramento', 'Correzione a mano', False, 'correzione', 'lettura automatica', 'testo corretto, chi, quando', []),
    (13, 'camp', 'Addestramento', 'Campagna Oracolo', False, 'lotto', 'pagine incerte', 'pacchetto per Oracolo', []),
    (14, 'orac', 'Addestramento', 'Oracolo', False, 'risposta', 'pacchetto', 'righe lette, applicate', []),
    (15, 'addes', 'Addestramento', 'Addestramento', False, 'run', 'righe di addestramento', 'modello, epoche, precisione', ['core.tasks.train', 'core.tasks.segtrain', 'core.tasks.train_from_collection', 'core.tasks.segtrain_from_collection']),
    (16, 'modelli', 'Addestramento', 'Modelli per registro', False, 'registro', 'modelli provati (precisione su 3 pagine)', 'modello scelto', []),
    (17, 'arch', 'Consultazione', 'Archivio', False, 'evento', 'eventi indicizzati', 'ricerca, correzione', []),
    (18, 'albero', 'Consultazione', 'Albero', False, 'persona', 'GEDCOM', 'persone collegate agli eventi', []),
    (19, 'interesse', 'Consultazione', 'Interesse', False, 'pagina', 'eventi e albero', 'pagine di interesse', []),
    (20, 'stat', 'Consultazione', 'Statistiche', False, 'comune', 'archivio', 'conteggi e grafici', []),
    (21, 'esporta', 'Consultazione', 'Esporta', False, 'esportazione', 'selezione', 'file CSV, Excel, GEDCOM', []),
]
PER_CHIAVE = {f[1]: f for f in FASI}
# icona di ogni fase nel menù; indirizzo: la pagina di fase, tranne le fasi di Consultazione che hanno già la loro pagina
ICONE = {'scarico': 'download', 'carico': 'upload_file', 'conv': 'transform', 'class': 'category', 'rete': 'crop_free',
         'vett': 'polyline', 'pul': 'cleaning_services', 'ctrl': 'visibility', 'scrit': 'draw', 'tra': 'edit_note', 'ind': 'sync',
         'corr': 'fact_check', 'camp': 'auto_awesome', 'orac': 'smart_toy', 'addes': 'model_training', 'modelli': 'neurology',
         'arch': 'search', 'albero': 'account_tree', 'interesse': 'star', 'stat': 'insights', 'esporta': 'file_download'}
URL_DIRETTE = {'arch': '/', 'albero': '/goocr/claude/albero/', 'interesse': '/interesse/', 'stat': '/statistiche/'}
# pagine operative esistenti di ogni fase (dove si avvia il lavoro): bottoni nella pagina di fase
STRUMENTI = {'scarico': [('Catalogo e raccolta da Antenati', '/goocr/claude/antenati/')],
             'ind': [('Titoli di chi firma: approva i candidati', '/titoli/')],
             'tra': [('Sfoglia le pagine', '/goocr/claude/fase/tra/sfoglia/')],
             'scrit': [('Etichetta il campione', '/goocr/claude/mani/')],
             'carico': [('Carica uno zip', '/goocr/claude/upload/')],
             'corr': [('Correzione a mano', '/goocr/claude/verifica/')],
             'camp': [('Campagne', '/goocr/claude/campagna/'), ('Nuova campagna', '/goocr/claude/campagna/nuova/')],
             'orac': [('Campagne e risposte', '/goocr/claude/campagna/'), ('Oracolo temporaneo Gemini', '/goocr/claude/oracolo-gemini/')],
             'addes': [('Avvia un addestramento', '/goocr/claude/addestra/')],
             'modelli': [('Modelli di eScriptorium', '/models/')],
             'esporta': [('Dati tabellari (CSV)', '/goocr/claude/tabella/')],
             'albero': [('Persone e schede', '/goocr/claude/persone/'), ('Libri di famiglia', '/goocr/claude/libro/'), ('Quaderno di ricerca', '/goocr/claude/quaderno/'), ('Richieste e contatti', '/goocr/claude/richieste/'), ('Coda del browser', '/goocr/claude/lavori/'), ('Da allineare con MyHeritage', '/goocr/claude/lavori/allineare/'), ('Fascicoli di matrimonio', '/goocr/claude/fascicoli/')]}
for _k in ('conv', 'rete', 'vett', 'pul', 'ind'):
    STRUMENTI.setdefault(_k, []).append(('Attività e storico (pagina precedente)', f'/goocr/claude/attivita/{_k}/'))


def url_fase(chiave):
    return URL_DIRETTE.get(chiave, f'/goocr/claude/fase/{chiave}/')


def _voci_sottomenu(chiave):
    """Sotto-menù di una fase: il Registro per primo, poi le pagine operative della fase."""
    diretta = [(PER_CHIAVE[chiave][3], 'open_in_new', URL_DIRETTE[chiave])] if chiave in URL_DIRETTE else []
    return ([('Registro', 'table_rows', f'/goocr/claude/fase/{chiave}/')] + diretta
            + [(e, 'open_in_new', u) for e, u in STRUMENTI.get(chiave, [])])


def chiave_da_percorso(path):
    """La fase a cui appartiene una pagina: il suo registro o una delle sue pagine operative (vince l'indirizzo più lungo)."""
    m = re.match(r'^/goocr/claude/fase/([\w-]+)/', path or '')
    if m and (m.group(1) in PER_CHIAVE or m.group(1) in EXTRA):
        return m.group(1)
    for k, u in URL_DIRETTE.items():
        if (path == u if u == '/' else path.startswith(u)):
            return k
    migliore, lung = None, 0
    for k, voci in STRUMENTI.items():
        for _e, u in voci:
            if u != '/' and path.startswith(u) and len(u) > lung:
                migliore, lung = k, len(u)
    return migliore


def sottomenu(path):
    """Linguette della barra in alto per la pagina corrente; '' se la pagina non appartiene a una fase."""
    k = chiave_da_percorso(path)
    if not k:
        return ''
    voci = _voci_sottomenu(k)
    # voce attiva: l'indirizzo più lungo che coincide con la pagina
    attiva = max((v for v in voci if (path == v[2] if v[2] == '/' else path.startswith(v[2]))), key=lambda v: len(v[2]), default=None)
    return ''.join(f'<a class="btn {"btn-f" if v is attiva else "btn-o"}" href="{v[2]}"><span class="ms">{v[1]}</span>{html.escape(v[0])}</a>'
                   for v in voci)


COLORE = dict(GRUPPI)
NOME_TIPO = {'core.tasks.transcribe': 'Trascrizione', 'core.tasks.segment': 'Segmentazione',
             'goocr_claude.pulizia': 'Pulizia', 'goocr_claude.indicizza': 'Indicizzazione'}

FORNITORI = {}    # chiave -> funzione(user, docs, opz)
SENZA_PAGINA = set()   # chiavi i cui pulsanti di riga non riguardano una pagina (manutenzione)
EXTRA = {   # pagine del gruppo Controllo: stesso schema delle fasi, senza numero
    'errori': (None, 'errori', 'Controllo', 'Errori', True, 'lavoro in errore', 'lavoro fallito negli ultimi 7 giorni', 'motivo, riprova', []),
    'manutenzione': (None, 'manutenzione', 'Controllo', 'Manutenzione', True, 'controllo', 'stato del sistema', 'esito del controllo', []),
}
AZIONI = {}       # chiave -> funzione(user, dati) -> dict con i campi della riga da aggiornare (fasi umane: pulsanti di riga)
CONTEGGI = {}     # chiave -> funzione(docs) -> {doc_id: (fatte, totali)}
LIVELLI = {}      # chiave -> [(valore, etichetta)], il primo è il predefinito
STATI = {0: 'in coda', 1: 'in corso', 2: 'errore', 3: 'fatto', 4: 'annullato'}


def _fase(chiave):
    f = PER_CHIAVE.get(chiave) or EXTRA.get(chiave)
    if not f:
        raise Http404
    n, k, gruppo, titolo, auto, unita, inp, out, metodi = f
    return {'numero': n, 'chiave': k, 'gruppo': gruppo, 'titolo': titolo, 'automatica': auto, 'unita': unita,
            'input': inp, 'output': out, 'metodi': metodi, 'colore': COLORE.get(gruppo, 'var(--mu)')}


def _documenti(user):
    from .archivio import _documenti
    return _documenti(user)


def _riepilogo(fase):
    """Numeri della fase dal cruscotto in cache (calcolato ogni 2 minuti dal worker): nessuna query qui."""
    dati = cache.get('elparet:cruscotto') or {}
    tot = {'in_corso': 0, 'in_coda': 0, 'fatti_60': 0, 'fatti_24': 0, 'errori_24': 0, 'al_minuto': 0.0, 'eta_secondi': 0}
    trovato = False
    for t in dati.get('tipi', []):
        if t['metodo'] in fase['metodi']:
            trovato = True
            for k in tot:
                tot[k] += t.get(k) or 0
    tot['quando'] = dati.get('quando')
    tot['trovato'] = trovato
    return tot


def _predefinito(user, fase):
    """(comune_id, documento_id) da proporre: il registro al lavoro ora per questa fase (dal cruscotto in cache),
    altrimenti l'ultimo con un lavoro della fase finito."""
    from reporting.models import TaskReport
    docs = _documenti(user)
    dati = cache.get('elparet:cruscotto') or {}
    nomi = {NOME_TIPO.get(m) for m in fase['metodi']}
    for a in dati.get('adesso', []):
        if a.get('tipo') in nomi and a.get('registro'):
            d = docs.filter(name=a['registro']).values('pk', 'project_id').first()
            if d:
                return d['project_id'], d['pk']
    if fase['metodi']:
        r = (TaskReport.objects.filter(method__in=fase['metodi'], workflow_state=3, document__in=docs)
             .order_by('-done_at').values('document_id', 'document__project_id').first())
        if r:
            return r['document__project_id'], r['document_id']
    d = docs.order_by('name').values('pk', 'project_id').first()
    return (d['project_id'], d['pk']) if d else (None, None)


# ---------------------------------------------------------------- strumenti comuni ai fornitori

def _ora(dt):
    """Data e ora locali (Europe/Rome) per le tabelle: le date del database sono in UTC e formattate così erano indietro di 1-2 ore."""
    from django.utils import timezone
    return timezone.localtime(dt).strftime('%d/%m %H:%M') if dt else ''


def _dispositivo(metodo, messaggi):
    """Dispositivo REALE del lavoro (vedi dispositivo.py). Mai il tag di scelta: prima era la causa del «GPU?»."""
    from .dispositivo import reale
    return reale(metodo, messaggi)


def _nome_breve(nome):
    """«Archivio parrocchiale Sale Marasino 1738-1816 Battesimi» → «1738-1816 Battesimi». Il nome completo resta
    nel selettore del registro; in tabella occupa troppo spazio ripetuto su ogni riga."""
    m = re.search(r'((?:1[5-9]|20)\d{2}(?![\d]).*)$', nome or '')
    return m.group(1) if m else (nome or '')


def _nome_modello(nome):
    """(modello, origine) dal nome di una Transcription di eScriptorium."""
    from .pagine import PREFISSO_MANUALE
    if nome.startswith('kraken:'):
        return nome[7:], 'modello'
    if nome.startswith(PREFISSO_MANUALE):
        return nome[len(PREFISSO_MANUALE):] or 'a mano', 'a mano'
    if nome == 'Claude':
        return 'Oracolo', 'Oracolo'
    if nome == 'Claude verificato':
        return 'Claude verificato', 'Oracolo'
    if nome == 'elParet addestramento':
        return nome, 'addestramento'
    return nome, ''


def _lavori(docs, metodo):
    """Ultimo TaskReport per (pagina, nome del modello) di un metodo: stato, tempi, messaggi."""
    from reporting.models import TaskReport
    lavori = {}
    for r in (TaskReport.objects.filter(document__in=docs, method=metodo).order_by('queued_at')
              .values('document_part_id', 'ocr_model__name', 'workflow_state', 'queued_at', 'started_at', 'done_at', 'messages', 'method')
              .iterator(chunk_size=5000)):
        lavori[(r['document_part_id'], r['ocr_model__name'] or '')] = r
    return lavori


def _parametri_lavoro(lav):
    durata = round((lav['done_at'] - lav['started_at']).total_seconds()) if lav and lav['started_at'] and lav['done_at'] else ''
    return {'durata': durata, 'dispositivo': _dispositivo(lav['method'], lav['messages']) if lav else '',
            'quando_lavoro': _ora((lav['done_at'] or lav['queued_at'])) if lav else ''}


def _lunghezza(baseline):
    try:
        return round(sum(math.hypot(x2 - x1, y2 - y1) for (x1, y1), (x2, y2) in zip(baseline, baseline[1:])))
    except Exception:
        return ''


# ---------------------------------------------------------------- 9 Trascrizione

def _conteggi_tra(docs):
    """Per registro: pagine con almeno una riga trascritta non vuota / pagine totali."""
    from django.db.models import Count, Exists, OuterRef, Q
    from core.models import DocumentPart, LineTranscription
    ha = LineTranscription.objects.filter(line__document_part=OuterRef('pk')).exclude(content='')
    qs = (DocumentPart.objects.filter(document__in=docs).annotate(ha=Exists(ha)).order_by()
          .values('document_id').annotate(tot=Count('pk'), fatte=Count('pk', filter=Q(ha=True))))
    return {x['document_id']: (x['fatte'], x['tot']) for x in qs}


def _righe_tra(user, docs, opz):
    return _righe_tra_riga(docs, opz.get('limite', LIMITE_RIGHE)) if opz.get('livello', 'riga') == 'riga' else _righe_tra_pagina(docs)


def _righe_tra_riga(docs, limite):
    """Livello riga: una riga per (riga eScriptorium, trascrizione). INPUT la striscia; PARAMETRI modello e lavoro
    della pagina; OUTPUT il testo. Al massimo `limite` righe (0 = tutte), in ordine registro, pagina, riga, modello."""
    from core.models import LineTranscription, Transcription
    from .pagine import PREFISSO_MANUALE
    trascr = {t.pk: t.name for t in Transcription.objects.filter(document__in=docs, archived=False)}
    manuali = [pk for pk, n in trascr.items() if n.startswith(PREFISSO_MANUALE)]
    corrette = set(LineTranscription.objects.filter(transcription__in=manuali).exclude(content='')
                   .values_list('line_id', flat=True).iterator(chunk_size=5000)) if manuali else set()
    lavori = _lavori(docs, 'core.tasks.transcribe')
    qs = (LineTranscription.objects.filter(line__document_part__document__in=docs, transcription__in=list(trascr))
          .order_by('line__document_part__document__name', 'line__document_part__order', 'line__order', 'transcription_id')
          .values_list('line_id', 'line__document_part_id', 'line__document_part__document_id', 'line__document_part__document__name',
                       'line__document_part__order', 'line__order', 'line__baseline', 'transcription_id', 'content', 'avg_confidence',
                       'version_updated_at'))
    if limite:
        qs = qs[:limite + 1]
    righe = []
    for riga, parte, doc, nome_doc, ordine, n_riga, baseline, tr_id, testo, conf, quando in qs.iterator(chunk_size=5000):
        modello, origine = _nome_modello(trascr.get(tr_id, ''))
        lav = lavori.get((parte, modello)) if origine == 'modello' else None
        p = _parametri_lavoro(lav)
        testo = (testo or '').strip()
        righe.append({
            'id': f'{riga}-{tr_id}', 'riga': riga, 'parte': parte, 'documento': doc,
            'registro': _nome_breve(nome_doc), 'pagina': ordine + 1, 'n_riga': (n_riga or 0) + 1, 'lung': _lunghezza(baseline),
            'modello': modello, 'origine': origine, 'dispositivo': p['dispositivo'], 'durata': p['durata'],
            'testo': testo, 'conf': round(100 * conf) if conf is not None else '', 'vuota': 'sì' if not testo else '',
            'corretta': 'sì' if riga in corrette else '',
            'quando': _ora(quando) if quando else p['quando_lavoro'],
        })
    altre = bool(limite) and len(righe) > limite
    from .models import ScrittoreRiga
    scrittori = dict(ScrittoreRiga.objects.filter(line_id__in={r['riga'] for r in righe}).exclude(scrittore=None)
                     .values_list('line_id', 'scrittore__nome'))
    for r in righe:
        r['scrittore'] = scrittori.get(r['riga'], '') or '—'
    return {
        'colonne_input': [{'k': 'registro', 'n': 'Registro'}, {'k': 'pagina', 'n': 'Pag.', 'cls': 'num'}, {'k': 'n_riga', 'n': 'Riga', 'cls': 'num'},
                          {'k': 'lung', 'n': 'Baseline px', 'cls': 'num'}, {'k': 'scrittore', 'n': 'Scrittore'}],
        'colonne_parametri': [{'k': 'modello', 'n': 'Modello', 'cls': 'b'}, {'k': 'origine', 'n': 'Origine'},
                              {'k': 'dispositivo', 'n': 'Disp.'}, {'k': 'durata', 'n': 'Durata pag. s', 'cls': 'num'}],
        'colonne_output': [{'k': 'testo', 'n': 'Testo', 'cls': 'wr'}, {'k': 'conf', 'n': 'Conf. %', 'cls': 'num'}, {'k': 'vuota', 'n': 'Vuota'},
                           {'k': 'corretta', 'n': 'Corretta a mano'}, {'k': 'quando', 'n': 'Quando'}],
        'righe': righe[:limite] if altre else righe, 'altre': altre, 'hover': 'riga', 'immagine': 'striscia',
    }


def _righe_tra_pagina(docs):
    """Livello pagina: una riga per (pagina, modello), riepilogo delle righe."""
    from core.models import DocumentPart, Line, LineTranscription, Transcription
    parti = list(DocumentPart.objects.filter(document__in=docs).order_by('document__name', 'order')
                 .values('pk', 'order', 'document_id', 'document__name'))
    linee = collections.Counter(Line.objects.filter(document_part__document__in=docs).values_list('document_part_id', flat=True).iterator(chunk_size=5000))
    trascr = {t.pk: t.name for t in Transcription.objects.filter(document__in=docs, archived=False)}
    agg = {}
    for part_id, tr_id, content, conf in (LineTranscription.objects.filter(line__document_part__document__in=docs, transcription__in=list(trascr))
                                          .values_list('line__document_part_id', 'transcription_id', 'content', 'avg_confidence')
                                          .iterator(chunk_size=5000)):
        a = agg.setdefault((part_id, tr_id), {'n': 0, 'piene': 0, 'conf': 0.0, 'nconf': 0, 'estratto': []})
        a['n'] += 1
        if (content or '').strip():
            a['piene'] += 1
            if len(a['estratto']) < 2:
                a['estratto'].append(content.strip()[:70])
        if conf is not None:
            a['conf'] += conf
            a['nconf'] += 1
    lavori = _lavori(docs, 'core.tasks.transcribe')
    righe = []
    for p in parti:
        pk = p['pk']
        voci = [(tr_id, nome) for tr_id, nome in trascr.items() if (pk, tr_id) in agg] or [(None, '')]
        for tr_id, nome in voci:
            a = agg.get((pk, tr_id))
            modello, origine = _nome_modello(nome)
            lav = lavori.get((pk, modello)) or (lavori.get((pk, '')) if not nome else None)
            par = _parametri_lavoro(lav)
            conf = round(100 * a['conf'] / a['nconf']) if a and a['nconf'] else None
            if a:
                extra = {0: ' · nuovo in coda', 1: ' · nuovo in corso', 2: ' · ultimo lavoro in errore'}.get(lav['workflow_state'], '') if lav else ''
                esito = 'fatto' + extra
            elif lav:
                esito = STATI.get(lav['workflow_state'], '?')
            else:
                esito = 'da fare' if linee.get(pk) else 'non segmentata'
            righe.append({
                'id': f'{pk}-{tr_id or 0}', 'parte': pk, 'documento': p['document_id'],
                'registro': _nome_breve(p['document__name']), 'pagina': p['order'] + 1, 'segmentate': linee.get(pk, 0),
                'modello': modello, 'origine': origine, 'dispositivo': par['dispositivo'], 'durata': par['durata'],
                'esito': esito, 'righe': a['n'] if a else '', 'vuote': (a['n'] - a['piene']) if a else '', 'conf': conf if conf is not None else '',
                'estratto': ' ⏎ '.join(a['estratto']) if a else '', 'quando': par['quando_lavoro'],
                'messaggio': ((lav['messages'] or '').strip().splitlines() or [''])[-1][:160] if lav else '',
            })
    return {
        'colonne_input': [{'k': 'registro', 'n': 'Registro'}, {'k': 'pagina', 'n': 'Pag.', 'cls': 'num'}, {'k': 'segmentate', 'n': 'Righe segm.', 'cls': 'num'}],
        'colonne_parametri': [{'k': 'modello', 'n': 'Modello', 'cls': 'b'}, {'k': 'origine', 'n': 'Origine'},
                              {'k': 'dispositivo', 'n': 'Disp.'}, {'k': 'durata', 'n': 'Durata s', 'cls': 'num'}],
        'colonne_output': [{'k': 'esito', 'n': 'Esito'}, {'k': 'righe', 'n': 'Righe', 'cls': 'num'}, {'k': 'vuote', 'n': 'Vuote', 'cls': 'num'},
                           {'k': 'conf', 'n': 'Conf. %', 'cls': 'num'}, {'k': 'estratto', 'n': 'Estratto'},
                           {'k': 'quando', 'n': 'Quando'}, {'k': 'messaggio', 'n': 'Messaggio', 'cls': 'muted'}],
        'righe': righe, 'altre': False, 'hover': 'pagina', 'immagine': 'anteprima',
    }


FORNITORI['tra'] = _righe_tra
CONTEGGI['tra'] = _conteggi_tra
LIVELLI['tra'] = [('riga', 'Riga'), ('pagina', 'Pagina')]

# registri delle altre fasi (fasi_altre.py); in fondo al file perché usa i nomi definiti sopra
from . import fasi_altre, fasi_controllo  # noqa: E402,F401


# ---------------------------------------------------------------- viste

def _docs_scelti(user, comune, registro):
    """I documenti chiesti: registro singolo, tutti quelli del comune, o tutti ('tutti' in entrambi)."""
    docs = _documenti(user)
    if registro and registro != 'tutti':
        return docs.filter(pk=int(registro))
    if comune and comune != 'tutti':
        return docs.filter(project_id=int(comune))
    return docs


@login_required
def registri_json(request, chiave):
    comune = request.GET.get('comune') or ''
    docs = _docs_scelti(request.user, comune, '')
    conta = {}
    f = CONTEGGI.get(chiave)
    if f:
        # i conteggi (fatte/totali) costano 2-4 s: in cache 60 s per comune e fase
        k = f'elparet:fase:conteggi:{chiave}:{request.user.pk}:{comune or "tutti"}'
        conta = cache.get(k)
        if conta is None:
            try:
                conta = f(docs)
            except Exception:
                log.exception('goocr: fase %s, conteggi non disponibili', chiave)
                conta = {}
            cache.set(k, conta, 60)
    out = [{'id': d['pk'], 'nome': d['name'], 'fatte': conta.get(d['pk'], (None, None))[0], 'totali': conta.get(d['pk'], (None, None))[1]}
           for d in docs.order_by('name').values('pk', 'name')]
    return JsonResponse({'registri': out})


@login_required
def righe_json(request, chiave):
    _fase(chiave)
    fornitore = FORNITORI.get(chiave)
    if fornitore is None:
        return JsonResponse({'errore': 'registro da costruire', 'righe': []})
    try:
        docs = _docs_scelti(request.user, request.GET.get('comune') or '', request.GET.get('registro') or '')
        limite = int(request.GET.get('limite', LIMITE_RIGHE))
    except ValueError:
        return JsonResponse({'errore': 'scegli un registro', 'righe': []})
    livelli = [v for v, _ in LIVELLI.get(chiave, [])]
    livello = request.GET.get('livello') or (livelli[0] if livelli else '')
    if livelli and livello not in livelli:
        livello = livelli[0]
    import time
    t = time.time()
    dati = fornitore(request.user, docs, {'livello': livello, 'limite': max(0, limite)})
    dati.setdefault('colonne_parametri', [])
    n = docs.count()
    dati['registro'] = docs.first().name if n == 1 else f'{n} registri'
    dati['livello'] = livello
    dati['limite'] = limite
    dati['secondi'] = round(time.time() - t, 2)
    return JsonResponse(dati)


@login_required
def azione_json(request, chiave):
    """Pulsante di riga di una fase umana: POST {azione, parte, nota?}; la funzione di AZIONI[chiave] fa il lavoro e
    restituisce i campi aggiornati della riga. La pagina deve essere tra quelle visibili all'utente."""
    _fase(chiave)
    f = AZIONI.get(chiave)
    if f is None or request.method != 'POST':
        raise Http404
    try:
        dati = json.loads(request.body or b'{}')
        parte = None if chiave in SENZA_PAGINA else int(dati.get('parte'))
    except (ValueError, TypeError):
        return JsonResponse({'errore': 'dati non validi'}, status=400)
    if parte is not None:
        from core.models import DocumentPart
        if not DocumentPart.objects.filter(pk=parte, document__in=_documenti(request.user)).exists():
            return JsonResponse({'errore': 'pagina non trovata'}, status=404)
    try:
        return JsonResponse({'riga': f(request.user, dict(dati, parte=parte))})
    except ValueError as e:
        return JsonResponse({'errore': str(e)}, status=400)


@login_required
def pagina(request, chiave):
    from .ui import guscio
    fase = _fase(chiave)
    comuni = list(_documenti(request.user).exclude(project=None).order_by('project__name')
                  .values_list('project_id', 'project__name').distinct())
    opz = '<option value="tutti">Tutti i comuni</option>' + ''.join(f'<option value="{pk}">{html.escape(nome or "Senza comune")}</option>' for pk, nome in comuni)
    r = _riepilogo(fase)
    pred_c, pred_r = _predefinito(request.user, fase)
    badge = ('<span class="pill" title="parte da sola, non richiede intervento">automatica</span>' if fase['automatica']
             else '<span class="pill uso" title="richiede una persona">umana</span>')
    riep = ''
    if r['trovato']:
        riep = (f'<div class="row wrap small" style="gap:16px"><span><b>{r["in_corso"]}</b> in corso</span><span><b>{r["in_coda"]:,}</b> in coda</span>'
                f'<span><b>{r["fatti_60"]}</b> nell\'ultima ora</span><span><b>{r["fatti_24"]:,}</b> nelle 24 ore</span>'
                f'<span class="{"cr-err" if r["errori_24"] else ""}"><b>{r["errori_24"]}</b> errori 24 h</span>'
                f'<span class="muted">ritmo {r["al_minuto"]:.1f}/min</span><span class="muted" id="fs-quando"></span></div>').replace(',', '.')
    livelli = LIVELLI.get(chiave, [])
    sel_liv = ''
    if livelli:
        sel_liv = ('<label class="small muted">Livello <select id="fs-livello">'
                   + ''.join(f'<option value="{v}">{html.escape(e)}</option>' for v, e in livelli) + '</select></label>')
    gruppi_col = [dict(g) for g in GRUPPI_COLONNE]
    gruppi_col[1]['colore'] = fase['colore']          # PARAMETRI nel colore del gruppo della fase, come nel menù laterale
    leg = ''.join(f'<span style="padding:2px 8px;border-radius:9px;background:{g["colore"]};color:#fff">{g["n"]}</span>' for g in gruppi_col)
    corpo = (
        '<div class="col">'
        f'<div class="row wrap">{('<span class="fs-num" style="background:' + fase["colore"] + '">' + str(fase["numero"]) + '</span>') if fase["numero"] else ''}'
        f'<h1 style="margin:0">{html.escape(fase["titolo"])}</h1>{badge}<span class="grow"></span>'
        f'<span class="small muted">{html.escape(fase["gruppo"])}</span></div>'
        f'<div class="row wrap small muted" style="gap:6px">Una riga per <b>{html.escape(fase["unita"])}</b> · {leg} · input: {html.escape(fase["input"])} → output: {html.escape(fase["output"])}</div>'
        + (f'<div class="card flat" style="padding:8px 12px">{riep}</div>' if riep else '')
        + '<div class="card flat" style="padding:10px 12px"><div class="row wrap" style="gap:10px">'
        f'<label class="small muted">Comune <select id="fs-comune"><option value="">—</option>{opz}</select></label>'
        '<label class="small muted">Registro <select id="fs-registro" disabled><option value="">—</option></select></label>'
        + sel_liv +
        '<button class="btn btn-s" id="fs-carica" disabled>Carica</button>'
        '<label class="small muted" title="Le immagini compaiono comunque passando col mouse sulla riga"><input type="checkbox" id="fs-img"> <span id="fs-img-l">immagini in tabella</span></label>'
        '<span class="small muted" id="fs-info"></span><button class="btn btn-o btn-s" id="fs-tutte" style="display:none" title="Carica tutte le righe, anche se lento">Tutte</button></div>'
        '<div class="small muted" style="margin-top:4px">Nell\'elenco: (pagine fatte in questa fase / pagine totali). «Tutti» mostra tutto, anche se lento. Passa col mouse su una riga per vedere l\'immagine.</div></div>'
        '<div class="card flat" id="fs-tab"></div>'
        '<div class="card flat" id="fs-dett" style="display:none;padding:10px 12px"></div>'
        '<div id="fs-hover" style="display:none;position:fixed;z-index:9999;pointer-events:none;box-shadow:0 2px 12px rgba(0,0,0,.4);border-radius:4px;background:#fff;padding:3px"></div>'
        '</div>'
        '<style>.fs-num{display:inline-flex;align-items:center;justify-content:center;width:34px;height:34px;border-radius:17px;color:#fff;font-weight:700;font-size:16px}'
        '.cr-err{color:#d93025}#fs-tab img.fs-mini{height:46px;border-radius:3px;background:var(--sel);display:block}'
        '#fs-tab img.fs-str{height:28px;max-width:420px;border-radius:3px;background:#fff;display:block}#fs-tab td.wr{min-width:280px}</style>')
    js = (JS.replace('%CHIAVE%', chiave).replace('%QUANDO%', json.dumps(r.get('quando')))
          .replace('%PRED_C%', json.dumps(pred_c)).replace('%PRED_R%', json.dumps(pred_r))
          .replace('%GRUPPI%', json.dumps(gruppi_col)).replace('%LIMITE%', str(LIMITE_RIGHE)))
    return guscio(request, f'{fase["numero"]} {fase["titolo"]}', chiave, corpo, js)


JS = r"""
(function(){
var CH='%CHIAVE%',QUANDO=%QUANDO%,PRED_C=%PRED_C%,PRED_R=%PRED_R%,GRUPPI=%GRUPPI%,LIMITE=%LIMITE%,K='elp_fase_img',KL='elp_fase_liv_'+CH;
function el(i){return document.getElementById(i)}
function esc(s){return String(s==null?'':s).replace(/[&<>"]/g,function(c){return {'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]})}
if(QUANDO&&el('fs-quando')){var m=Math.round((Date.now()/1000-QUANDO)/60);el('fs-quando').textContent='dati di '+(m<1?'meno di un minuto':m+' min')+' fa'}
var q=new URLSearchParams(location.search),tab=null,ultimo=null,limite=LIMITE;
try{el('fs-img').checked=localStorage.getItem(K)==='1'}catch(e){}
el('fs-img').onchange=function(){try{localStorage.setItem(K,this.checked?'1':'0')}catch(e){}if(ultimo)disegna(ultimo)};
var liv=el('fs-livello');if(liv){var l0=q.get('livello');try{l0=l0||localStorage.getItem(KL)}catch(e){}if(l0)liv.value=l0;
 liv.onchange=function(){try{localStorage.setItem(KL,this.value)}catch(e){}limite=LIMITE;if(el('fs-registro').value)carica()}}
function registri(comune,poi){var s=el('fs-registro');s.disabled=true;s.innerHTML='<option value="">…</option>';
 fetch('/goocr/claude/fase/'+CH+'/registri.json?comune='+encodeURIComponent(comune),{credentials:'same-origin'}).then(function(r){return r.json()}).then(function(d){
  var tot=0,fat=0;d.registri.forEach(function(r){tot+=r.totali||0;fat+=r.fatte||0});
  s.innerHTML='<option value="">—</option><option value="tutti">Tutti i registri ('+fat+'/'+tot+')</option>'+d.registri.map(function(r){return '<option value="'+r.id+'">'+esc(r.nome)+(r.totali!=null?' ('+r.fatte+'/'+r.totali+')':'')+'</option>'}).join('');
  s.disabled=false;if(poi)poi()})}
function carica(){var reg=el('fs-registro').value,com=el('fs-comune').value;if(!reg)return;el('fs-info').textContent='carico…'+(reg==='tutti'||!limite?' (può volerci un po’)':'');el('fs-tutte').style.display='none';
 var u=new URL(location);u.searchParams.set('comune',com);u.searchParams.set('registro',reg);if(liv)u.searchParams.set('livello',liv.value);history.replaceState(null,'',u);
 fetch('/goocr/claude/fase/'+CH+'/righe.json?comune='+encodeURIComponent(com)+'&registro='+encodeURIComponent(reg)+'&limite='+limite+(liv?'&livello='+encodeURIComponent(liv.value):''),{credentials:'same-origin'}).then(function(r){return r.json()}).then(function(d){
  if(d.errore){el('fs-info').textContent=d.errore;return}ultimo=d;disegna(d);
  el('fs-info').textContent=d.righe.length+' righe · '+esc(d.registro)+' · '+d.secondi+' s'+(d.altre?' · prime '+d.righe.length+': restringi con i filtri, scegli il livello pagina, o':'');
  el('fs-tutte').style.display=d.altre?'':'none'})}
el('fs-tutte').onclick=function(){limite=0;carica()};
function g(cols,k){return cols.map(function(c){return Object.assign({},c,{g:k})})}
/* registri senza pagina né riga (persone, pacchetti, run): niente anteprime, niente collegamenti alla pagina */
function conImg(d){return !!d.immagine&&d.righe.length>0&&(d.hover==='riga'?d.righe[0].riga!=null:d.righe[0].parte!=null)}
function disegna(d){
 var cols=g(d.colonne_input,'in').concat(g(d.colonne_parametri||[],'par'),g(d.colonne_output,'out')),striscia=d.immagine==='striscia';
 el('fs-img-l').textContent=striscia?'strisce in tabella':'anteprime in tabella';el('fs-img').parentNode.style.display=conImg(d)?'':'none';
 if(conImg(d)&&el('fs-img').checked)cols.splice(striscia?3:0,0,striscia?{k:'riga',n:'Striscia',g:'in',html:function(r){return '<img class="fs-str" loading="lazy" src="/archivio/riga/'+r.riga+'.png" alt="">'}}
  :{k:'parte',n:'Anteprima',g:'in',html:function(r){return '<img class="fs-mini" loading="lazy" src="/anteprima/'+r.parte+'.jpg'+(d.linee?'?linee=1':'')+'" alt="">'}});
 el('fs-tab').innerHTML='';
 var lin=d.linee?'?linee=1':'',opt={cols:cols,gruppi:GRUPPI,ordina:d.ordina||'pagina',dir:d.dir||1,fisse:1,clic:function(r){if(d.apri_link&&r.link){location.href=r.link;return}dettaglio(r,d)}};
 if(d.azioni&&d.azioni.length){opt.azioni=function(r){return d.azioni.map(function(a){return '<button class="icon-btn" data-azione="'+a.k+'" title="'+esc(a.t)+'">'+a.n+'</button>'}).join('')};
  opt.azione=function(a,r){var o={azione:a,parte:r.parte,id:r.id};if(a==='nota'){var n=prompt('Nota su questa pagina:',r.nota||'');if(n===null)return;o.nota=n}
   fetch('/goocr/claude/fase/'+CH+'/azione.json',{method:'POST',credentials:'same-origin',headers:{'Content-Type':'application/json','X-CSRFToken':ELP.csrf()},body:JSON.stringify(o)})
   .then(function(x){return x.json()}).then(function(x){if(x.errore){el('fs-info').textContent=x.errore;return}Object.assign(r,x.riga);tab.disegna()})}}
 tab=new ElTab(el('fs-tab'),opt);tab.dati(d.righe)}
function scrPannello(){var p=document.getElementById('scr-pannello');
  if(!p){p=document.createElement('div');p.id='scr-pannello';
   p.setAttribute('style','position:fixed;top:0;right:0;bottom:0;width:min(680px,100vw);min-height:0;overflow:auto;background:var(--bg,#fff);color:var(--tx,#202124);font-size:var(--fs,14px);box-shadow:-4px 0 18px rgba(0,0,0,.25);z-index:1000;padding:12px 14px;box-sizing:border-box;display:none');
   p.innerHTML='<div class="row" style="justify-content:space-between;align-items:center"><b data-titolo>Scrittore</b><button class="btn btn-o btn-s" data-chiudi>✕ chiudi</button></div><div data-det style="margin-top:10px"></div>';
   document.body.appendChild(p);p.querySelector('[data-chiudi]').onclick=function(){p.style.display='none'};
   document.addEventListener('keydown',function(e){if(e.key==='Escape')p.style.display='none'})}
  return p}
function dettaglio(r,d){var b=el('fs-dett');b.style.display='';
 if(d.strisce){var p=scrPannello();p.querySelector('[data-titolo]').textContent=r.scrittore||'Scrittore';
  p.querySelector('[data-det]').innerHTML='<div class="small muted">dal '+esc(r.inizio)+' al '+esc(r.fine)+' · '+esc(r.comuni)+' · atti '+esc(r.atti)+' · righe '+esc(r.righe_n)+'</div><img src="/scrittori/'+r.id+'/strisce.png" style="max-width:100%;margin-top:8px;border:1px solid #ddd6c8;border-radius:4px;background:#fff">';
  p.style.display='block';return}
 var img=!conImg(d)?'':d.hover==='riga'?'<img src="/archivio/riga/'+r.riga+'.png" style="max-width:100%;max-height:160px;border-radius:4px;background:#fff">':'<img src="/anteprima/'+r.parte+'.jpg?w=g'+(d.linee?'&linee=1':'')+'" style="max-height:360px;border-radius:4px">';
 var altri='';if(d.hover==='riga'){var vs=d.righe.filter(function(x){return x.riga===r.riga});
  /* confronto dei modelli sulla stessa riga: ElTab (la riga aperta è evidenziata); copie dei dati, perché ElTab scrive _i nelle righe */
  altri='<div data-altri class="small" style="max-height:9999px"></div>'}
 b.innerHTML='<div class="col" style="gap:8px"><b>'+esc(r.registro||'')+(r.pagina!=null&&r.pagina!==''?' · pagina '+esc(r.pagina):'')+(r.n_riga?' · riga '+esc(r.n_riga):'')+'</b>'+img+altri
 +'<div class="small">'+Object.keys(r).filter(function(k){return ['id','parte','documento','registro','riga','testo','_i','link'].indexOf(k)<0&&r[k]!==''}).map(function(k){return '<span class="muted">'+esc(k)+'</span> '+esc(r[k])}).join(' · ')+'</div>'
 +(r.link?'<div class="row wrap"><a class="btn btn-s" href="'+r.link+'">Apri</a></div>':'')+(r.parte!=null&&r.documento!=null?'<div class="row wrap"><a class="btn btn-o btn-s" href="/goocr/claude/pagina/'+r.parte+'/">Pagina elParet</a>'
 +'<a class="btn btn-o btn-s" href="/document/'+r.documento+'/part/'+r.parte+'/edit/">Editor eScriptorium</a></div>':'')+'</div>';
 var ba=b.querySelector('[data-altri]');if(ba){var ta=new ElTab(ba,{cols:[{k:'modello',n:'Modello'},{k:'testo',n:'Testo',cls:'wr'},{k:'conf',n:'Conf.',cls:'num'}],ordina:'modello',clic:function(){}});
  ta.aperta=r.id;ta.dati(vs.map(function(x){return {id:x.id,modello:x.modello,testo:x.testo,conf:x.conf}}))}
 b.scrollIntoView({behavior:'smooth',block:'nearest'})}
/* immagine al passaggio del mouse: la striscia della riga o l'anteprima della pagina, una sola, caricata quando serve */
var hv=el('fs-hover'),hvK=null;
el('fs-tab').addEventListener('mouseover',function(e){var tr=e.target.closest('tr[data-i]');if(!tr||!tab||!ultimo||!conImg(ultimo)){hv.style.display='none';return}
 var r=tab.righe[+tr.dataset.i];if(!r)return;var k=ultimo.hover==='riga'?'r'+r.riga:'p'+r.parte;
 if(hvK!==k){hvK=k;hv.innerHTML=ultimo.hover==='riga'?'<img src="/archivio/riga/'+r.riga+'.png" style="display:block;max-width:min(900px,90vw);max-height:160px">':'<img src="/anteprima/'+r.parte+'.jpg'+(ultimo.linee?'?linee=1':'')+'" style="display:block;max-height:300px">'}
 hv.style.display='block';posiziona(e)});
el('fs-tab').addEventListener('mousemove',posiziona);
el('fs-tab').addEventListener('mouseleave',function(){hv.style.display='none'});
function posiziona(e){if(hv.style.display==='none')return;var w=hv.offsetWidth||240,h=hv.offsetHeight||310,x=e.clientX+18,y=e.clientY+18;if(x+w>innerWidth)x=Math.max(4,e.clientX-w-18);if(y+h>innerHeight)y=Math.max(4,e.clientY-h-18);hv.style.left=x+'px';hv.style.top=y+'px'}
el('fs-comune').onchange=function(){el('fs-carica').disabled=true;if(this.value)registri(this.value,function(){el('fs-carica').disabled=!el('fs-registro').value})};
el('fs-registro').onchange=function(){el('fs-carica').disabled=!this.value;limite=LIMITE};
el('fs-carica').onclick=function(){limite=LIMITE;carica()};
var c0=q.get('comune')||(PRED_C!=null?String(PRED_C):''),r0=q.get('registro')||(PRED_R!=null?String(PRED_R):'');
if(c0){el('fs-comune').value=c0;registri(c0,function(){if(r0){el('fs-registro').value=r0;el('fs-carica').disabled=!el('fs-registro').value;if(el('fs-registro').value)carica()}})}
})();
"""

# registro degli scrittori (fase 11): scrittori_registro.py
from . import scrittori_registro as _scrittori_registro  # noqa: E402
FORNITORI['scrit'] = _scrittori_registro._righe_scrittori

# fase 10 (Indicizzazione): tabella dei titoli di chi firma, per registro (titoli.py)
def _titoli_indicizzazione(user, docs, opz):
    from .models import TitoloFirma, TitoloRegistro
    from .titoli import titolo_registro
    righe = []
    for doc in docs.order_by('name')[:300]:
        titolo, quota = titolo_registro(doc.name)
        righe.append({'id': doc.pk, 'registro': doc.name, 'titolo': titolo or '—', 'quota': quota})
    candidati = [{'id': 'c%d' % t.pk, 'registro': 'parola: ' + t.parola, 'titolo': t.titolo or 'da approvare',
                  'quota': t.occorrenze, 'confidenza': round(t.confidenza or 0, 1)} for t in TitoloFirma.objects.filter(stato='candidato').order_by('-occorrenze')[:200]]
    if (opz or {}).get('livello') == 'candidati':
        righe = candidati
    return {'colonne_input': [{'k': 'registro', 'n': 'Registro'}],
            'colonne_parametri': [{'k': 'titolo', 'n': 'Titolo'}],
            'colonne_output': [{'k': 'quota', 'n': 'Quota / occorrenze', 'cls': 'num'}, {'k': 'confidenza', 'n': 'Conf. OCR', 'cls': 'num'}],
            'righe': righe, 'altre': False, 'hover': 'riga'}


FORNITORI['ind'] = _titoli_indicizzazione
LIVELLI['ind'] = [('registri', 'Titoli per registro'), ('candidati', 'Parole candidate')]

