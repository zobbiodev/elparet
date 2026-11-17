"""elParet: registri delle altre fasi (SPECIFICHE.md, sezione C: «la ricetta, fase per fase»).

Ogni fornitore segue la ricetta della fase 9 (fase.py): restituisce colonne in tre gruppi, righe, `altre`, `hover`,
`immagine`; i conteggi sono una sola query aggregata. Il modulo si importa in fondo a fase.py, che lo registra in
FORNITORI e CONTEGGI: la pagina, il JavaScript e il menù esistono già per tutte le chiavi.

Fasi qui: 10 Indicizzazione (ind). Le altre seguono nell'ordine della sezione C.
"""
from django.db.models import Count, Q

from .fase import CONTEGGI, FORNITORI, LIMITE_RIGHE, STATI, _lavori, _nome_breve, _parametri_lavoro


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
        quando = f"{stato[pk]:%d/%m %H:%M}" if stato.get(pk) else par['quando_lavoro']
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
        quando = f"{st['pulita_il']:%d/%m %H:%M}" if st.get('pulita_il') else par['quando_lavoro']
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
