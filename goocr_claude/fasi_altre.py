"""elParet: registri delle altre fasi (SPECIFICHE.md, sezione C: «la ricetta, fase per fase»).

Ogni fornitore segue la ricetta della fase 9 (fase.py): restituisce colonne in tre gruppi, righe, `altre`, `hover`,
`immagine`; i conteggi sono una sola query aggregata. Il modulo si importa in fondo a fase.py, che lo registra in
FORNITORI e CONTEGGI: la pagina, il JavaScript e il menù esistono già per tutte le chiavi.

Fasi qui: 10 Indicizzazione (ind). Le altre seguono nell'ordine della sezione C.
"""
from django.db.models import Count, Max, Q

from .fase import AZIONI, CONTEGGI, FORNITORI, LIMITE_RIGHE, STATI, _lavori, _nome_breve, _ora, _parametri_lavoro


# ---------------------------------------------------------------- 10 Indicizzazione (ind)
# Unità: la pagina. INPUT: registro, pagina, righe segmentate, tipo di pagina (PaginaAuto).
# PARAMETRI: regola di estrazione (tipo del registro, da Fonte), durata e dispositivo del lavoro di indicizzazione.
# OUTPUT: esito, eventi estratti, avvisi, eventi corretti a mano, quando (StatoPagina.indicizzata_il).

def _conteggi_ind(docs):
    """Per registro: pagine indicizzate (StatoPagina.indicizzata_il) / pagine totali."""
    from core.models import DocumentPart
    from .models import StatoPagina
    tot = dict(DocumentPart.objects.filter(document__in=docs).order_by().values('document_id')
               .annotate(n=Count('pk')).values_list('document_id', 'n'))
    fatte = dict(StatoPagina.objects.filter(parte__document__in=docs, indicizzata_il__isnull=False).order_by()
                 .values('parte__document_id').annotate(n=Count('pk')).values_list('parte__document_id', 'n'))
    return {d: (fatte.get(d, 0), n) for d, n in tot.items()}


def _righe_ind(user, docs, opz):
    from core.models import DocumentPart, Line
    from .models import Evento, Fonte, PaginaAuto, StatoPagina
    limite = opz.get('limite', LIMITE_RIGHE) or 0
    qs = (DocumentPart.objects.filter(document__in=docs).order_by('document__name', 'order')
          .values('pk', 'order', 'document_id', 'document__name'))
    parti = list(qs[:limite + 1] if limite else qs)
    altre = bool(limite) and len(parti) > limite
    parti = parti[:limite] if limite else parti

    righe_seg = dict(Line.objects.filter(document_part__document__in=docs).order_by()
                     .values('document_part_id').annotate(n=Count('pk')).values_list('document_part_id', 'n'))
    tipo = dict(PaginaAuto.objects.filter(parte__document__in=docs).values_list('parte_id', 'tipo'))
    stato = dict(StatoPagina.objects.filter(parte__document__in=docs).values_list('parte_id', 'indicizzata_il'))
    regola = {}
    for parte_id, tipo_doc in Fonte.objects.filter(parte__document__in=docs).values_list('parte_id', 'tipo_documento'):
        if tipo_doc:
            regola[parte_id] = tipo_doc
    eventi = {x['fonte__parte_id']: x for x in (
        Evento.objects.filter(fonte__parte__document__in=docs).order_by()
        .values('fonte__parte_id').annotate(n=Count('pk'), avvisi=Count('pk', filter=~Q(avvisi='')),
                                            corretti=Count('pk', filter=Q(corretto_a_mano=True))))}
    lavori = _lavori(docs, 'goocr_claude.indicizza')

    righe = []
    for p in parti:
        pk = p['pk']
        ev = eventi.get(pk, {})
        lav = lavori.get((pk, ''))
        par = _parametri_lavoro(lav)
        if pk in stato and stato[pk]:
            esito = 'fatta'
        elif lav and lav['workflow_state'] == 2:
            esito = 'errore'
        elif lav and lav['workflow_state'] in (0, 1):
            esito = STATI[lav['workflow_state']]
        elif righe_seg.get(pk):
            esito = 'da fare'
        else:
            esito = 'non segmentata'
        quando = _ora(stato[pk]) if stato.get(pk) else par['quando_lavoro']
        righe.append({
            'id': str(pk), 'parte': pk, 'documento': p['document_id'],
            'registro': _nome_breve(p['document__name']), 'pagina': p['order'] + 1,
            'righe': righe_seg.get(pk, 0), 'tipo_pagina': tipo.get(pk, ''),
            'regola': regola.get(pk, ''), 'dispositivo': par['dispositivo'], 'durata': par['durata'],
            'esito': esito, 'eventi': ev.get('n', 0), 'avvisi': ev.get('avvisi', 0), 'corretti': ev.get('corretti', 0),
            'quando': quando,
        })
    return {
        'colonne_input': [{'k': 'registro', 'n': 'Registro'}, {'k': 'pagina', 'n': 'Pag.', 'cls': 'num'},
                          {'k': 'righe', 'n': 'Righe', 'cls': 'num'}, {'k': 'tipo_pagina', 'n': 'Tipo pagina'}],
        'colonne_parametri': [{'k': 'regola', 'n': 'Regola', 'cls': 'b'}, {'k': 'dispositivo', 'n': 'Disp.'},
                              {'k': 'durata', 'n': 'Durata s', 'cls': 'num'}],
        'colonne_output': [{'k': 'esito', 'n': 'Esito'}, {'k': 'eventi', 'n': 'Eventi', 'cls': 'num'},
                           {'k': 'avvisi', 'n': 'Avvisi', 'cls': 'num'}, {'k': 'corretti', 'n': 'Corretti a mano', 'cls': 'num'},
                           {'k': 'quando', 'n': 'Quando'}],
        'righe': righe, 'altre': altre, 'hover': 'pagina', 'immagine': 'anteprima',
    }




# ---------------------------------------------------------------- 7 Pulizia pagina (pul)
# Unità: la pagina. INPUT: registro, pagina, linee, ritaglio salvato (origine). PARAMETRI: opzioni del progetto
# (ritaglio, strisce), dispositivo (CPU), durata del lavoro. OUTPUT: esito (pulita / da rifare se le opzioni sono
# cambiate da allora / in coda / errore / da fare), linee dopo la pulizia, quando.

def _opzioni_progetti(docs):
    """progetto -> firma delle opzioni attuali (come coerenza.firma) e testo leggibile."""
    from .coerenza import firma
    from .models import OpzioniProgetto
    ids = set(docs.values_list('project_id', flat=True))
    opz = {o.progetto_id: o for o in OpzioniProgetto.objects.filter(progetto_id__in=ids)}
    out = {}
    for pid in ids:
        o = opz.get(pid)
        rit = bool(o and o.ritagli)
        stri = bool(o and o.strisce)
        out[pid] = (firma(pid), f"ritaglio {'sì' if rit else 'no'} · strisce {'sì' if stri else 'no'}")
    return out


def _conteggi_pul(docs):
    """Per registro: pagine pulite (StatoPagina.pulita_il) / pagine totali."""
    from core.models import DocumentPart
    from .models import StatoPagina
    tot = dict(DocumentPart.objects.filter(document__in=docs).order_by().values('document_id')
               .annotate(n=Count('pk')).values_list('document_id', 'n'))
    fatte = dict(StatoPagina.objects.filter(parte__document__in=docs, pulita_il__isnull=False).order_by()
                 .values('parte__document_id').annotate(n=Count('pk')).values_list('parte__document_id', 'n'))
    return {d: (fatte.get(d, 0), n) for d, n in tot.items()}


def _righe_pul(user, docs, opz):
    from core.models import DocumentPart, Line
    from .models import Ritaglio, StatoPagina
    limite = opz.get('limite', LIMITE_RIGHE) or 0
    qs = (DocumentPart.objects.filter(document__in=docs).order_by('document__name', 'order')
          .values('pk', 'order', 'document_id', 'document__name', 'document__project_id'))
    parti = list(qs[:limite + 1] if limite else qs)
    altre = bool(limite) and len(parti) > limite
    parti = parti[:limite] if limite else parti

    linee = dict(Line.objects.filter(document_part__document__in=docs).order_by()
                 .values('document_part_id').annotate(n=Count('pk')).values_list('document_part_id', 'n'))
    ritagli = dict(Ritaglio.objects.filter(parte__document__in=docs).values_list('parte_id', 'origine'))
    stato = {x['parte_id']: x for x in StatoPagina.objects.filter(parte__document__in=docs)
             .values('parte_id', 'pulita_il', 'pulita_con')}
    progetti = _opzioni_progetti(docs)
    lavori = _lavori(docs, 'goocr_claude.pulizia')

    righe = []
    for p in parti:
        pk = p['pk']
        firma_att, testo_opz = progetti.get(p['document__project_id'], ('-', ''))
        st = stato.get(pk, {})
        lav = lavori.get((pk, ''))
        par = _parametri_lavoro(lav)
        if st.get('pulita_il'):
            esito = 'pulita' if st.get('pulita_con') == firma_att else 'da rifare (opzioni cambiate)'
        elif lav and lav['workflow_state'] == 2:
            esito = 'errore'
        elif lav and lav['workflow_state'] in (0, 1):
            esito = STATI[lav['workflow_state']]
        elif linee.get(pk):
            esito = 'da fare'
        else:
            esito = 'non segmentata'
        quando = _ora(st['pulita_il']) if st.get('pulita_il') else par['quando_lavoro']
        righe.append({
            'id': str(pk), 'parte': pk, 'documento': p['document_id'],
            'registro': _nome_breve(p['document__name']), 'pagina': p['order'] + 1,
            'linee': linee.get(pk, 0), 'ritaglio': ritagli.get(pk, '') or 'no',
            'opzioni': testo_opz, 'dispositivo': par['dispositivo'], 'durata': par['durata'],
            'esito': esito, 'linee_dopo': linee.get(pk, 0) if st.get('pulita_il') else '', 'quando': quando,
        })
    return {
        'colonne_input': [{'k': 'registro', 'n': 'Registro'}, {'k': 'pagina', 'n': 'Pag.', 'cls': 'num'},
                          {'k': 'linee', 'n': 'Linee prima', 'cls': 'num'}, {'k': 'ritaglio', 'n': 'Ritaglio salvato'}],
        'colonne_parametri': [{'k': 'opzioni', 'n': 'Opzioni del progetto'}, {'k': 'dispositivo', 'n': 'Disp.'},
                              {'k': 'durata', 'n': 'Durata s', 'cls': 'num'}],
        'colonne_output': [{'k': 'esito', 'n': 'Esito', 'cls': 'b'}, {'k': 'linee_dopo', 'n': 'Linee dopo', 'cls': 'num'},
                           {'k': 'quando', 'n': 'Quando'}],
        'righe': righe, 'altre': altre, 'hover': 'pagina', 'immagine': 'anteprima',
    }


FORNITORI['ind'] = _righe_ind
CONTEGGI['ind'] = _conteggi_ind
FORNITORI['pul'] = _righe_pul
CONTEGGI['pul'] = _conteggi_pul


# ---------------------------------------------------------------- 5 Rete neurale (rete) e 6 Vettorizzazione (vett)
# Stessa segmentazione vista da due lati. Il lavoro di segmentazione scrive nei messaggi i tempi delle due sottofasi
# («tempi rete=… s vettorizzazione=… s»), la memoria e le dimensioni dell'immagine; il dispositivo reale lo legge
# dispositivo.reale. Per pagina conta il lavoro più recente.

_RX_TEMPI = None


def _tempi_segmentazione(messaggi):
    """(rete s, vettorizzazione s, dimensioni 'W×H') dai messaggi del lavoro di segmentazione."""
    import re
    global _RX_TEMPI
    if _RX_TEMPI is None:
        _RX_TEMPI = (re.compile(r'tempi rete=([\d.]+) s vettorizzazione=([\d.]+) s'),
                     re.compile(r'immagine=\((\d+), (\d+)\)'))
    t, im = _RX_TEMPI
    m, mi = t.search(messaggi or ''), im.search(messaggi or '')
    return (float(m.group(1)) if m else '', float(m.group(2)) if m else '',
            f'{mi.group(1)}×{mi.group(2)}' if mi else '')


def _segmentazione_per_pagina(docs):
    """Il lavoro di segmentazione più recente per pagina (qualunque modello)."""
    best = {}
    for (parte_id, _modello), lav in _lavori(docs, 'core.tasks.segment').items():
        cur = best.get(parte_id)
        if cur is None or (lav['queued_at'] or 0) > (cur['queued_at'] or 0):
            best[parte_id] = lav
    return best


def _conteggi_rete(docs):
    """Per registro: pagine segmentate (StatoPagina.segmentata_il) / pagine totali."""
    from core.models import DocumentPart
    from .models import StatoPagina
    tot = dict(DocumentPart.objects.filter(document__in=docs).order_by().values('document_id')
               .annotate(n=Count('pk')).values_list('document_id', 'n'))
    fatte = dict(StatoPagina.objects.filter(parte__document__in=docs, segmentata_il__isnull=False).order_by()
                 .values('parte__document_id').annotate(n=Count('pk')).values_list('parte__document_id', 'n'))
    return {d: (fatte.get(d, 0), n) for d, n in tot.items()}


def _righe_segmentazione(docs, opz, fase):
    """fase 'rete' (5) o 'vett' (6): stessa unità, colonne diverse."""
    from core.models import Block, DocumentPart, Line
    from .models import StatoPagina
    limite = opz.get('limite', LIMITE_RIGHE) or 0
    qs = (DocumentPart.objects.filter(document__in=docs).order_by('document__name', 'order')
          .values('pk', 'order', 'document_id', 'document__name'))
    parti = list(qs[:limite + 1] if limite else qs)
    altre = bool(limite) and len(parti) > limite
    parti = parti[:limite] if limite else parti

    linee = {x['document_part_id']: x for x in (
        Line.objects.filter(document_part__document__in=docs).order_by()
        .values('document_part_id').annotate(tot=Count('pk'), base=Count('pk', filter=Q(baseline__isnull=False)),
                                             poligoni=Count('pk', filter=Q(mask__isnull=False))))}
    regioni = dict(Block.objects.filter(document_part__document__in=docs).order_by()
                   .values('document_part_id').annotate(n=Count('pk')).values_list('document_part_id', 'n'))
    stato = dict(StatoPagina.objects.filter(parte__document__in=docs).values_list('parte_id', 'segmentata_il'))
    lavori = _segmentazione_per_pagina(docs)
    from .fase import _parametri_lavoro
    from .fase import _nome_modello

    righe = []
    for p in parti:
        pk = p['pk']
        lin = linee.get(pk, {})
        lav = lavori.get(pk)
        par = _parametri_lavoro(lav)
        rete_s, vett_s, dim = _tempi_segmentazione(lav['messages'] if lav else '')
        modello = _nome_modello(lav['ocr_model__name'] or '')[0] if lav and lav.get('ocr_model__name') else ''
        if lav and lav['workflow_state'] == 2:
            esito = 'errore'
        elif lav and lav['workflow_state'] in (0, 1):
            esito = STATI[lav['workflow_state']]
        elif stato.get(pk):
            esito = 'fatta'
        elif lin.get('tot'):
            esito = 'da fare'
        else:
            esito = 'da fare'
        base = {'id': str(pk), 'parte': pk, 'documento': p['document_id'],
                'registro': _nome_breve(p['document__name']), 'pagina': p['order'] + 1,
                'baseline': lin.get('base', 0), 'quando': _ora(stato[pk]) if stato.get(pk) else par['quando_lavoro'],
                'esito': esito}
        if fase == 'rete':
            base.update({'dimensioni': dim, 'modello': modello, 'dispositivo': par['dispositivo'],
                         'regioni': regioni.get(pk, 0), 'rete_s': rete_s, 'durata': par['durata']})
        else:
            base.update({'modello': 'Vettorizzazione kraken', 'dispositivo': 'CPU', 'vett_s': vett_s,
                         'linee': lin.get('tot', 0), 'poligoni': lin.get('poligoni', 0), 'durata': par['durata']})
        righe.append(base)

    if fase == 'rete':
        colonne = {
            'colonne_input': [{'k': 'registro', 'n': 'Registro'}, {'k': 'pagina', 'n': 'Pag.', 'cls': 'num'},
                              {'k': 'dimensioni', 'n': 'Immagine px'}],
            'colonne_parametri': [{'k': 'modello', 'n': 'Modello', 'cls': 'b'}, {'k': 'dispositivo', 'n': 'Disp.'},
                                  {'k': 'durata', 'n': 'Durata s', 'cls': 'num'}],
            'colonne_output': [{'k': 'regioni', 'n': 'Regioni', 'cls': 'num'}, {'k': 'baseline', 'n': 'Baseline', 'cls': 'num'},
                               {'k': 'rete_s', 'n': 'Rete s', 'cls': 'num'}, {'k': 'esito', 'n': 'Esito'},
                               {'k': 'quando', 'n': 'Quando'}],
        }
    else:
        colonne = {
            'colonne_input': [{'k': 'registro', 'n': 'Registro'}, {'k': 'pagina', 'n': 'Pag.', 'cls': 'num'},
                              {'k': 'baseline', 'n': 'Baseline', 'cls': 'num'}],
            'colonne_parametri': [{'k': 'modello', 'n': 'Metodo'}, {'k': 'dispositivo', 'n': 'Disp.'},
                                  {'k': 'durata', 'n': 'Durata s', 'cls': 'num'}],
            'colonne_output': [{'k': 'linee', 'n': 'Linee', 'cls': 'num'}, {'k': 'poligoni', 'n': 'Poligoni', 'cls': 'num'},
                               {'k': 'vett_s', 'n': 'Vettorizzazione s', 'cls': 'num'}, {'k': 'esito', 'n': 'Esito'},
                               {'k': 'quando', 'n': 'Quando'}],
        }
    colonne.update({'righe': righe, 'altre': altre, 'hover': 'pagina', 'immagine': 'anteprima'})
    return colonne


def _righe_rete(user, docs, opz):
    return _righe_segmentazione(docs, opz, 'rete')


def _righe_vett(user, docs, opz):
    return _righe_segmentazione(docs, opz, 'vett')


def _conteggi_vett(docs):
    """Per registro: pagine con almeno un poligono / pagine totali."""
    from core.models import DocumentPart, Line
    tot = dict(DocumentPart.objects.filter(document__in=docs).order_by().values('document_id')
               .annotate(n=Count('pk')).values_list('document_id', 'n'))
    con = {}
    for d, parte in (Line.objects.filter(document_part__document__in=docs, mask__isnull=False).order_by()
                     .values_list('document_part__document_id', 'document_part_id').distinct()):
        con.setdefault(d, set()).add(parte)
    return {d: (len(con.get(d, ())), n) for d, n in tot.items()}


FORNITORI['rete'] = _righe_rete
CONTEGGI['rete'] = _conteggi_rete
FORNITORI['vett'] = _righe_vett
CONTEGGI['vett'] = _conteggi_vett


# ---------------------------------------------------------------- 11 Correzione a mano (corr)
# Unità: la riga corretta a mano. INPUT: registro, pagina, riga, lettura automatica (testo, confidenza), striscia
# (hover). PARAMETRI: modello della lettura automatica, chi ha corretto. OUTPUT: testo corretto, differenza, quando.
# La coppia è la LineTranscription «Manuale - …» e quella automatica più recente della stessa riga.

def _conteggi_corr(docs):
    """Per registro: righe con una correzione a mano / righe segmentate."""
    from core.models import Line, LineTranscription
    from .pagine import PREFISSO_MANUALE
    tot = dict(Line.objects.filter(document_part__document__in=docs, baseline__isnull=False).order_by()
               .values('document_part__document_id').annotate(n=Count('pk'))
               .values_list('document_part__document_id', 'n'))
    fatte = {}
    for d, riga in (LineTranscription.objects.filter(transcription__document__in=docs,
                                                     transcription__name__startswith=PREFISSO_MANUALE)
                    .exclude(content='').order_by()
                    .values_list('transcription__document_id', 'line_id').distinct()):
        fatte[d] = fatte.get(d, 0) + 1
    return {d: (fatte.get(d, 0), n) for d, n in tot.items()}


def _righe_corr(user, docs, opz):
    import difflib
    from core.models import LineTranscription
    from .pagine import PREFISSO_MANUALE
    limite = opz.get('limite', LIMITE_RIGHE) or 0
    manuali = (LineTranscription.objects.filter(transcription__document__in=docs,
                                                transcription__name__startswith=PREFISSO_MANUALE)
               .exclude(content='').select_related('line__document_part__document', 'transcription')
               .order_by('line__document_part__document__name', 'line__document_part__order', 'line__order')
               .values('pk', 'line_id', 'content', 'version_updated_at', 'version_author', 'transcription_id',
                       'line__document_part_id', 'line__document_part__order', 'line__document_part__document_id',
                       'line__document_part__document__name', 'line__order'))
    manuali = list(manuali[:limite + 1] if limite else manuali)
    altre = bool(limite) and len(manuali) > limite
    manuali = manuali[:limite] if limite else manuali

    linee = [m['line_id'] for m in manuali]
    automatiche = {}
    for lt in (LineTranscription.objects.filter(line_id__in=linee).exclude(transcription__name__startswith=PREFISSO_MANUALE)
               .order_by('line_id', '-version_updated_at').values('line_id', 'content', 'avg_confidence', 'transcription__name')):
        automatiche.setdefault(lt['line_id'], lt)     # la più recente per riga

    righe = []
    for m in manuali:
        auto = automatiche.get(m['line_id'], {})
        testo_auto = auto.get('content') or ''
        rapporto = difflib.SequenceMatcher(None, testo_auto, m['content']).ratio()
        from .fase import _nome_modello
        modello = _nome_modello(auto.get('transcription__name') or '')[0]
        righe.append({
            'id': f"{m['line_id']}-{m['transcription_id']}", 'riga': m['line_id'], 'parte': m['line__document_part_id'],
            'documento': m['line__document_part__document_id'],
            'registro': _nome_breve(m['line__document_part__document__name']),
            'pagina': m['line__document_part__order'] + 1, 'n_riga': m['line__order'] + 1,
            'automatica': testo_auto[:120], 'confidenza': round(auto['avg_confidence']) if auto.get('avg_confidence') is not None else '',
            'modello': modello, 'chi': m['version_author'] or '',
            'corretta': m['content'][:120], 'differenza': f"{round((1 - rapporto) * 100)}%" if testo_auto else 'nuova',
            'quando': _ora(m['version_updated_at']) if m['version_updated_at'] else '',
        })
    return {
        'colonne_input': [{'k': 'registro', 'n': 'Registro'}, {'k': 'pagina', 'n': 'Pag.', 'cls': 'num'},
                          {'k': 'n_riga', 'n': 'Riga', 'cls': 'num'}, {'k': 'automatica', 'n': 'Lettura automatica'},
                          {'k': 'confidenza', 'n': 'Conf. %', 'cls': 'num'}],
        'colonne_parametri': [{'k': 'modello', 'n': 'Modello', 'cls': 'b'}, {'k': 'chi', 'n': 'Chi'}],
        'colonne_output': [{'k': 'corretta', 'n': 'Testo corretto'}, {'k': 'differenza', 'n': 'Differenza', 'cls': 'num'},
                           {'k': 'quando', 'n': 'Quando'}],
        'righe': righe, 'altre': altre, 'hover': 'riga', 'immagine': 'striscia',
    }


FORNITORI['corr'] = _righe_corr
CONTEGGI['corr'] = _conteggi_corr


# ---------------------------------------------------------------- 14 Addestramento (addes)
# Unità: il run di addestramento (TaskReport train/segtrain). Il modello prodotto porta i dati del training: righe,
# epoche, precisione, modello di partenza (parent). Il run non è legato a un registro: il registro mostra tutti i run
# (limite compreso). Nessun conteggio per pagina: CONTEGGI restituisce {}.

_METODI_ADDESTRAMENTO = ['core.tasks.train', 'core.tasks.segtrain', 'core.tasks.train_from_collection',
                         'core.tasks.segtrain_from_collection']


def _conteggi_addes(docs):
    return {}


def _righe_addes(user, docs, opz):
    from reporting.models import TaskReport
    limite = opz.get('limite', LIMITE_RIGHE) or 0
    qs = (TaskReport.objects.filter(method__in=_METODI_ADDESTRAMENTO)
          .select_related('ocr_model', 'ocr_model__parent').order_by('-queued_at'))
    runs = list(qs[:limite + 1] if limite else qs)
    altre = bool(limite) and len(runs) > limite
    runs = runs[:limite] if limite else runs
    from .fase import _parametri_lavoro
    righe = []
    for r in runs:
        m = r.ocr_model
        par = _parametri_lavoro({'started_at': r.started_at, 'done_at': r.done_at, 'messages': r.messages,
                                 'queued_at': r.queued_at, 'method': r.method})
        acc = m.training_accuracy if m else None
        if acc is not None and acc <= 1:
            acc = acc * 100
        righe.append({
            'id': str(r.pk), 'run': r.pk, 'metodo': r.method.rsplit('.', 1)[-1],
            'righe': m.training_total if m and m.training_total is not None else '',
            'partenza': m.parent.name if m and m.parent_id else '',
            'dispositivo': par['dispositivo'], 'durata': par['durata'],
            'modello': m.name if m else '', 'epoche': m.training_epoch if m and m.training_epoch is not None else '',
            'precisione': round(acc, 2) if acc is not None else '',
            'errori': m.training_errors if m and m.training_errors is not None else '',
            'esito': STATI.get(r.workflow_state, '?'),
            'quando': _ora(r.done_at or r.queued_at) if (r.done_at or r.queued_at) else '',
        })
    return {
        'colonne_input': [{'k': 'run', 'n': 'Run', 'cls': 'num'}, {'k': 'metodo', 'n': 'Tipo'},
                          {'k': 'righe', 'n': 'Righe addestramento', 'cls': 'num'}, {'k': 'partenza', 'n': 'Modello di partenza'}],
        'colonne_parametri': [{'k': 'dispositivo', 'n': 'Disp.'}, {'k': 'durata', 'n': 'Durata s', 'cls': 'num'}],
        'colonne_output': [{'k': 'modello', 'n': 'Modello prodotto', 'cls': 'b'}, {'k': 'epoche', 'n': 'Epoche', 'cls': 'num'},
                           {'k': 'precisione', 'n': 'Precisione %', 'cls': 'num'}, {'k': 'errori', 'n': 'Errori', 'cls': 'num'},
                           {'k': 'esito', 'n': 'Esito'}, {'k': 'quando', 'n': 'Quando'}],
        'righe': righe, 'altre': altre, 'hover': 'pagina', 'immagine': 'anteprima',
    }


FORNITORI['addes'] = _righe_addes
CONTEGGI['addes'] = _conteggi_addes


# ---------------------------------------------------------------- 4 Classificazione pagina (class)
# Unità: la pagina. INPUT: registro, pagina, file originale (hover = anteprima). PARAMETRI: regola di categorie.py
# (nome del file, posizione nel registro: il tipo viene dal sistema di classificazione). OUTPUT: tipo di pagina
# (PaginaAuto.tipo), corretto a mano (il tipo nell'editor è diverso da quello automatico), aggiornato.

def _conteggi_class(docs):
    """Per registro: pagine classificate (PaginaAuto) / pagine totali."""
    from core.models import DocumentPart
    from .models import PaginaAuto
    tot = dict(DocumentPart.objects.filter(document__in=docs).order_by().values('document_id')
               .annotate(n=Count('pk')).values_list('document_id', 'n'))
    fatte = dict(PaginaAuto.objects.filter(parte__document__in=docs).order_by()
                 .values('parte__document_id').annotate(n=Count('pk')).values_list('parte__document_id', 'n'))
    return {d: (fatte.get(d, 0), n) for d, n in tot.items()}


def _righe_class(user, docs, opz):
    from core.models import DocumentPart
    from .models import PaginaAuto
    limite = opz.get('limite', LIMITE_RIGHE) or 0
    qs = (DocumentPart.objects.filter(document__in=docs).order_by('document__name', 'order')
          .values('pk', 'order', 'document_id', 'document__name', 'original_filename', 'typology__name'))
    parti = list(qs[:limite + 1] if limite else qs)
    altre = bool(limite) and len(parti) > limite
    parti = parti[:limite] if limite else parti
    auto = {x['parte_id']: x for x in PaginaAuto.objects.filter(parte__document__in=docs)
            .values('parte_id', 'tipo', 'aggiornato')}
    righe = []
    for p in parti:
        a = auto.get(p['pk'])
        tipo_auto = a['tipo'] if a else ''
        tipo_editor = p['typology__name'] or ''
        if not a:
            esito = 'da classificare'
            corretto = ''
        else:
            corretto = 'sì' if tipo_editor and tipo_editor != tipo_auto else 'no'
            esito = 'classificata'
        righe.append({
            'id': str(p['pk']), 'parte': p['pk'], 'documento': p['document_id'],
            'registro': _nome_breve(p['document__name']), 'pagina': p['order'] + 1,
            'file': p['original_filename'] or '',
            'regola': 'nome file e posizione nel registro' if a else '',
            'tipo_auto': tipo_auto, 'corretto': corretto, 'esito': esito,
            'aggiornato': _ora(a['aggiornato']) if a else '',
        })
    return {
        'colonne_input': [{'k': 'registro', 'n': 'Registro'}, {'k': 'pagina', 'n': 'Pag.', 'cls': 'num'},
                          {'k': 'file', 'n': 'File originale'}],
        'colonne_parametri': [{'k': 'regola', 'n': 'Regola'}],
        'colonne_output': [{'k': 'tipo_auto', 'n': 'Tipo di pagina', 'cls': 'b'}, {'k': 'corretto', 'n': 'Corretto a mano'},
                           {'k': 'esito', 'n': 'Esito'}, {'k': 'aggiornato', 'n': 'Aggiornato'}],
        'righe': righe, 'altre': altre, 'hover': 'pagina', 'immagine': 'anteprima',
    }


FORNITORI['class'] = _righe_class
CONTEGGI['class'] = _conteggi_class


# ---------------------------------------------------------------- 3 Conversione (conv)
# Unità: la pagina. INPUT: registro, pagina, file originale (nome, MB). PARAMETRI: passo della conversione (conversione,
# compressione, miniatura: quello più recente), dispositivo (CPU), durata. OUTPUT: esito, quando.
_METODI_CONV = ['convert', 'lossless_compression', 'generate_part_thumbnails']
_NOME_CONV = {'convert': 'conversione', 'lossless_compression': 'compressione', 'generate_part_thumbnails': 'miniatura'}


def _conteggi_conv(docs):
    """Per registro: pagine con una conversione riuscita / pagine totali."""
    from core.models import DocumentPart
    from reporting.models import TaskReport
    tot = dict(DocumentPart.objects.filter(document__in=docs).order_by().values('document_id')
               .annotate(n=Count('pk')).values_list('document_id', 'n'))
    fatte = {}
    for d, part in (TaskReport.objects.filter(document__in=docs, method__in=_METODI_CONV, workflow_state=3,
                                              document_part__isnull=False).order_by()
                    .values_list('document_id', 'document_part_id').distinct()):
        fatte[d] = fatte.get(d, 0) + 1
    return {d: (min(fatte.get(d, 0), n), n) for d, n in tot.items()}


def _righe_conv(user, docs, opz):
    from core.models import DocumentPart
    from reporting.models import TaskReport
    limite = opz.get('limite', LIMITE_RIGHE) or 0
    qs = (DocumentPart.objects.filter(document__in=docs).order_by('document__name', 'order')
          .values('pk', 'order', 'document_id', 'document__name', 'original_filename', 'image_file_size'))
    parti = list(qs[:limite + 1] if limite else qs)
    altre = bool(limite) and len(parti) > limite
    parti = parti[:limite] if limite else parti
    ultimo = {}
    for r in (TaskReport.objects.filter(document__in=docs, method__in=_METODI_CONV, document_part__isnull=False)
              .order_by('queued_at').values('document_part_id', 'method', 'workflow_state', 'queued_at',
                                            'started_at', 'done_at', 'messages')):
        ultimo[r['document_part_id']] = r          # l'ultimo in ordine di accodamento
    from .fase import _parametri_lavoro
    righe = []
    for p in parti:
        r = ultimo.get(p['pk'])
        par = _parametri_lavoro(r)
        if r is None:
            esito = 'nessun lavoro registrato'   # i record vecchi possono essere stati ripuliti
        elif r['workflow_state'] == 3:
            esito = 'fatta'
        elif r['workflow_state'] == 2:
            esito = 'errore'
        else:
            esito = STATI.get(r['workflow_state'], '?')
        righe.append({
            'id': str(p['pk']), 'parte': p['pk'], 'documento': p['document_id'],
            'registro': _nome_breve(p['document__name']), 'pagina': p['order'] + 1,
            'file': p['original_filename'] or '',
            'mb': round(p['image_file_size'] / 1e6, 1) if p['image_file_size'] else '',
            'passo': _NOME_CONV.get(r['method'].rsplit('.', 1)[-1], '') if r else '',
            'dispositivo': 'CPU', 'durata': par['durata'], 'esito': esito, 'quando': par['quando_lavoro'],
        })
    return {
        'colonne_input': [{'k': 'registro', 'n': 'Registro'}, {'k': 'pagina', 'n': 'Pag.', 'cls': 'num'},
                          {'k': 'file', 'n': 'File originale'}, {'k': 'mb', 'n': 'MB', 'cls': 'num'}],
        'colonne_parametri': [{'k': 'passo', 'n': 'Passo', 'cls': 'b'}, {'k': 'dispositivo', 'n': 'Disp.'},
                              {'k': 'durata', 'n': 'Durata s', 'cls': 'num'}],
        'colonne_output': [{'k': 'esito', 'n': 'Esito'}, {'k': 'quando', 'n': 'Quando'}],
        'righe': righe, 'altre': altre, 'hover': 'pagina', 'immagine': 'anteprima',
    }


FORNITORI['conv'] = _righe_conv
CONTEGGI['conv'] = _conteggi_conv


# ---------------------------------------------------------------- 1 Scarico zip (scarico) e 2 Caricamento (carico)
# 1: unità il pacchetto zip scaricato da Antenati. Le righe vengono dalla cartella dell'utente (caricamento._righe:
# lista, log dello scaricamento, verifica del file). Il modello `Scarico` non c'è ancora: il registro legge la cartella.
# 2: unità il lotto di caricamento (Lavoro tipo=lotto). I lotti non sono legati a un registro né a una pagina.

def _conteggi_vuoti(docs):
    return {}


def _righe_scarico(user, docs, opz):
    from .caricamento import _cartella, _righe
    d = _cartella(user)
    righe = []
    for nome, (origine, esito, mb) in sorted(_righe(d).items()):
        righe.append({'id': nome, 'nome': nome, 'origine': origine, 'utente': user.username, 'mb': mb,
                      'esito': esito})
    return {
        'colonne_input': [{'k': 'nome', 'n': 'Pacchetto zip'}, {'k': 'origine', 'n': 'Origine'}],
        'colonne_parametri': [{'k': 'utente', 'n': 'Utente'}],
        'colonne_output': [{'k': 'mb', 'n': 'MB', 'cls': 'num'}, {'k': 'esito', 'n': 'Esito'}],
        'righe': righe, 'altre': False, 'hover': 'pagina', 'immagine': 'anteprima',
    }


def _righe_carico(user, docs, opz):
    from goocr_claude.models import Lavoro
    from goocr_claude.lotto import chiudi_lotti_orfani
    chiudi_lotti_orfani()
    limite = opz.get('limite', LIMITE_RIGHE) or 0
    qs = Lavoro.objects.filter(tipo='lotto').order_by('-inizio')
    lotti = list(qs[:limite + 1] if limite else qs)
    altre = bool(limite) and len(lotti) > limite
    lotti = lotti[:limite] if limite else lotti
    righe = []
    for l in lotti:
        msg = (l.messaggio or '').strip().splitlines()
        esito = {'in_corso': 'in corso' if not l.fine else 'in corso (da verificare)', 'fatto': 'fatto',
                 'errore': 'errore', 'interrotto': 'interrotto'}.get(l.stato, l.stato)
        righe.append({
            'id': str(l.pk), 'riferimento': l.riferimento or str(l.pk), 'registro': l.registro or '',
            'utente': l.utente or '', 'dispositivo': l.dispositivo or '',
            'durata': l.durata_secondi() if l.durata_secondi() is not None else '',
            'esito': esito, 'messaggio': (msg[-1][:160] if msg else ''), 'quando': _ora(l.inizio),
        })
    return {
        'colonne_input': [{'k': 'riferimento', 'n': 'Lotto'}, {'k': 'registro', 'n': 'Registro'}],
        'colonne_parametri': [{'k': 'utente', 'n': 'Utente'}, {'k': 'dispositivo', 'n': 'Disp.'},
                              {'k': 'durata', 'n': 'Durata s', 'cls': 'num'}],
        'colonne_output': [{'k': 'esito', 'n': 'Esito'}, {'k': 'messaggio', 'n': 'Messaggio', 'cls': 'muted'},
                           {'k': 'quando', 'n': 'Quando'}],
        'righe': righe, 'altre': altre, 'hover': 'pagina', 'immagine': 'anteprima',
    }


FORNITORI['scarico'] = _righe_scarico
CONTEGGI['scarico'] = _conteggi_vuoti
FORNITORI['carico'] = _righe_carico
CONTEGGI['carico'] = _conteggi_vuoti


# ---------------------------------------------------------------- 13 Oracolo (orac) e 12 Campagna Oracolo (camp)
# 13: unità la pagina con una lettura «Claude» (trascrizione dell'Oracolo). INPUT registro, pagina, righe. PARAMETRI
# modello (Oracolo), chi ha incollato la risposta. OUTPUT righe lette, righe vuote, quando.
# 12: unità il lavoro di campagna (Lavoro tipo campagna). Campagna e Lotto come modelli non ci sono ancora (campagna.py
# tiene lo stato in cache): il registro legge il lavoro registrato.

def _conteggi_orac(docs):
    """Per registro: pagine con una lettura Oracolo / pagine totali."""
    from core.models import DocumentPart, LineTranscription
    tot = dict(DocumentPart.objects.filter(document__in=docs).order_by().values('document_id')
               .annotate(n=Count('pk')).values_list('document_id', 'n'))
    fatte = {}
    for d, part in (LineTranscription.objects.filter(transcription__document__in=docs, transcription__name='Claude')
                    .exclude(content='').order_by().values_list('transcription__document_id', 'line__document_part_id')
                    .distinct()):
        fatte[d] = fatte.get(d, 0) + 1
    return {d: (min(fatte.get(d, 0), n), n) for d, n in tot.items()}


def _righe_orac(user, docs, opz):
    from core.models import LineTranscription
    limite = opz.get('limite', LIMITE_RIGHE) or 0
    agg = (LineTranscription.objects.filter(transcription__document__in=docs, transcription__name='Claude')
           .order_by().values('line__document_part_id', 'line__document_part__document_id',
                              'line__document_part__document__name', 'line__document_part__order')
           .annotate(n=Count('pk'), piene=Count('pk', filter=~Q(content='')), ultimo=Max('version_updated_at'),
                     chi=Max('version_author')))
    agg = list(agg.order_by('line__document_part__document__name', 'line__document_part__order'))
    altre = bool(limite) and len(agg) > limite
    agg = agg[:limite] if limite else agg
    righe = []
    for a in agg:
        righe.append({
            'id': str(a['line__document_part_id']), 'parte': a['line__document_part_id'],
            'documento': a['line__document_part__document_id'],
            'registro': _nome_breve(a['line__document_part__document__name']),
            'pagina': a['line__document_part__order'] + 1, 'righe': a['n'],
            'modello': 'Oracolo', 'chi': a['chi'] or '',
            'lette': a['piene'], 'vuote': a['n'] - a['piene'],
            'quando': _ora(a['ultimo']) if a['ultimo'] else '',
        })
    return {
        'colonne_input': [{'k': 'registro', 'n': 'Registro'}, {'k': 'pagina', 'n': 'Pag.', 'cls': 'num'},
                          {'k': 'righe', 'n': 'Righe', 'cls': 'num'}],
        'colonne_parametri': [{'k': 'modello', 'n': 'Modello', 'cls': 'b'}, {'k': 'chi', 'n': 'Chi ha incollato'}],
        'colonne_output': [{'k': 'lette', 'n': 'Lette', 'cls': 'num'}, {'k': 'vuote', 'n': 'Vuote', 'cls': 'num'},
                           {'k': 'quando', 'n': 'Quando'}],
        'righe': righe, 'altre': altre, 'hover': 'pagina', 'immagine': 'anteprima',
    }


def _righe_camp(user, docs, opz):
    """Le campagne vere (campagna.py, in cache): una riga per campagna che tocca il registro scelto, con il collegamento."""
    from goocr_claude import campagna as C
    doc_ids = set(docs.values_list('pk', flat=True)) if hasattr(docs, 'values_list') else {d.pk for d in docs}
    from core.models import DocumentPart
    righe = []
    for c in C._campagne(user):
        parti = {s['part'] for l in c['lotti'] for s in l}
        reg = dict(DocumentPart.objects.filter(pk__in=parti).values_list('document_id', 'document__name').distinct())
        if not (set(reg) & doc_ids):
            continue
        fatte = tot = completi = 0
        for l in c['lotti']:
            f, t = C._stato_lotto(l)
            fatte += f; tot += t; completi += f > 0          # lotto importato (il filtro può scartare alcune righe)
        stato = 'da fare' if not fatte else ('importata' if completi == len(c['lotti']) else f'{completi}/{len(c["lotti"])} lotti importati')
        righe.append({
            'id': c['id'], 'link': f'/goocr/claude/campagna/{c["id"]}/',
            'campagna': c.get('nome') or c['id'], 'creata': c.get('creata', ''),
            'registri': ', '.join(sorted(_nome_breve(n) for n in reg.values())),
            'trascrizione': (c.get('trascrizione') or '').replace('kraken:', ''),
            'lotti': len(c['lotti']), 'pagine': len(parti),
            'righe': tot, 'lette': fatte, 'stato': stato,
        })
    return {
        'colonne_input': [{'k': 'campagna', 'n': 'Campagna', 'cls': 'b'}, {'k': 'creata', 'n': 'Creata'},
                          {'k': 'registri', 'n': 'Registri'}, {'k': 'pagine', 'n': 'Pagine', 'cls': 'num'}],
        'colonne_parametri': [{'k': 'trascrizione', 'n': 'Trascrizione di confronto'}, {'k': 'lotti', 'n': 'Lotti', 'cls': 'num'}],
        'colonne_output': [{'k': 'lette', 'n': 'Righe importate', 'cls': 'num'}, {'k': 'righe', 'n': 'Righe', 'cls': 'num'},
                           {'k': 'stato', 'n': 'Stato'}],
        'righe': righe, 'altre': False, 'ordina': 'creata', 'dir': -1, 'apri_link': True,
    }


FORNITORI['orac'] = _righe_orac
CONTEGGI['orac'] = _conteggi_orac
FORNITORI['camp'] = _righe_camp
CONTEGGI['camp'] = _conteggi_vuoti


# ---------------------------------------------------------------- 17 Albero (albero)
# Unità: la persona del GEDCOM caricato (interesse.albero). INPUT i dati del file (livello, nome, cognome, nascita, morte,
# luogo, genitori); PARAMETRI quale file e quando è stato caricato; OUTPUT quanti eventi dell'archivio le sono stati
# abbinati (InteresseEvento), su quante pagine e il livello massimo. Prima gli antenati diretti, poi gli altri.

def _righe_albero(user, docs, opz):
    from django.db.models import Max
    from .interesse import albero
    from .models import InteresseEvento
    limite = opz.get('limite', LIMITE_RIGHE) or 0
    a = albero(user)
    if not a:
        return {'errore': 'nessun albero caricato: carica il GEDCOM dalla scheda Interesse', 'righe': [],
                'colonne_input': [], 'colonne_output': []}
    coll = {x['persona']: x for x in (InteresseEvento.objects.exclude(persona='').order_by().values('persona')
                                      .annotate(n=Count('pk'), pagine=Count('parte_id', distinct=True), liv=Max('livello')))}
    persone = a.get('persone', [])
    persone = sorted(persone, key=lambda p: (p.get('gen') is None, p.get('gen') or 0, p.get('cognome') or '', p.get('nomi') or ''))
    altre = bool(limite) and len(persone) > limite
    persone = persone[:limite] if limite else persone
    file_ = f"{a.get('radice', '')} · caricato {a.get('caricato', '')}"
    righe = []
    for p in persone:
        c = coll.get(p['id'], {})
        righe.append({
            'id': p['id'], 'gen': p['gen'] if p.get('gen') is not None else '', 'nome': p.get('nomi') or '', 'cognome': p.get('cognome') or '',
            'sesso': p.get('sesso') or '', 'nascita': p.get('nasc') or '', 'morte': p.get('morte') or '',
            'luogo': ((p.get('luoghi') or '').split('|')[0])[:60], 'padre': p.get('padre') or '', 'madre': p.get('madre') or '',
            'file': file_, 'eventi': c.get('n', 0), 'pagine': c.get('pagine', 0), 'livello': c.get('liv', '') if c else '',
        })
    return {
        'colonne_input': [{'k': 'gen', 'n': 'Generazione', 'cls': 'num'}, {'k': 'cognome', 'n': 'Cognome', 'cls': 'b'}, {'k': 'nome', 'n': 'Nome'},
                          {'k': 'sesso', 'n': 'Sesso'}, {'k': 'nascita', 'n': 'Nascita'}, {'k': 'morte', 'n': 'Morte'}, {'k': 'luogo', 'n': 'Luogo'},
                          {'k': 'padre', 'n': 'Padre'}, {'k': 'madre', 'n': 'Madre'}],
        'colonne_parametri': [{'k': 'file', 'n': 'GEDCOM', 'cls': 'muted'}],
        'colonne_output': [{'k': 'eventi', 'n': 'Eventi collegati', 'cls': 'num'}, {'k': 'pagine', 'n': 'Pagine', 'cls': 'num'},
                           {'k': 'livello', 'n': 'Livello max', 'cls': 'num'}],
        'righe': righe, 'altre': altre, 'hover': None, 'immagine': None, 'ordina': 'gen',
    }


FORNITORI['albero'] = _righe_albero
CONTEGGI['albero'] = _conteggi_vuoti


# ---------------------------------------------------------------- 20 Esporta (esporta)
# Unità: una esportazione (CSV, Excel, Word) fatta da elParet; la registra goocr_claude/esportazioni.py dalle viste di
# download. INPUT la selezione (cosa si è esportato); PARAMETRI formato e chi l'ha chiesta; OUTPUT file, righe, dimensione.

def _righe_esporta(user, docs, opz):
    from .models import Esportazione
    limite = opz.get('limite', LIMITE_RIGHE) or 0
    qs = Esportazione.objects.order_by('-creata')
    elenco = list(qs[:limite + 1] if limite else qs)
    altre = bool(limite) and len(elenco) > limite
    elenco = elenco[:limite] if limite else elenco
    nomi = {'csv': 'CSV', 'xlsx': 'Excel', 'docx': 'Word'}
    righe = [{
        'id': str(e.pk), 'selezione': e.selezione, 'formato': nomi.get(e.formato, e.formato), 'utente': e.utente,
        'file': e.file, 'righe': e.righe if e.righe is not None else '',
        'mb': round(e.byte / 1048576, 2) if e.byte else '', 'quando': _ora(e.creata),
    } for e in elenco]
    return {
        'colonne_input': [{'k': 'selezione', 'n': 'Selezione', 'cls': 'wr'}],
        'colonne_parametri': [{'k': 'formato', 'n': 'Formato'}, {'k': 'utente', 'n': 'Chi'}],
        'colonne_output': [{'k': 'file', 'n': 'File'}, {'k': 'righe', 'n': 'Righe', 'cls': 'num'}, {'k': 'mb', 'n': 'MB', 'cls': 'num'},
                           {'k': 'quando', 'n': 'Quando'}],
        'righe': righe, 'altre': altre, 'hover': None, 'immagine': None, 'ordina': 'quando', 'dir': -1,
    }


FORNITORI['esporta'] = _righe_esporta
CONTEGGI['esporta'] = _conteggi_vuoti


# ---------------------------------------------------------------- 15 Modelli per registro (modelli)
# Unità: (registro, modello). Sola lettura: la scelta del modello per registro e il suo uso da parte dell'autopilota
# (ModelloRegistro, priorita.modello_buono) NON sono implementati: decisione del proprietario, vedi PASSAGGIO.md.
# INPUT il registro e quante pagine ha; PARAMETRI il modello, la sua origine e la precisione di addestramento;
# OUTPUT quanto ha letto in quel registro (pagine, righe, vuote, confidenza media) e se è il modello in uso.

def _righe_modelli(user, docs, opz):
    from django.db.models import Avg
    from core.models import DocumentPart, LineTranscription, OcrModel
    from .fase import _nome_modello
    limite = opz.get('limite', LIMITE_RIGHE) or 0
    try:
        from .priorita import modello_buono
        in_uso = getattr(modello_buono(), 'name', '')
    except Exception:
        in_uso = ''
    pagine = dict(DocumentPart.objects.filter(document__in=docs).order_by().values('document_id').annotate(n=Count('pk'))
                  .values_list('document_id', 'n'))
    precisione = {m['name']: m['training_accuracy'] for m in OcrModel.objects.values('name', 'training_accuracy')}
    qs = (LineTranscription.objects.filter(transcription__document__in=docs, transcription__archived=False,
                                           transcription__name__startswith='kraken:')
          .order_by().values('transcription__document_id', 'transcription__document__name', 'transcription__name')
          .annotate(n=Count('pk'), piene=Count('pk', filter=~Q(content='')), conf=Avg('avg_confidence'),
                    pag=Count('line__document_part_id', distinct=True)))
    dati = list(qs)
    dati.sort(key=lambda x: (x['transcription__document__name'], -(x['piene'] or 0)))
    altre = bool(limite) and len(dati) > limite
    dati = dati[:limite] if limite else dati
    righe = []
    for x in dati:
        modello, origine = _nome_modello(x['transcription__name'])
        acc = precisione.get(modello)
        righe.append({
            'id': f"{x['transcription__document_id']}-{modello}", 'registro': _nome_breve(x['transcription__document__name']),
            'pagine_reg': pagine.get(x['transcription__document_id'], 0), 'modello': modello, 'origine': origine,
            'addestramento': round(100 * acc, 1) if acc else '', 'pagine': x['pag'], 'righe': x['n'], 'vuote': x['n'] - x['piene'],
            'conf': round(100 * x['conf']) if x['conf'] is not None else '', 'in_uso': 'sì' if modello == in_uso else '',
        })
    return {
        'colonne_input': [{'k': 'registro', 'n': 'Registro'}, {'k': 'pagine_reg', 'n': 'Pagine del registro', 'cls': 'num'}],
        'colonne_parametri': [{'k': 'modello', 'n': 'Modello', 'cls': 'b'}, {'k': 'origine', 'n': 'Origine'},
                              {'k': 'addestramento', 'n': 'Precisione addestr. %', 'cls': 'num'}],
        'colonne_output': [{'k': 'pagine', 'n': 'Pagine lette', 'cls': 'num'}, {'k': 'righe', 'n': 'Righe', 'cls': 'num'},
                           {'k': 'vuote', 'n': 'Vuote', 'cls': 'num'}, {'k': 'conf', 'n': 'Conf. media %', 'cls': 'num'},
                           {'k': 'in_uso', 'n': 'In uso'}],
        'righe': righe, 'altre': altre, 'hover': None, 'immagine': None, 'ordina': 'registro',
    }


FORNITORI['modelli'] = _righe_modelli
CONTEGGI['modelli'] = _conteggi_vuoti


# ---------------------------------------------------------------- 8 Controllo segmentazione (ctrl)
# Unità: la pagina segmentata, da guardare con le linee disegnate (anteprima ?linee=1). Fase umana: i pulsanti di riga
# segnano ok, «da risegmentare» o una nota (tabella ControlloPagina). «Da risegmentare» è solo un segno: riscrivere le
# righe cancellerebbe le trascrizioni, quindi nessun lavoro viene accodato da qui (decisione del proprietario).
# INPUT registro, pagina, righe trovate; PARAMETRI dispositivo e durata della segmentazione; OUTPUT esito, nota, chi, quando.

ESITI_CTRL = {'ok': 'ok', 'risegmenta': 'da risegmentare', 'nota': 'nota'}


def _conteggi_ctrl(docs):
    """Per registro: pagine con un esito di controllo / pagine segmentate."""
    from core.models import Line
    from .models import ControlloPagina
    seg = dict(Line.objects.filter(document_part__document__in=docs).order_by().values('document_part__document_id')
               .annotate(n=Count('document_part_id', distinct=True)).values_list('document_part__document_id', 'n'))
    fatti = {}
    pagine = ControlloPagina.objects.values_list('parte_id', flat=True)
    from core.models import DocumentPart
    for d, n in (DocumentPart.objects.filter(document__in=docs, pk__in=list(pagine)).order_by()
                 .values_list('document_id').annotate(n=Count('pk'))):
        fatti[d] = n
    return {d: (min(fatti.get(d, 0), n), n) for d, n in seg.items()}


def _righe_ctrl(user, docs, opz):
    from core.models import DocumentPart, Line
    from .models import ControlloPagina
    limite = opz.get('limite', LIMITE_RIGHE) or 0
    righe_per_parte = dict(Line.objects.filter(document_part__document__in=docs).order_by().values('document_part_id')
                           .annotate(n=Count('pk')).values_list('document_part_id', 'n'))
    parti = [p for p in DocumentPart.objects.filter(document__in=docs).order_by('document__name', 'order')
             .values('pk', 'order', 'document_id', 'document__name') if righe_per_parte.get(p['pk'])]
    altre = bool(limite) and len(parti) > limite
    parti = parti[:limite] if limite else parti
    controlli = {c.parte_id: c for c in ControlloPagina.objects.filter(parte_id__in=[p['pk'] for p in parti])}
    lavori = _lavori(docs, 'core.tasks.segment')
    righe = []
    for p in parti:
        c = controlli.get(p['pk'])
        par = _parametri_lavoro(lavori.get((p['pk'], '')))
        righe.append({
            'id': str(p['pk']), 'parte': p['pk'], 'documento': p['document_id'], 'registro': _nome_breve(p['document__name']),
            'pagina': p['order'] + 1, 'righe': righe_per_parte[p['pk']], 'dispositivo': par['dispositivo'], 'durata': par['durata'],
            'esito': ESITI_CTRL.get(c.esito, c.esito) if c else 'da controllare', 'nota': c.nota if c else '',
            'chi': c.utente if c else '', 'quando': _ora(c.aggiornato) if c else '',
        })
    return {
        'colonne_input': [{'k': 'registro', 'n': 'Registro'}, {'k': 'pagina', 'n': 'Pag.', 'cls': 'num'}, {'k': 'righe', 'n': 'Righe', 'cls': 'num'}],
        'colonne_parametri': [{'k': 'dispositivo', 'n': 'Disp.'}, {'k': 'durata', 'n': 'Durata s', 'cls': 'num'}],
        'colonne_output': [{'k': 'esito', 'n': 'Esito controllo'}, {'k': 'nota', 'n': 'Nota', 'cls': 'wr'}, {'k': 'chi', 'n': 'Chi'},
                           {'k': 'quando', 'n': 'Quando'}],
        'righe': righe, 'altre': altre, 'hover': 'pagina', 'immagine': 'anteprima', 'linee': True,
        'azioni': [{'k': 'ok', 'n': '✓', 't': 'Segmentazione corretta'}, {'k': 'risegmenta', 'n': '↻', 't': 'Segna da risegmentare (non accoda nulla)'},
                   {'k': 'nota', 'n': '✎', 't': 'Scrivi una nota'}],
    }


def _azione_ctrl(user, dati):
    from .models import ControlloPagina
    esito = dati.get('azione')
    if esito not in ESITI_CTRL:
        raise ValueError('azione non valida')
    c, _ = ControlloPagina.objects.get_or_create(parte_id=dati['parte'], defaults={'esito': esito})
    c.esito = esito
    if esito == 'nota':
        c.nota = str(dati.get('nota') or '')[:2000]
    c.utente = user.username
    c.save()
    return {'esito': ESITI_CTRL[esito], 'nota': c.nota, 'chi': c.utente, 'quando': _ora(c.aggiornato)}


FORNITORI['ctrl'] = _righe_ctrl
CONTEGGI['ctrl'] = _conteggi_ctrl
AZIONI['ctrl'] = _azione_ctrl


# ---------------------------------------------------------------- 16 Archivio (arch), 18 Interesse (interesse), 19 Statistiche (stat)
# 16: unità l'evento estratto dall'indice. INPUT registro, pagina, riga (dalla fonte). PARAMETRI tipo di documento.
#     OUTPUT tipo di evento, data, persone collegate, avvisi, corretto a mano.
# 18: unità la pagina di interesse. INPUT registro, pagina, eventi della pagina. PARAMETRI punti (abbinamenti).
#     OUTPUT livello (★), motivo, segnata a mano, nota.
# 19: unità il conteggio per tipo di evento e anno, sui registri scelti. Nessuna pagina: CONTEGGI {}.

def _conteggi_vuoti_arch(docs):
    return {}


def _righe_arch(user, docs, opz):
    from .models import Evento, Persona
    limite = opz.get('limite', LIMITE_RIGHE) or 0
    qs = (Evento.objects.filter(fonte__parte__document__in=docs)
          .order_by('fonte__parte__document__name', 'fonte__parte__order', 'pk')
          .values('pk', 'tipo', 'data_testo', 'anno', 'avvisi', 'corretto_a_mano', 'righe', 'fonte__tipo_documento',
                  'fonte__parte_id', 'fonte__parte__order', 'fonte__parte__document_id', 'fonte__parte__document__name'))
    eventi = list(qs[:limite + 1] if limite else qs)
    altre = bool(limite) and len(eventi) > limite
    eventi = eventi[:limite] if limite else eventi
    persone = dict(Persona.objects.filter(evento__in=[e['pk'] for e in eventi]).order_by()
                   .values('evento_id').annotate(n=Count('pk')).values_list('evento_id', 'n'))
    righe = []
    for e in eventi:
        righe.append({
            'id': str(e['pk']), 'parte': e['fonte__parte_id'], 'documento': e['fonte__parte__document_id'],
            'registro': _nome_breve(e['fonte__parte__document__name']), 'pagina': (e['fonte__parte__order'] or 0) + 1,
            'riga': e['righe'] or '', 'tipo_documento': e['fonte__tipo_documento'] or '',
            'evento': e['tipo'], 'data': e['data_testo'] or (str(e['anno']) if e['anno'] else ''),
            'persone': persone.get(e['pk'], 0), 'avvisi': e['avvisi'] or '',
            'corretto': 'sì' if e['corretto_a_mano'] else 'no',
        })
    return {
        'colonne_input': [{'k': 'registro', 'n': 'Registro'}, {'k': 'pagina', 'n': 'Pag.', 'cls': 'num'},
                          {'k': 'riga', 'n': 'Righe'}],
        'colonne_parametri': [{'k': 'tipo_documento', 'n': 'Tipo documento'}],
        'colonne_output': [{'k': 'evento', 'n': 'Evento', 'cls': 'b'}, {'k': 'data', 'n': 'Data'},
                           {'k': 'persone', 'n': 'Persone', 'cls': 'num'}, {'k': 'avvisi', 'n': 'Avvisi', 'cls': 'muted'},
                           {'k': 'corretto', 'n': 'Corretto a mano'}],
        'righe': righe, 'altre': altre, 'hover': 'pagina', 'immagine': 'anteprima',
    }


def _conteggi_interesse(docs):
    """Per registro: pagine con livello di interesse ≥ 1 / pagine totali."""
    from core.models import DocumentPart
    from .models import Interesse
    tot = dict(DocumentPart.objects.filter(document__in=docs).order_by().values('document_id')
               .annotate(n=Count('pk')).values_list('document_id', 'n'))
    fatte = dict(Interesse.objects.filter(parte__document__in=docs, livello_auto__gte=1).order_by()
                 .values('parte__document_id').annotate(n=Count('pk')).values_list('parte__document_id', 'n'))
    return {d: (fatte.get(d, 0), n) for d, n in tot.items()}


def _righe_interesse(user, docs, opz):
    from core.models import DocumentPart
    from .models import Evento, Interesse, InteresseEvento
    limite = opz.get('limite', LIMITE_RIGHE) or 0
    qs = (Interesse.objects.filter(parte__document__in=docs).order_by('parte__document__name', 'parte__order')
          .values('parte_id', 'livello_auto', 'motivo_auto', 'eventi', 'manuale', 'nota', 'parte__order',
                  'parte__document_id', 'parte__document__name'))
    pagine = list(qs[:limite + 1] if limite else qs)
    altre = bool(limite) and len(pagine) > limite
    pagine = pagine[:limite] if limite else pagine
    eventi_pag = dict(Evento.objects.filter(fonte__parte__document__in=docs).order_by()
                      .values('fonte__parte_id').annotate(n=Count('pk')).values_list('fonte__parte_id', 'n'))
    punti = dict(InteresseEvento.objects.order_by().values('parte_id').annotate(p=Max('punti'))
                 .values_list('parte_id', 'p'))
    righe = []
    for i in pagine:
        livello = i['livello_auto'] or 0
        righe.append({
            'id': str(i['parte_id']), 'parte': i['parte_id'], 'documento': i['parte__document_id'],
            'registro': _nome_breve(i['parte__document__name']), 'pagina': (i['parte__order'] or 0) + 1,
            'eventi': eventi_pag.get(i['parte_id'], 0), 'punti': punti.get(i['parte_id'], ''),
            'livello': '★' * livello if livello else '–',
            'motivo': i['motivo_auto'] or '', 'manuale': {'si': 'segnata', 'no': 'esclusa'}.get(i['manuale'], ''),
            'nota': i['nota'] or '',
        })
    return {
        'colonne_input': [{'k': 'registro', 'n': 'Registro'}, {'k': 'pagina', 'n': 'Pag.', 'cls': 'num'},
                          {'k': 'eventi', 'n': 'Eventi', 'cls': 'num'}],
        'colonne_parametri': [{'k': 'punti', 'n': 'Punti', 'cls': 'num'}],
        'colonne_output': [{'k': 'livello', 'n': 'Livello'}, {'k': 'motivo', 'n': 'Motivo'},
                           {'k': 'manuale', 'n': 'A mano'}, {'k': 'nota', 'n': 'Nota', 'cls': 'muted'}],
        'righe': righe, 'altre': altre, 'hover': 'pagina', 'immagine': 'anteprima',
    }


def _righe_stat(user, docs, opz):
    from .models import Evento
    limite = opz.get('limite', LIMITE_RIGHE) or 0
    gruppi = (Evento.objects.filter(fonte__parte__document__in=docs).order_by('tipo', 'anno')
              .values('tipo', 'anno').annotate(n=Count('pk')))
    gruppi = list(gruppi[:limite + 1] if limite else gruppi)
    altre = bool(limite) and len(gruppi) > limite
    gruppi = gruppi[:limite] if limite else gruppi
    righe = [{'id': f"{g['tipo']}-{g['anno'] or 0}", 'tipo': g['tipo'], 'anno': g['anno'] or '',
              'eventi': g['n']} for g in gruppi]
    return {
        'colonne_input': [{'k': 'tipo', 'n': 'Tipo di evento', 'cls': 'b'}, {'k': 'anno', 'n': 'Anno', 'cls': 'num'}],
        'colonne_parametri': [],
        'colonne_output': [{'k': 'eventi', 'n': 'Eventi', 'cls': 'num'}],
        'righe': righe, 'altre': altre, 'hover': 'pagina', 'immagine': 'anteprima',
    }


FORNITORI['arch'] = _righe_arch
CONTEGGI['arch'] = _conteggi_vuoti_arch
FORNITORI['interesse'] = _righe_interesse
CONTEGGI['interesse'] = _conteggi_interesse
FORNITORI['stat'] = _righe_stat
CONTEGGI['stat'] = _conteggi_vuoti_arch
