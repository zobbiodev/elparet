"""elParet: costruzione dell'archivio A2A dalle trascrizioni.

Per ora vengono indicizzati gli INDICI (abbinamento nome-data per posizione).
Gli eventi corretti a mano (corretto_a_mano=True) non vengono mai toccati.
"""
import re
from datetime import date

from django.db import transaction

from .models import Evento, Fonte, Persona, Relazione
from .categorie import assegna, categoria_documento, etichetta
from .tabella import info_registro, righe_pagina

TIPO = {'nascita': 'Nascita', 'morte': 'Morte', 'matrimonio': 'Matrimonio',
        'pubblicazione': 'Pubblicazione', 'allegato': 'Allegato'}


def _metadati(doc):
    try:
        from core.models import DocumentMetadata
        return {m.key.name: m.value for m in DocumentMetadata.objects.filter(document=doc).select_related('key')}
    except Exception:
        return {}


def _sesso(testo):
    t = testo.lower()
    if re.search(r'\bfiglia\b', t):
        return 'F'
    if re.search(r'\bfiglio\b', t):
        return 'M'
    return ''


def _fonte(part, info, meta):
    f, _ = Fonte.objects.get_or_create(parte=part, defaults={'documento': part.document})
    f.documento = part.document
    f.archivio = meta.get('Archivio', '')
    f.fondo = meta.get('Fondo', '')
    # il comune è il nome del «comune» di elParet (progetto di eScriptorium): un solo nome per tutto l'archivio
    proj = getattr(part.document, 'project', None)
    f.comune = proj.name if proj is not None else meta.get('Comune', info['comune'])
    f.tipo_registro = meta.get('Tipo', '')
    f.anni = meta.get('Anni', info['anni'])
    f.segnatura = meta.get('Segnatura', '')
    f.registro = part.document.name
    f.pagina = part.order + 1
    f.link = f'/document/{part.document_id}/part/{part.pk}/edit/'
    c = categoria_documento(part.document)
    f.tipo_documento, f.forma, f.periodo = c['tipo'], c['forma'], c['periodo']
    f.tipo_pagina = assegna(part)
    f.save()
    return f


def _persona(ev, cognome, nomi, ruolo, ordine=1, sesso='', testo='', eta=''):
    if not (cognome or nomi):
        return
    p = Persona.objects.create(evento=ev, cognome=cognome, nomi=nomi, sesso=sesso, testo=testo[:500], eta=eta[:50])
    Relazione.objects.create(evento=ev, persona=p, ruolo=ruolo, ordine=ordine)


def _indicizza_pagina(doc, part, info, meta, tipo, viste):
    """Indicizza una pagina d'indice: crea o aggiorna gli eventi delle sue righe. Restituisce (creati, manuali)."""
    creati = manuali = 0
    _, righe = righe_pagina(part)
    if not righe:
        return 0, 0
    with transaction.atomic():
        fonte = _fonte(part, info, meta)
        for r in righe:
            if not (r['cognome'] or r['data_iso'] or r['atto']):
                continue
            if tipo == 'Matrimonio' and r['anno'] and r['atto']:
                # ogni coppia compare due volte nell'indice (una per sposo): un solo evento
                chiave = f"mat:{doc.pk}:{r['anno']}:{r['atto']}"
            else:
                chiave = f"ind:{part.pk}:{r['id_righe']}"
            if chiave in viste:
                continue
            viste.add(chiave)
            ev = Evento.objects.filter(chiave=chiave).first()
            if ev and ev.corretto_a_mano:
                manuali += 1
                continue
            if ev is None:
                ev = Evento(chiave=chiave)
            ev.fonte = fonte
            ev.tipo = tipo
            ev.origine = 'Indice'
            ev.data = date.fromisoformat(r['data_iso']) if r['data_iso'] else None
            ev.data_testo = r['testo_data'][:300]
            ev.anno = r['anno'] or None
            ev.foglio = r['foglio'] or None
            ev.numero_atto = r['atto'] or None
            ev.luogo = fonte.comune
            ev.avvisi = r['avvisi'][:500]
            ev.righe = (r.get('righe_ids') or r['id_righe'])[:300]
            ev.trascrizione = r['trascrizione'][:200]
            ev.save()
            ev.persone.all().delete()
            principale = {'Nascita': 'Neonato', 'Morte': 'Defunto'}.get(tipo, 'Coniuge')
            _persona(ev, r['cognome'], r['nomi'], principale, 1, _sesso(r['testo_nome']), r['testo_nome'], r.get('eta', ''))
            if r['padre']:
                _persona(ev, '', r['padre'], 'Padre', 1, 'M')
            if r.get('madre'):
                _persona(ev, '', r['madre'], 'Madre', 1, 'F')
            if r['coniuge_cognome'] or r['coniuge_nomi']:
                _persona(ev, r['coniuge_cognome'], r['coniuge_nomi'], 'Coniuge', 2)
            creati += 1
    return creati, manuali


def indicizza_parte(part):
    """Una pagina alla volta (come segmentazione e trascrizione). Restituisce (creati, manuali, rimossi)."""
    from django.utils import timezone
    from .coerenza import segna
    doc = part.document
    info = info_registro(doc.name)
    etichetta(doc)
    try:                                       # titoli di chi firma: vocabolario nel database, candidati nuovi in attesa
        from .titoli import registra_pagina
        registra_pagina(part)
    except Exception:
        import logging
        logging.getLogger('goocr').exception('goocr: titoli della pagina %s non registrati', part.pk)
    from .battesimi import e_battesimi
    from .morti import e_morti
    if info['fonte'] != 'indice' and not e_battesimi(doc.name) and not e_morti(doc.name):
        assegna(part)                              # atti: per ora solo il tipo di pagina
        segna(part, indicizzata_il=timezone.now())
        return 0, 0, 0
    meta = _metadati(doc)
    tipo = TIPO.get(info['tipo'], 'Altro')
    viste = set()
    creati, manuali = _indicizza_pagina(doc, part, info, meta, tipo, viste)
    # eventi di questa pagina non più prodotti (righe cancellate, abbinamenti cambiati), se non corretti a mano
    rimossi = 0
    for ev in Evento.objects.filter(origine='Indice', fonte__parte=part, corretto_a_mano=False):
        if ev.chiave not in viste:
            ev.delete(); rimossi += 1
    segna(part, indicizzata_il=timezone.now())
    return creati, manuali, rimossi


def aggiorna(documenti, log=print):
    """Ricostruisce gli eventi dagli indici dei documenti dati. Restituisce (creati, saltati_manuali, rimossi)."""
    from django.utils import timezone
    from .models import RunIndice
    creati = manuali = 0
    viste = set()
    # marcatore di inizio per ogni registro: resta «in corso» se il run cade prima della fine
    runs = [RunIndice.objects.create(documento=d, inizio=timezone.now()) for d in documenti]
    for doc in documenti:
        info = info_registro(doc.name)
        etichetta(doc)
        from .battesimi import e_battesimi
        from .morti import e_morti
        if info['fonte'] != 'indice' and not e_battesimi(doc.name) and not e_morti(doc.name):
            for part in doc.parts.select_related('typology', 'document'):
                assegna(part)                      # atti: per ora solo il tipo di pagina
            continue
        meta = _metadati(doc)
        tipo = TIPO.get(info['tipo'], 'Altro')
        for part in doc.parts.order_by('order').select_related('document'):
            c, m = _indicizza_pagina(doc, part, info, meta, tipo, viste)
            creati += c
            manuali += m
        log(f'indicizzato {doc.name}')
    # eventi d'indice non più prodotti (righe cancellate, abbinamenti cambiati), se non corretti a mano
    rimossi = 0
    docs = [d.pk for d in documenti]
    for ev in Evento.objects.filter(origine='Indice', fonte__documento__in=docs, corretto_a_mano=False):
        if ev.chiave not in viste:
            ev.delete(); rimossi += 1
    # marcatore di fine: solo a run completo (dopo la cancellazione degli eventi non più prodotti)
    ora = timezone.now()
    for r in runs:
        r.fine, r.esito = ora, 'completato'
        r.creati, r.manuali, r.rimossi = creati, manuali, rimossi
        r.save(update_fields=['fine', 'esito', 'creati', 'manuali', 'rimossi'])
    return creati, manuali, rimossi
