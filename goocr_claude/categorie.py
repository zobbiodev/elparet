"""elParet: categorie dei registri (etichette dei documenti) e tipi di pagina (tipi di pagina
dell'ontologia di eScriptorium), assegnati in automatico.

Registri: etichette  Nati / Morti / Matrimoni / Pubblicazioni / Allegati,  Indice / Atti,  periodo.
Pagine:   Copertina, Frontespizio, Vuota, Indice, Atto, Allegato.
Un tipo di pagina cambiato a mano nell'editor non viene più toccato.
"""
import re

from .models import PaginaAuto
from .tabella import info_registro, righe_indice, testi_pagina

TIPI_PAGINA = ['Copertina', 'Frontespizio', 'Vuota', 'Indice', 'Atto', 'Allegato']
NON_UTILI = {'Copertina', 'Frontespizio', 'Vuota'}       # escluse da addestramento e campagne
TIPO_DOC = {'nascita': 'Nati', 'morte': 'Morti', 'matrimonio': 'Matrimoni',
            'pubblicazione': 'Pubblicazioni', 'allegato': 'Allegati'}
COLORI = {'Nati': '#2e7d32', 'Morti': '#455a64', 'Matrimoni': '#ad1457', 'Pubblicazioni': '#8e24aa',
          'Allegati': '#ef6c00', 'Indice': '#1565c0', 'Atti': '#6d4c41'}
STAMPA = ('regno', 'registro', 'tavola', 'dipart', 'distretto', 'cantone', 'stato civile', 'atti di', 'rubrica',
          'nascite', 'matrimonj', 'matrimoni', 'morti', 'indice', 'anno')


def periodo(anno):
    if not anno:
        return ''
    if anno < 1806:
        return 'Antico regime'
    if anno <= 1815:
        return 'Napoleonico'
    if anno <= 1865:
        return 'Restaurazione'
    return 'Italia unita'


def categoria_documento(doc):
    info = info_registro(doc.name)
    anno = int(info['anni'][:4]) if info['anni'][:4].isdigit() else None
    return {'tipo': TIPO_DOC.get(info['tipo'], ''), 'forma': 'Indice' if info['fonte'] == 'indice' else 'Atti',
            'periodo': periodo(anno), 'info': info}


def categoria_campagna(doc):
    """Gruppo usato per le quote delle campagne e per le prove per categoria."""
    c = categoria_documento(doc)
    if c['forma'] == 'Indice':
        return 'Indici'
    return {'Nati': 'Atti di nascita', 'Morti': 'Atti di morte', 'Matrimoni': 'Atti di matrimonio',
            'Pubblicazioni': 'Atti di matrimonio', 'Allegati': 'Allegati'}.get(c['tipo'], 'Altro')


def etichetta(doc):
    """Assegna le etichette del registro (servono un progetto e i permessi sul documento)."""
    from core.models import DocumentTag
    if not doc.project_id:
        return []
    c = categoria_documento(doc)
    nomi = [n for n in (c['tipo'], c['forma'], c['periodo']) if n]
    for n in nomi:
        tag, _ = DocumentTag.objects.get_or_create(project=doc.project, name=n,
                                                   defaults={'color': COLORI.get(n, '#757575')})
        doc.tags.add(tag)
    return nomi


def _tipo_pagina_obj(doc, nome):
    from core import models as cm
    T = cm.DocumentPartType
    campi = {f.name for f in T._meta.get_fields()}
    if 'document' in campi:                                    # versioni recenti: tipi per documento
        if hasattr(cm, 'get_or_create_doc_type'):
            return cm.get_or_create_doc_type(doc, T, nome)[0]
        return T.objects.get_or_create(document=doc, name=nome)[0]
    t = T.objects.filter(name=nome).first() or T.objects.create(name=nome)   # versioni precedenti
    if hasattr(doc, 'valid_part_types'):
        doc.valid_part_types.add(t)
    return t


def classifica(part):
    """Tipo di pagina dalle righe e dal testo trascritto."""
    c = categoria_documento(part.document)
    testi = testi_pagina(part)
    pieni = [t for t, _ in testi.values() if len(t.strip()) > 2]
    n = len(pieni)
    if n <= 2:
        return 'Copertina' if part.order == 0 else 'Vuota'
    stampa = sum(1 for t in pieni if any(k in t.lower() for k in STAMPA))
    if c['forma'] == 'Indice':
        voci = [r for r in righe_indice(part, c['info'], testi) if r['data_iso'] or r['atto']]
        if len(voci) >= 2:
            return 'Indice'
        return 'Frontespizio' if part.order <= 3 else 'Vuota'
    if part.order <= 2 and n <= 15 and stampa >= max(2, n // 3):
        return 'Frontespizio'
    return 'Allegato' if c['tipo'] == 'Allegati' else 'Atto'


def assegna(part):
    """Assegna il tipo di pagina, salvo che sia stato cambiato a mano. Restituisce il tipo in vigore."""
    auto = PaginaAuto.objects.filter(parte=part).first()
    attuale = part.typology.name if part.typology_id else None
    if attuale and (auto is None or auto.tipo != attuale):
        return attuale                                         # scelto a mano: non si tocca
    nuovo = classifica(part)
    if nuovo != attuale:
        part.typology = _tipo_pagina_obj(part.document, nuovo)
        part.save(update_fields=['typology'])
    PaginaAuto.objects.update_or_create(parte=part, defaults={'tipo': nuovo})
    return nuovo


def tipo_pagina(part):
    return part.typology.name if part.typology_id else ''


def categorizza_tutto(documenti, log=lambda *_: None):
    n_doc = n_pag = 0
    for doc in documenti:
        etichetta(doc)
        n_doc += 1
        for part in doc.parts.select_related('typology', 'document').order_by('order'):
            assegna(part)
            n_pag += 1
        log(f'categorizzato {doc.name}')
    return n_doc, n_pag
