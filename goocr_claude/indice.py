"""elParet: costruzione dell'archivio A2A dalle trascrizioni.

Per ora vengono indicizzati gli INDICI (abbinamento nome-data per posizione).
Gli eventi corretti a mano (corretto_a_mano=True) non vengono mai toccati.
"""
import re
from datetime import date

from django.db import transaction

from .models import RUOLI, RUOLO_PRINCIPALE, Evento, Fonte, Persona, Relazione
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
            _persona(ev, r['cognome'], r['nomi'], principale, 1, r.get('sesso') or _sesso(r['testo_nome']), r['testo_nome'], r.get('eta', ''))
            if r['padre']:
                _persona(ev, r.get('padre_cognome', ''), r['padre'], 'Padre', 1, 'M')
            if r.get('madre'):
                _persona(ev, r.get('madre_cognome', ''), r['madre'], 'Madre', 1, 'F')
            for ruolo, cogn, nomi, sesso in r.get('altri') or []:   # atti estratti da Gemini: nonni, padrini, levatrice, celebrante
                _persona(ev, cogn, nomi, ruolo, 1, sesso)
            if r['coniuge_cognome'] or r['coniuge_nomi']:
                _persona(ev, r['coniuge_cognome'], r['coniuge_nomi'], 'Coniuge', 2)
            creati += 1
    return creati, manuali


# ---------------------------------------------------------------- atti estratti da Gemini (estratti_<pk>_flash.json)

# pagine finite nel documento sbagliato: non producono atti (7020: prima pagina dei battesimi 1738 dentro l'indice Nati 1814 di Sale)
PAGINE_ESCLUSE = {7020}
TIPO_GEMINI = {'nati': 'Nascita', 'morti': 'Morte', 'matrimoni': 'Matrimonio', 'allegati': 'Allegato',
               'pubblicazioni': 'Pubblicazione'}   # registri; gli indici prendono il tipo dal nome
RUOLO_GEMINI = {'dichiarante': 'Notificante', 'iscritto': None}
PRINCIPALI = ('Neonato', 'Defunto', 'Coniuge', 'Sposo', 'Sposa')
RUOLI_NOTI = set(RUOLI) | {'Levatrice', 'Padrino', 'Madrina', 'Battezzato', 'Parroco', 'Opponente', 'Intestatario', 'Componente',
                           'Celebrante', 'Nonno paterno', 'Nonno materno', 'Richiedente'}


def _estratti_gemini(part):
    """Il JSON degli atti estratti da Gemini per registri (nati, morti, matrimoni, pubblicazioni), allegati e indici; None se non c'è."""
    from .oracolo_gemini.estrazione import letti, tipo_documento
    if tipo_documento(part.document.name) not in ('nati', 'morti', 'matrimoni', 'allegati', 'pubblicazioni', 'indice'):
        return None
    if part.pk in PAGINE_ESCLUSE:
        return {'tipo': tipo_documento(part.document.name), 'atti': []}
    return letti(part.pk) or letti(part.pk, 'kraken')   # kraken: indici decennali letti in locale (Kraken + parser)


def _data_gemini(t):
    m = re.match(r'\s*(\d{1,2})/(\d{1,2})/(\d{4})', t or '')
    if m:
        try:
            return date(int(m.group(3)), int(m.group(2)), int(m.group(1)))
        except ValueError:
            return None
    return None


def _intero(t):
    m = re.search(r'\d+', t or '')
    return int(m.group()) if m else None


def _frammento(a, persone):
    """Voce d'indice tagliata dal bordo della foto: Gemini la segnala tronca, o il nome/cognome è di due lettere o manca."""
    if re.search(r'tronc|tagliat|incomplet|frammento|parzial', a.get('incerto') or '', re.I):
        return True
    return not any(len((p.get('nomi') or '').strip()) >= 3 and len((p.get('cognome') or '').strip()) >= 3 for p in persone)


def _anno_scritto(t):
    """L'anno da una data incompleta («10/1809»), se c'è."""
    m = re.search(r'\b(1[5-9]\d\d)\b', t or '')
    return int(m.group(1)) if m else None


def _ordine_atti(atti):
    """(data dell'atto, numero) di ogni atto, nell'ordine della pagina: i registri vanno per data e numero dell'atto,
    gli indici per data dentro ogni lettera."""
    return [(_data_gemini(a.get('data_atto')), _intero(a.get('numero'))) for a in atti or []]


def _vicine(part):
    """Ultimo atto datato della pagina prima e primo della pagina dopo (stesso registro), per dedurre le date mancanti."""
    from .oracolo_gemini.estrazione import letti
    prima = dopo = (None, None)
    for vicina, ultimo in ((part.document.parts.filter(order__lt=part.order).order_by('-order').first(), True),
                           (part.document.parts.filter(order__gt=part.order).order_by('order').first(), False)):
        d = letti(vicina.pk) if vicina else None
        coppie = [c for c in _ordine_atti((d or {}).get('atti')) if c[0]]
        if coppie:
            if ultimo:
                prima = coppie[-1]
            else:
                dopo = coppie[0]
    return prima, dopo


def deduci_date(atti, prima=(None, None), dopo=(None, None)):
    """Data e numero mancanti dedotti dagli atti vicini, nella pagina o a cavallo delle pagine (Gemini a volte li salta
    anche quando sono scritti). Restituisce per indice dell'atto {data, anno, testo, numero}: data solo se gli atti prima
    e dopo hanno lo stesso giorno, anno se sono dello stesso anno; mai se l'ordine non torna (cambio di lettera negli indici)
    o se tra i due ci sono più di due mesi."""
    coppie = _ordine_atti(atti)
    dedotte = {}
    for i, (data, numero) in enumerate(coppie):
        if data and numero:
            continue
        prec = next((c for c in reversed(coppie[:i]) if c[0]), prima)
        succ = next((c for c in coppie[i + 1:] if c[0]), dopo)
        d = {}
        if not data and prec[0] and succ[0] and prec[0] <= succ[0] and (succ[0] - prec[0]).days <= 62:
            if prec[0] == succ[0]:
                d.update(data=prec[0], anno=prec[0].year, testo=f'data dedotta dagli atti vicini ({prec[0]:%d/%m/%Y})')
            else:
                d.update(anno=prec[0].year if prec[0].year == succ[0].year else None,
                         testo=f'data tra il {prec[0]:%d/%m/%Y} e il {succ[0]:%d/%m/%Y}, dedotta dagli atti vicini')
        # numero: solo tra due atti adiacenti numerati n-1 e n+1 (registri; negli indici i numeri non sono in sequenza)
        num_prec = coppie[i - 1][1] if i else prima[1]
        num_succ = coppie[i + 1][1] if i + 1 < len(coppie) else dopo[1]
        if not numero and num_prec and num_succ and num_succ - num_prec == 2:
            d['numero'] = num_prec + 1
        if d:
            dedotte[i] = d
    return dedotte


def _indicizza_gemini(part, d, viste):
    """Eventi dagli atti di Gemini di una pagina: registri come «Atto», indici come «Indice». Restituisce (creati, manuali)."""
    doc = part.document
    info = info_registro(doc.name)
    meta = _metadati(doc)
    indice = d.get('tipo') == 'indice'
    allegati = d.get('tipo') == 'allegati'      # documenti sciolti: non seguono l'ordine di data e numero del registro
    tipo = TIPO.get(info['tipo'], 'Altro') if indice else TIPO_GEMINI[d['tipo']]
    principale = RUOLO_PRINCIPALE.get(tipo, 'Altro')
    creati = manuali = 0
    from .api_oracolo import oracolo_numeri
    orc = oracolo_numeri(part)          # atti creati dall'oracolo Claude: livello più alto, non si rifanno né si duplicano
    if orc is None:
        return 0, Evento.objects.filter(fonte__parte=part, chiave__startswith='orc:').count()
    with transaction.atomic():
        fonte = _fonte(part, info, meta)
        dedotte = {} if allegati else deduci_date(d.get('atti'), *_vicine(part))
        # l'anno di un registro di allegati è quello del matrimonio, non del fatto certificato
        un_anno = _intero(info.get('anni') or '') if not allegati and re.fullmatch(r'\d{4}', info.get('anni') or '') else None
        for n, a in enumerate(d.get('atti') or [], 1):
            ded = dedotte.get(n - 1, {})
            persone = [p for p in a.get('persone') or [] if (p.get('cognome') or p.get('nomi'))]
            if not persone:
                continue
            if indice and not (a.get('data_atto') or a.get('numero')) and _frammento(a, persone):
                continue        # nome tagliato, senza data né numero: un pezzo della pagina accanto entrato nella foto
            data_ev = _data_gemini(a.get('data_atto') if indice else (a.get('data_evento') or a.get('data_atto'))) \
                or ded.get('data')
            numero = _intero(a.get('numero')) or ded.get('numero')
            if indice and not numero and re.fullmatch(r'\s*\d{1,4}\s*', a.get('descrizione') or ''):
                numero = int(a['descrizione'])          # negli indici a volte il numero dell'atto finisce nella descrizione
            if numero and numero in orc:
                manuali += 1
                continue
            anno = data_ev.year if data_ev else None
            if not anno and d.get('profilo') == 'kraken':   # Kraken scrive solo l'anno: basta per la chiave della coppia
                anno = _anno_scritto(a.get('data_atto'))
            if indice and tipo == 'Matrimonio' and anno and numero:
                chiave = f'mat:{doc.pk}:{anno}:{numero}'   # la coppia compare due volte nell'indice: un solo evento
            else:
                chiave = f'gem:{part.pk}:{n}'
            if chiave in viste:
                continue
            viste.add(chiave)
            ev = Evento.objects.filter(chiave=chiave).first()
            if ev and ev.corretto_a_mano:
                manuali += 1
                continue
            ev = ev or Evento(chiave=chiave)
            ev.fonte, ev.tipo, ev.origine = fonte, tipo, 'Indice' if indice else 'Atto'
            # anno: dalla data, poi dagli atti vicini, poi dal registro se è di un anno solo (mai il primo di un intervallo)
            ev.data, ev.anno = data_ev, anno or _anno_scritto(a.get('data_atto') if indice else
                                                               (a.get('data_evento') or a.get('data_atto'))) \
                or ded.get('anno') or un_anno
            testo_date = [f"atto {a['data_atto']}" if a.get('data_atto') else '',
                          f"evento {a['data_evento']}" if a.get('data_evento') and not indice else '',
                          ded.get('testo', ''), 'numero dedotto dagli atti vicini' if ded.get('numero') else '',
                          f"anni {info['anni']}" if not ev.anno and info.get('anni') else '']
            ev.data_testo = '; '.join(x for x in testo_date if x)[:300]
            m_fog = re.search(r'fog[^\d]*(\d+)', a.get('descrizione') or '', re.I)
            ev.foglio = int(m_fog.group(1)) if m_fog else None
            ev.numero_atto = numero
            ev.luogo = fonte.comune
            avvisi = [f"documento: {a['descrizione'].strip()}" if tipo in ('Allegato', 'Pubblicazione') and (a.get('descrizione') or '').strip() else '',
                      f"ore: {a['ora_evento']}" if a.get('ora_evento') else '',
                      f"luogo: {a['luogo']}" if a.get('luogo') else '',
                      f"incerto: {a['incerto']}" if a.get('incerto') else '']
            ev.avvisi = '; '.join(x for x in avvisi if x)[:500]
            ev.righe = ' '.join(str(x) for x in a.get('righe_id') or [])[:300]
            ev.trascrizione = (d.get('modello') if d.get('profilo') == 'kraken' else f"Gemini {d.get('modello') or ''}")[:200]
            ev.save()
            ev.persone.all().delete()
            ordini, viste_p = {}, set()
            for p in persone:
                r = (p.get('ruolo') or '').strip().lower()
                ruolo = RUOLO_GEMINI.get(r, r.capitalize() if r else 'Altro') or principale
                if ruolo not in RUOLI_NOTI:            # ruolo inventato o sporco (es. «M in m m m dead»): non diventa un ruolo nuovo
                    ruolo = 'Altro'
                chiave_p = (ruolo, (p.get('nomi') or '').strip().lower(), (p.get('cognome') or '').strip().lower())
                if chiave_p in viste_p:                # la stessa persona con lo stesso ruolo ripetuta dalla risposta
                    continue
                viste_p.add(chiave_p)
                ordini[ruolo] = ordini.get(ruolo, 0) + 1
                sesso = (p.get('sesso') or '').strip().upper()[:1]
                sesso = sesso if sesso in ('M', 'F') else ''
                testo = ', '.join(x for x in (p.get('paternita'), p.get('relazione'), p.get('luogo_nascita') and f"nato a {p['luogo_nascita']}",
                                              p.get('data_nascita') and f"nato il {p['data_nascita']}", p.get('note')) if x)
                q = Persona.objects.create(evento=ev, cognome=(p.get('cognome') or '')[:200], nomi=(p.get('nomi') or '')[:300],
                                           sesso=sesso, eta=(p.get('eta') or '')[:50], professione=(p.get('professione') or '')[:200],
                                           domicilio=(p.get('domicilio') or '')[:200], testo=testo[:500])
                Relazione.objects.create(evento=ev, persona=q, ruolo=ruolo[:50], ordine=ordini[ruolo])
            if indice and not ev.relazioni.filter(ruolo__in=PRINCIPALI).exists():
                prima = ev.relazioni.order_by('pk').first()   # voce d'indice: la persona elencata è la principale
                if prima:
                    prima.ruolo = principale
                    prima.save(update_fields=['ruolo'])
            creati += 1
    return creati, manuali


def _ripulisci_pagina(part, viste):
    """Eventi automatici della pagina non più prodotti (anche quelli del vecchio motore), se non corretti a mano."""
    rimossi = 0
    for ev in Evento.objects.filter(fonte__parte=part, corretto_a_mano=False, origine__in=('Indice', 'Atto')):
        if ev.chiave not in viste:
            ev.delete(); rimossi += 1
    return rimossi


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
    gem = _estratti_gemini(part)
    if gem:                                        # atti estratti da Gemini: prendono il posto del motore a regole
        viste = set()
        creati, manuali = _indicizza_gemini(part, gem, viste)
        rimossi = _ripulisci_pagina(part, viste)
        segna(part, indicizzata_il=timezone.now())
        return creati, manuali, rimossi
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
    creati = manuali = rimossi_gem = 0
    viste = set()
    # marcatore di inizio per ogni registro: resta «in corso» se il run cade prima della fine
    runs = [RunIndice.objects.create(documento=d, inizio=timezone.now()) for d in documenti]
    for doc in documenti:
        info = info_registro(doc.name)
        etichetta(doc)
        from .battesimi import e_battesimi
        from .morti import e_morti
        con_gemini = any(_estratti_gemini(p) for p in doc.parts.select_related('document')[:400])
        if info['fonte'] != 'indice' and not e_battesimi(doc.name) and not e_morti(doc.name) and not con_gemini:
            for part in doc.parts.select_related('typology', 'document'):
                assegna(part)                      # atti: per ora solo il tipo di pagina
            continue
        meta = _metadati(doc)
        tipo = TIPO.get(info['tipo'], 'Altro')
        for part in doc.parts.order_by('order').select_related('document'):
            gem = _estratti_gemini(part)
            if gem:
                v = set()
                c, m = _indicizza_gemini(part, gem, v)
                rimossi_gem += _ripulisci_pagina(part, v)
                viste |= v
            else:
                c, m = _indicizza_pagina(doc, part, info, meta, tipo, viste)
            creati += c
            manuali += m
        log(f'indicizzato {doc.name}')
    # eventi d'indice non più prodotti (righe cancellate, abbinamenti cambiati), se non corretti a mano
    rimossi = rimossi_gem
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
