"""elParet: i libri di famiglia come vista del database. I dati li calcola libri.py (le regole di Claude della chat, con la
sorgente nelle tabelle dell'albero); l'impaginazione è quella del quaderno di ricerca (sezione «Libri»), copiata com'era:
stile del libro di famiglia, A4 orizzontale, etichette sm/fs/geni/rec/src e Photo Discovery nascosto. Cambia solo da dove
arrivano i dati: /goocr/claude/libro/dati.json e /goocr/claude/libro/<sid>.json invece del database dell'artefatto."""
import logging
import os
import re
import threading
import time

from django.contrib.auth.decorators import login_required
from django.db.models import Count, Max, Q
from django.http import Http404, HttpResponse
from django.views.decorators.http import require_POST

from .api import _json

log = logging.getLogger(__name__)

_CACHE = {'firma': None, 'libri': None, 'atti': None}
_BLOCCO = threading.Lock()


def tocca_libro():
    """Da chiamare dopo scritture che non cambiano «aggiornato» (campi di proprietà elparet, mh_id di ritorno)."""
    import time
    from django.core.cache import cache
    cache.set('elparet:libro:tocco', time.time(), None)


def _firma():
    from django.core.cache import cache
    from .models import Evidenza, Famiglia, FiglioFamiglia, Ipotesi, PersonaAlbero, Verifica, VoceQuaderno
    return (cache.get('elparet:libro:tocco'),) + tuple(tuple(x) for x in (PersonaAlbero.objects.aggregate(m=Max('aggiornato'), n=Count('id')).values(),
            Famiglia.objects.aggregate(m=Max('aggiornato'), n=Count('id')).values(),
            FiglioFamiglia.objects.aggregate(m=Max('id'), n=Count('id'), c=Count('id', filter=~Q(certezza=''))).values(),
            Evidenza.objects.aggregate(m=Max('id'), n=Count('id'), a=Count('id', filter=Q(annullata=True))).values(),
            Verifica.objects.aggregate(m=Max('id'), n=Count('id')).values(),
            Ipotesi.objects.aggregate(m=Max('aggiornato'), n=Count('id')).values(),
            VoceQuaderno.objects.filter(collezione__in=('fonti', 'luoghi')).aggregate(m=Max('aggiornato'), n=Count('id')).values()))


def libri_calcolati():
    """Tutti i libri, ricalcolati solo se l'albero è cambiato (libri.py lavora su strutture globali: un calcolo alla volta)."""
    f = repr(_firma())
    with _BLOCCO:
        if _CACHE['firma'] != f:
            from . import libri
            t0 = time.time()
            _CACHE['libri'] = dict(libri.genera())
            _CACHE['atti'] = libri.atti_per_mh()
            from .libro_fonti import ipotesi_nei_libri
            _CACHE['ipotesi'] = ipotesi_nei_libri(_CACHE['libri'])
            _CACHE['firma'] = f
            _CACHE['secondi'] = round(time.time() - t0, 1)
        return _CACHE['libri'], _CACHE['atti']


def ipotesi_stampate():
    """{id ipotesi: {'libri': [...], 'vivente': bool}}: dove esce ogni ipotesi scelta per il libro."""
    libri, _ = libri_calcolati()
    out = {}
    for sid, L in _CACHE['ipotesi'].items():
        for x in L:
            o = out.setdefault(x['id'], {'libri': [], 'vivente': bool(x.get('v')), 'viventi_citati': [v['nome'] for v in x.get('viventi', [])]})
            o['libri'].append(libri[sid]['cognome'])
    return out


@login_required
def dati(request):
    from .libri import distinta
    libri, _ = libri_calcolati()
    return _json({'libri': [{k: v for k, v in b.items() if k != 'tables'} for b in libri.values()],
                  'distinta': distinta({b['cognome']: k for k, b in libri.items()}), 'calcolo_secondi': _CACHE.get('secondi')})


def _mh_del_libro(b):
    mh = set()

    def raccogli(p):
        if isinstance(p, dict):
            if p.get('id'):
                from .libri import mhid
                mh.add(mhid(p['id']) or 'P' + p['id'].strip('@P'))
            for v in p.values():
                raccogli(v)
        elif isinstance(p, list):
            for v in p:
                raccogli(v)
    raccogli(b['tables'])
    return mh


def _luoghi_del_libro(x):
    if isinstance(x, dict):
        return {v for k, v in x.items() if k in ('bp', 'dp', 'mp') and v}.union(*(_luoghi_del_libro(v) for v in x.values()))
    return set().union(*(_luoghi_del_libro(v) for v in x)) if isinstance(x, (list, tuple)) else set()


@login_required
def documenti(request, sid):
    """Appendice del libro: gli atti in archivio collegati alle persone del libro, con ritaglio e testo riga per riga."""
    from .api import _eventi_utente
    libri, atti = libri_calcolati()
    b = libri.get(sid)
    if b is None:
        raise Http404
    mh = _mh_del_libro(b) - _mh_viventi(b)
    chi = {}
    for k, v in atti.items():
        if k in mh:
            for x in v:
                if x.get('ep'):
                    chi.setdefault(int(x['ep']), set()).add(k)
    out, saltati = [], []
    for e in _eventi_utente(request.user).filter(pk__in=chi).select_related('fonte').prefetch_related('relazioni__persona'):
        try:                                               # un atto difettoso non deve far sparire tutti gli altri
            out.append(_documento(e, sorted(chi[e.pk])))
        except Exception:
            log.exception('libro %s: atto %s non preparato', sid, e.pk)
            saltati.append(e.pk)
    # una voce d'indice può non avere pagina, registro o numero: in fondo al suo anno
    out.sort(key=lambda d: tuple((x is None, x or 0) for x in (d['anno'], d['doc'], d['pagina'], d['numero'])))
    return _json({'documenti': out, 'saltati': saltati})


def _documento(e, mh):
    from .libro_fonti import voce_indice
    from .api_oracolo import righe_atto
    f, n = e.fonte, e.fonte.pagina
    pagina = f'/goocr/claude/api/img/{f.documento_id}/{n}' if f.documento_id and n else ''
    return {'ev': e.pk, 'mh': mh, 'tipo': e.tipo, 'data': e.data.strftime('%d/%m/%Y') if e.data else e.data_testo,
            'anno': e.anno, 'numero': e.numero_atto, 'comune': f.comune, 'registro': f.registro, 'doc': f.documento_id, 'pagina': n,
            'indice': voce_indice(e),
            # un allegato è un foglio a sé (bolli e timbri compresi): nel libro va intero, a tutta pagina
            'img': f'{pagina}?w=1800' if e.tipo == 'Allegato' and pagina else
                   f'/goocr/claude/api/img/evento/{e.pk}?w=1400' if f.parte_id else f'{pagina}?w=1400' if pagina else '',
            'img_pagina': f'{pagina}?w=1400' if pagina else '',          # ripiego se il ritaglio dell'atto non si trova
            'righe': [r.get('testo') or '' for r in righe_atto(e)], 'verificato': e.corretto_a_mano,
            'persone': [{'ruolo': r.ruolo, 'n': f'{r.persona.nomi} {r.persona.cognome}'.strip(), 'eta': r.persona.eta,
                         'occ': r.persona.professione, 'dom': r.persona.domicilio}
                        for r in sorted(e.relazioni.all(), key=lambda r: (r.ruolo != 'Neonato' and r.ruolo != 'Defunto', r.pk))]}


def _mh_viventi(b):
    """Gli id dei viventi del libro: i loro atti non si mandano (l'atto direbbe data e luogo)."""
    from .libri import mhid
    out = set()

    def giu(x):
        if isinstance(x, dict):
            if x.get('viv') and x.get('id'):
                out.add(mhid(x['id']) or 'P' + x['id'].strip('@P'))
            for v in x.values():
                giu(v)
        elif isinstance(x, (list, tuple)):
            for v in x:
                giu(v)
    giu(b)
    return out


def dati_da_stampare(sid):
    """I dati di un libro come escono (senza le fonti dei viventi): li fotografa il registro delle revisioni."""
    libri, atti = libri_calcolati()
    b = libri.get(sid)
    if b is None:
        return None
    mh = _mh_del_libro(b) - _mh_viventi(b)
    return {'libro': b, 'fonti': {k: v for k, v in atti.items() if k in mh}, 'ipotesi': _CACHE['ipotesi'].get(sid, [])}


@login_required
def libro_json(request, sid):
    libri, atti = libri_calcolati()
    b = libri.get(sid)
    if b is None:
        raise Http404
    from . import libro_fonti, libro_luoghi, libro_revisioni
    mh = _mh_del_libro(b)
    fonti = {k: v for k, v in atti.items() if k in mh - _mh_viventi(b)}
    risposta = {'libro': b, 'fonti': fonti, 'ipotesi': _CACHE['ipotesi'].get(sid, []), 'intro': libro_fonti.introduzione(sid), 'revisioni': libro_revisioni.storia(sid),
                'luoghi_estesi': {x: libro_luoghi.voce(x) for x in _luoghi_del_libro(b)}}
    try:                                                   # un'appendice che non si calcola non deve togliere il libro
        voci = [x for v in fonti.values() for x in v]
        risposta['registri'], comuni = libro_fonti.registri_citati(
            request.user, {int(i) for x in voci for i in [x.get('ep')] + x.get('ind', []) if i}, {x['parte'] for x in voci if x.get('parte')})
        risposta['copertura'] = libro_fonti.copertura(request.user, comuni)
    except Exception:
        log.exception('libro %s: appendici delle fonti non calcolate', sid)
        risposta['appendici_errore'] = True
    return _json(risposta)


SERVIZIO_PDF = os.environ.get('SERVIZIO_PDF', 'http://pdf:8010')   # contenitore «pdf» (cartella pdf_libro)


@login_required
@require_POST
def pdf_crea(request):
    """Il libro già impaginato (HTML, segnalibri) passa al servizio che ne fa un PDF; risponde con l'id da chiedere poi a pdf_prendi."""
    import requests
    try:
        r = requests.post(SERVIZIO_PDF + '/crea', data=request.body, headers={'Content-Type': 'application/json'}, timeout=(5, 120))
        return _json(r.json(), status=r.status_code)
    except (requests.RequestException, ValueError):
        log.exception('libro: servizio PDF non raggiungibile')
        return _json({'errore': 'il servizio che crea i PDF non risponde'}, status=503)


@login_required
def pdf_prendi(request, idl):
    import requests
    if not re.fullmatch('[0-9a-f]{32}', idl):
        raise Http404
    try:
        r = requests.get(f'{SERVIZIO_PDF}/{idl}', timeout=(5, 120))
    except requests.RequestException:
        return _json({'errore': 'il servizio che crea i PDF non risponde'}, status=503)
    if r.status_code == 200 and request.GET.get('revisione', '').isdigit():
        from .libro_revisioni import archivia_pdf
        try:
            archivia_pdf(int(request.GET['revisione']), r.content)
        except OSError:                                    # disco pieno: il PDF arriva lo stesso, nel registro risulta non archiviato
            log.exception('libro: PDF della revisione %s non archiviato', request.GET['revisione'])
    return HttpResponse(r.content, status=r.status_code, content_type=r.headers.get('Content-Type', 'application/json'))


@login_required
def pagina(request):
    import json
    from .api_albero import impostazioni
    from .libro_revisioni import NOTA_CSS, NOTA_JS
    from .models import Evidenza, Famiglia, PersonaAlbero
    from .ui import guscio
    cfg = json.dumps(impostazioni(), ensure_ascii=False).replace('</', '<\\/')
    ev = Evidenza.objects.filter(annullata=False)
    num = [('Persone', PersonaAlbero.objects.count(), 'nell\'albero'), ('Famiglie', Famiglia.objects.count(), 'coppie e genitori'),
           ('Atti collegati', ev.filter(tipo='atto').count(), 'evidenze su atti'), ('Indizi', ev.filter(tipo='indizio').count(), 'fonti esterne'),
           ('Senza evidenze', PersonaAlbero.objects.filter(evidenze__isnull=True).count(), 'persone')]
    cont = ''.join(f'<span title="{d}"><b>{n:,}</b> {t.lower()}</span>'.replace(',', '.') for t, n, d in num)
    corpo = ('<style>' + NOTA_CSS + '</style><style id="libro-css">' + PAGINA_CSS + CSS + '</style><section class="sec" id="sec-libri">'
             '<div class="lbk-testa"><div class="lbk-riga"><div id="lbk-ora"></div><span class="grow"></span>'
             '<div class="bkbar lbk-azioni"><button id="bkp">Stampa</button><button id="bkd">Scarica</button><button id="bkpdf" title="Crea un PDF da sfogliare: segnalibri a lato, codici delle famiglie e atti cliccabili">PDF</button><a href="/goocr/claude/libro/revisioni/" style="font-size:12px">Revisioni</a>'
             '<label class="lbk-chip"><input type="checkbox" id="bkv"><span>nascondi viventi</span></label><label class="lbk-chip"><input type="checkbox" id="bkpl" checked><span>luoghi</span></label><label class="lbk-chip"><input type="checkbox" id="bkat"><span>mostra atti</span></label><label class="lbk-chip"><input type="checkbox" id="bknl"><span>la nostra linea</span></label>'
             '<span class="lbk-info" title="Un libro per cognome, impostato come il libro di famiglia: copertina, introduzione, la linea diretta, '
             'poi una pagina per ogni famiglia (capofamiglia) con i figli numerati, i coniugi e il rimando alla famiglia dei figli maschi che ne hanno una. '
             'Codice famiglia = lettera del gruppo + numero (A01, A02…). Generato dall\'albero di elParet. Stampa: A4 orizzontale. '
             'Dei viventi compaiono nome e anno di nascita; con «nascondi viventi» non compaiono.">?</span></div></div>'
             '<div id="bkl" hidden></div><div class="lbk-cont" id="lbk-cont" hidden><span title="cognomi"><b id="lbk-libri">–</b> libri</span>' + cont + '</div><div id="bks" class="note"></div></div>'
             '<div id="book"></div></section>')
    return guscio(request, 'Libri di famiglia', 'albero', corpo, 'const CFG=' + cfg + ';' + NOTA_JS + JS)


PAGINA_CSS = """
#sec-libri{--bg:#f1f3f4;--ink:#202124;--mut:#5f6368;--line:#dadce0;--card:#fff;--acc:#5f6368;margin:calc(-1 * var(--py)) calc(-1 * var(--px)) 0}
#sec-libri .note{font-size:12px;color:var(--mut)}
#sec-libri .bkbar button{background:var(--card)!important;color:var(--ink)!important;border:1px solid var(--line)!important}
#sec-libri .bkbar button.on{background:var(--acc)!important;color:#fff!important;border-color:var(--acc)!important}
.lbk-testa{position:sticky;top:var(--barh,44px);z-index:5;background:var(--bg2,#f1f3f4);border-bottom:1px solid var(--line);padding:6px 12px 4px;box-shadow:0 2px 4px rgba(0,0,0,.06)}
#bkl .lbk-cont{display:flex;flex-wrap:wrap;gap:2px 20px;margin:0 18px 12px;font-size:12px;color:var(--mut)}#bkl .lbk-cont b{font-size:13px;font-weight:500;color:var(--ink)}
.lbk-riga{display:flex;flex-wrap:wrap;gap:6px 14px;align-items:center}
.lbk-azioni{margin:0!important;gap:8px!important}.lbk-azioni label{font-size:12px;white-space:nowrap}
.lbk-info{display:inline-flex;width:20px;height:20px;border-radius:50%;border:1px solid var(--line);align-items:center;justify-content:center;font-size:12px;color:var(--mut);cursor:help;background:var(--card)}
/* Material 3: superfici tonali al posto dei bordi, un tono per nonno (--q testo, --qc contenitore, --qs scheda) */
#sec-libri{--q:#444746;--qc:#e1e3e1;--qs:#f3f4f4}
#sec-libri [data-q="4"]{--q:#0b4a8f;--qc:#d3e3fd;--qs:#f3f7fe}#sec-libri [data-q="5"]{--q:#8a3516;--qc:#ffdbcf;--qs:#fff6f3}
#sec-libri [data-q="6"]{--q:#1d5737;--qc:#c9ecd3;--qs:#f2faf4}#sec-libri [data-q="7"]{--q:#652d7a;--qc:#f1dafa;--qs:#fbf5fd}
#sec-libri button:focus-visible,#sec-libri .lbk-chip:focus-within{outline:2px solid var(--q);outline-offset:2px}
#lbk-ora{display:flex;flex-wrap:wrap;align-items:center;gap:4px;font-size:13px}
#lbk-ora button{font:inherit;cursor:pointer;border:0;color:#444746;background:transparent;border-radius:20px;height:40px;padding:0}
#lbk-ora .lbk-scegli{display:inline-flex;align-items:center;gap:12px;padding:0 16px 0 20px;background:var(--qc);color:var(--q);font-size:16px;font-weight:500}
#lbk-ora .lbk-scegli:hover{box-shadow:inset 0 0 0 40px color-mix(in srgb,var(--q) 8%,transparent)}
#lbk-ora .lbk-scegli i{width:7px;height:7px;border:solid currentColor;border-width:0 2px 2px 0;transform:translateY(-2px) rotate(45deg);transition:transform .2s}
#lbk-ora .lbk-scegli[aria-expanded="true"] i{transform:translateY(2px) rotate(225deg)}
#lbk-ora .lbk-via{width:40px;font-size:22px;line-height:36px}#lbk-ora .lbk-via:hover{background:rgba(68,71,70,.08)}
#lbk-ora .lbk-dove{margin-left:6px;color:var(--mut);line-height:1.35}#lbk-ora .lbk-dove b{font-weight:500;color:var(--q)}
#bkl{position:absolute;left:12px;right:12px;top:calc(100% + 4px);background:#fff;border-radius:24px;box-shadow:0 2px 6px 2px rgba(0,0,0,.12),0 1px 2px rgba(0,0,0,.24);padding:14px;max-height:calc(100vh - 190px);overflow:auto;box-sizing:border-box}
#bkl[hidden],#bkl [hidden]{display:none!important}
#bkl .lbk-cerca{display:flex;align-items:center;gap:12px;height:44px;padding:0 18px;margin-bottom:12px;border-radius:22px;background:#eef0f1}
#bkl .lbk-cerca svg{flex:none;width:20px;height:20px;fill:none;stroke:#444746;stroke-width:2;stroke-linecap:round}
#bkl .lbk-cerca input{flex:1;min-width:0;height:100%;border:0!important;outline:0;box-shadow:none!important;background:transparent!important;font:inherit;font-size:15px;color:var(--ink)}
#bkl .lbk-cerca span{font-size:12px;color:var(--mut)}
#bkl .lbk-cerca:focus-within{box-shadow:inset 0 0 0 2px #444746}
#bkl .lbk-fam{columns:3 300px;column-gap:12px}
#bkl .lbk-nonno{break-inside:avoid;background:var(--qs);border-radius:16px;padding:10px 8px 8px;margin:0 0 12px}
#bkl h3{margin:0 12px 4px;font-size:12px;font-weight:500;letter-spacing:.02em;color:var(--q)}
#bkl ul{list-style:none;margin:0;padding:0}
#bkl ul ul{margin-left:17px;padding-left:5px;border-left:1px solid color-mix(in srgb,var(--q) 20%,transparent)}
#bkl button{font:inherit;display:flex;align-items:center;gap:8px;width:100%;height:28px;padding:0 12px;text-align:left;cursor:pointer;color:var(--ink);background:transparent;border:0;border-radius:14px}
#bkl button b{font-size:14px;font-weight:500;white-space:nowrap}
#bkl button i{flex:1;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;font-size:12px;font-style:normal;color:var(--mut)}
#bkl button small{font-size:12px;color:var(--mut);font-variant-numeric:tabular-nums}
#bkl button em{font-style:normal;font-size:11px;color:var(--q);background:var(--qc);border-radius:8px;padding:1px 7px;white-space:nowrap}
#bkl button:hover{background:color-mix(in srgb,var(--q) 8%,transparent)}
#bkl button.on{background:var(--qc);color:var(--q)}#bkl button.on i,#bkl button.on small{color:var(--q)}#bkl button.on em{background:#fff}
#bkl button.no{opacity:.45}
#bkl .lbk-vuoto{margin:8px 18px;color:var(--mut);font-size:13px}
#sec-libri .lbk-chip{position:relative;cursor:pointer;display:inline-flex}
#sec-libri .lbk-chip input{position:absolute;opacity:0;width:100%;height:100%;margin:0;cursor:pointer}
#sec-libri .lbk-chip span{display:inline-flex;align-items:center;height:32px;padding:0 12px;border-radius:8px;box-shadow:inset 0 0 0 1px #c4c7c5;color:#444746;font-size:13px}
#sec-libri .lbk-chip input:checked+span{background:#dde3ea;box-shadow:none;color:#1f1f1f}
#sec-libri .lbk-chip input:checked+span::before{content:'';width:5px;height:10px;margin:-3px 9px 0 2px;border:solid currentColor;border-width:0 2px 2px 0;transform:rotate(45deg)}
#sec-libri .lbk-chip:hover span{background:#eceeef}
#sec-libri .rvn{cursor:pointer}#sec-libri .rvn:hover,#sec-libri .rvn:focus-visible{background:#eef0f1}
@media screen{#sec-libri .rvn::after{content:' ✎';color:#0b57d0}#sec-libri .rvn:empty::after{content:'aggiungi una nota ✎'}}
#sec-libri .lbk-azioni button{height:32px;border-radius:16px!important;padding:0 14px!important;font-weight:500}
@media(max-width:700px){#bkl{left:4px;right:4px;border-radius:16px;padding:8px}#bkl .lbk-cerca span{display:none}}
#sec-libri .lbk-azioni button{min-height:0!important}
#sec-libri #book{padding:12px}
#book [id^="tav-"]{scroll-margin-top:110px}
@media print{.appbar,.side,.foot,.lbk-testa{display:none!important}.main{padding:0!important}}
"""

# ---- dal quaderno di ricerca (sezione «Libri»), invariato salvo le regole di stampa riferite alla pagina dell'artefatto
CSS = r"""
#sec-libri .bkbar{display:flex;flex-wrap:wrap;gap:6px;align-items:center;margin:6px 0 10px}
#sec-libri .bkbar button{font:inherit;font-size:13px;border:1px solid var(--line);background:var(--card);border-radius:8px;padding:6px 10px;min-height:36px;cursor:pointer}
#sec-libri .bkbar button.on{background:var(--acc);color:#fff;border-color:var(--acc)}
#sec-libri .bkbar button small{opacity:.8}
#book{--bk-ink:#1b1b1b;font-family:Georgia,"Times New Roman",serif;color:var(--bk-ink)}
#book .pg{background:#fff;color:#1b1b1b;width:297mm;min-height:210mm;margin:0 auto 10px;padding:9mm 8mm;position:relative;box-shadow:0 1px 4px rgba(0,0,0,.18);border-radius:2px;box-sizing:border-box}
#book .cov{display:flex;flex-direction:column;justify-content:center;align-items:center;text-align:center;border:2px solid #1b1b1b;outline:1px solid #1b1b1b;outline-offset:-8px}
#book .cov h1{font-size:64px;letter-spacing:.06em;margin:0;font-weight:400}
#book .cov .s1{font-size:20px;margin:8px 0 26px;font-style:italic}
#book .cov .s2{font-size:15px;line-height:1.6}
#book .cov .s3{font-size:12px;margin-top:40px;color:#555}
#book h2{font-size:22px;font-weight:400;letter-spacing:.04em;border-bottom:1px solid #1b1b1b;padding-bottom:4px;margin:0 0 10px}
#book p{font-size:12.5px;line-height:1.5;margin:0 0 7px;text-align:justify}
#book table.gt{border-collapse:collapse;width:100%;font-size:11.5px;margin:6px 0 10px}
#book table.gt th,#book table.gt td{border-bottom:1px solid #bbb;padding:3px 5px;text-align:left;vertical-align:top}
#book .cd{display:inline-block;border:1px solid currentColor;padding:0 4px;font-size:10.5px;font-weight:700;line-height:1.35;white-space:nowrap;text-decoration:none}
#book a.cd{cursor:pointer}
#book .stamp{display:inline-block;border:2px solid currentColor;outline:1px solid currentColor;outline-offset:2px;padding:4px 14px;font-size:30px;font-weight:700;letter-spacing:.03em;margin:14px auto 0;text-transform:uppercase}
#book .gsep{display:flex;align-items:center;gap:14px;padding:0 0 6px;border-bottom:2px solid var(--fc,#1b1b1b);margin-bottom:6px}
#book .gsep p{margin:0!important;text-align:left!important;font-size:12px}
#book .gsep{padding-top:4px}
#book .gsep .stamp{font-size:20px;margin:0;padding:2px 10px}
#book .mh{font-size:9.5px;color:#777;margin-left:4px}
#book .ft{font-size:9.5px;color:#666;text-align:center;margin-top:8px}
#book .tt,#book .tt ul{list-style:none;margin:0;padding:0}
#book .tt ul{margin-left:16px;padding-left:0}
#book .tt li{position:relative;padding:1px 0 1px 12px;font-size:11px;line-height:1.35}
#book .tt ul>li{border-left:1px solid #999}#book .tt ul>li:last-child{border-left-color:transparent}#book .tt ul>li::before{content:'';position:absolute;left:-1px;top:0;width:10px;height:.8em;border-left:1px solid #999;border-bottom:1px solid #999}
#book .tt .cd{margin-right:5px}
#book .tt .an{font-weight:700}
#book table.gt.zb tr:nth-child(even) td{background:#f6f4f0}
#book table.gt td.c,#book table.gt th.c{text-align:center}
#book table.gt.ix{font-size:10.5px}
#book .tv3{margin:0 0 10px;break-inside:avoid;page-break-inside:avoid}
#book table.dst{width:100%;table-layout:fixed;border-collapse:collapse;font-size:10.5px;line-height:1.3}
#book table.dst td{overflow-wrap:anywhere}
#book hr.sps{border:0;border-top:1px dotted #bbb;margin:2px 0}
#book table.dst th,#book table.dst td{border:1px solid #bbb;padding:2px 5px;vertical-align:top}
#book table.dst th{background:#eee;font-weight:600;font-size:9.5px;text-transform:uppercase;letter-spacing:.03em}
#book table.dst tr.dh td{border:1.5px solid #1b1b1b;padding:4px 6px;background:#fff}
#book .dhw{display:flex;gap:10px;align-items:flex-start}
#book table.dht{flex:1;border-collapse:collapse;table-layout:fixed;font-size:10.5px}
#book table.dst table.dht th,#book table.dst table.dht td{border:0;border-bottom:1px solid #ddd;padding:2px 5px;text-align:left;vertical-align:top}
#book table.dst table.dht th{background:transparent!important;font-size:9px;text-transform:uppercase;letter-spacing:.03em;color:#666;font-weight:600}
#book table.dst table.dht tr.dhh th{border-bottom:1px solid #1b1b1b}
#book table.dst table.dht td.c,#book table.dst table.dht th.c{text-align:center}
#book table.dht .gn{font-size:14px;font-weight:700}
#book table.dst th{color:#1b1b1b!important;position:static!important}
#book .tv3{--fl:color-mix(in srgb,var(--fc,#888) 9%,#fff);--fm:color-mix(in srgb,var(--fc,#888) 22%,#fff)}
#book .tv3 table.dst{border-top:3px solid var(--fc,#1b1b1b)}
#book .tv3 table.dst>tbody>tr:nth-child(even):not(.let)>td{background:var(--fl)}
#book .tv3 table.dst tr.let td{background:var(--fm)!important}
#book .tv3 table.dst>thead>tr:not(.dh)>th{background:var(--fm)!important}
#book .tv3 table.dst tr.dh td{background:var(--fl)!important;border-color:var(--fc,#1b1b1b)!important}
#book .tv3 table.dht tr:not(.dhh) th{color:var(--fc)!important}
#book .tv3 table.dst table.dht th,#book .tv3 table.dst table.dht td{background:var(--fl)!important}
#book .tv3 .gn{color:var(--fc)}
@media print{#book .tv3 *{-webkit-print-color-adjust:exact;print-color-adjust:exact}}
#book .pgn{position:absolute;bottom:1.5mm;left:0;right:0;text-align:center;font-size:9px;color:#777}
@media print{#book .pgn{display:none}}
@page{@bottom-center{content:"Pag. " counter(page) " di " counter(pages);font:9px Georgia,serif;color:#555}}
#book .aref{color:inherit;text-decoration:underline;text-decoration-thickness:1px}
#book .dref{font-size:9px;font-weight:700;color:#1b1b1b;border:1px solid #999;border-radius:3px;padding:0 3px;margin-right:3px;text-decoration:none;white-space:nowrap}
#book .pgdoc{display:flex;flex-direction:column;gap:4mm}
#book .docx{display:flex;flex-direction:column;break-inside:avoid;border-top:2px solid #1b1b1b;padding-top:2mm}
#book .doch{font-size:11px;margin-bottom:2mm}#book .docn{display:inline-block;border:1.5px solid #1b1b1b;padding:0 5px;font-weight:700}
#book .docb{display:flex;gap:4mm}
#book .doci{flex:0 0 58%;display:flex;align-items:flex-start;justify-content:center}#book .doci img{max-width:100%;max-height:82mm;object-fit:contain;border:1px solid #ccc}
#book .doct{flex:1;font-size:10px;line-height:1.3}
#book ol.docr{margin:0 0 2mm;padding-left:22px;font-family:Georgia,serif}#book ol.docr li{margin:0;padding:0}
#book table.docp{border-collapse:collapse;font-size:9.5px;width:100%}#book table.docp th{text-align:left;color:#666;font-weight:600;padding:1px 4px 1px 0;white-space:nowrap;vertical-align:top;background:none;border:0}#book table.docp td{padding:1px 0;border:0}
@media print{#book .doci img{max-height:80mm}}
#book .gs-grid{display:grid;grid-template-columns:repeat(4,1fr);gap:3mm;margin:4mm 0}
#book .gs-n{border:1px solid color-mix(in srgb,var(--fc) 40%,#fff);border-left:4px solid var(--fc);background:var(--fl);padding:2mm 3mm}
#book .gs-n b{display:block;font-size:20px;line-height:1.1;color:#1b1b1b}#book .gs-n span{font-size:11px;font-weight:600;text-transform:uppercase;letter-spacing:.04em;color:#444}#book .gs-n small{display:block;font-size:10px;color:#555;margin-top:1mm}
#book .gs-row{display:grid;grid-template-columns:2fr 1fr;gap:4mm;margin-bottom:3mm}#book .gs-box{border:1px solid #ccc;padding:2mm 3mm}#book .gs-box h3{font-size:11px;text-transform:uppercase;letter-spacing:.04em;margin:0 0 2mm;color:#444}#book .gs-box p{margin:0 0 1.5mm!important;font-size:11px;text-align:left!important}
#book .gs-bars{display:flex;justify-content:center;align-items:flex-end;gap:2px;height:34mm}#book .gs-bar{flex:1;max-width:16mm;display:flex;flex-direction:column;align-items:center;justify-content:flex-end;height:100%;font-size:8.5px}#book .gs-bar i{display:block;width:80%;min-height:1px}#book .gs-bar b{order:-1;font-weight:600}#book .gs-bar span{color:#666;margin-top:1px}
#book [id^="grp-"]{scroll-margin-top:160px}
#book .pggrp{--fl:color-mix(in srgb,var(--fc) 9%,#fff)}
#book .docx.lungo .docb{display:block}#book .docx.lungo .doct{columns:3;column-gap:6mm;margin-top:3mm}#book .docx.lungo .doci img{max-height:70mm}
#book.misura .pg{min-height:0}#book .ttp{columns:2;column-gap:8mm}#book .ttr{height:17px;line-height:17px;font-size:11px;white-space:nowrap;overflow:hidden;break-inside:avoid}#book .ttr>i{font:13px/17px Consolas,"DejaVu Sans Mono",monospace;white-space:pre;color:#999}#book .ttr .cd{line-height:1.2;font-size:10px}
#book .docx.solo .doci img{max-height:172mm}#book .doci.senza{height:24mm!important;align-items:center;border:1px dashed #bbb;font-size:11px;color:#666;font-style:italic}#sec-libri .lbk-guasto{background:#fdecea;color:#8a1c12;border:1px solid #d9534a;border-radius:8px;padding:7px 11px;margin:6px 0;font-size:14px}#sec-libri .lbk-guasto button{margin-left:8px;border:1px solid #8a1c12!important;background:#fff!important;color:#8a1c12!important;border-radius:6px;padding:2px 10px!important;min-height:0!important;cursor:pointer}
#book .pgal{display:flex;gap:6mm;align-items:stretch}
#book .pgal .alf{flex:0 1 auto;display:flex;align-items:center;justify-content:center;height:192mm;max-width:178mm}
#book .pgal .alf img{max-height:192mm;max-width:178mm;width:auto;height:auto;object-fit:contain;border:1px solid #ccc}
#book .pgal .alf.senza{width:120mm;border:1px dashed #bbb;font-size:11px;color:#666;font-style:italic}
#book .pgal .alt{flex:1 1 85mm;min-width:85mm;height:192mm;overflow:hidden;font-size:12.5px;line-height:1.4}
#book .pgal h2{font-size:17px;margin:0 0 1mm}#book .pgal .alint{font-size:11px;color:#555;margin:0 0 3mm;text-align:left}
#book .pgal .doch{border-top:2px solid #1b1b1b;padding-top:2mm;margin-bottom:1mm}#book .pgal .alr{font-size:11px;margin-bottom:1.5mm}
#book .pgal ol.docr{margin:2mm 0 3mm;font-size:13.5px;line-height:1.45}#book .pgal table.docp{font-size:11.5px}
@media print{#book .pgal{height:192mm;overflow:hidden}}
#book.misura .doci{height:80mm}#book.misura .solo .doci{height:172mm}
#book table.dst tr.segue td{border:0;background:none!important;font-size:11px;font-weight:700;color:var(--fc);padding:0 0 3px}
#book h2 small{font-size:12px;color:#666}
#carica{max-width:297mm;margin:12px auto;background:#211d18;color:#efe6d4;border-radius:8px;padding:22px 26px 18px;font-family:Georgia,"Times New Roman",serif;overflow:hidden;box-sizing:border-box}
#carica [hidden]{display:none!important}
#carica .ca-t b{display:block;font-size:26px;font-weight:400;letter-spacing:.03em}#carica .ca-t span{font-size:14px;color:#c9bb9f}
#carica .ca-scena{display:grid;grid-template-columns:58% 1fr;gap:22px;margin:16px 0 14px;height:300px}
#carica .ca-img{position:relative;overflow:hidden;background:#14110e;border-radius:3px}
#carica .ca-img img{width:100%;height:100%;object-fit:contain;display:block}
#carica .ca-img.via img{animation:ca-entra .5s ease-out}
#carica .ca-img i{position:absolute;top:0;bottom:0;left:0;width:22%;background:linear-gradient(90deg,transparent,rgba(255,221,150,.38),transparent);mix-blend-mode:screen;opacity:0}
#carica .ca-img.via i{animation:ca-luce .65s linear}
#carica .ca-txt{overflow:hidden;min-width:0}#carica .ca-chi{font-size:22px;line-height:1.2}#carica .ca-dati{font-size:13px;color:#e0b866;margin:3px 0 10px}
#carica ol{list-style:none;margin:0;padding:0;font-size:13px;line-height:1.55;font-style:italic;color:#d8ccb4}#carica li{white-space:nowrap;overflow:hidden;text-overflow:ellipsis;animation:ca-riga .3s ease-out both}
#carica .ca-film{overflow:hidden;height:64px;margin-bottom:14px}#carica .ca-film div{display:flex;gap:6px}
#carica .ca-film img{height:64px;width:104px;flex:none;object-fit:cover;border-radius:2px;opacity:.75;animation:ca-film .4s ease-out}
#carica .ca-barra{height:6px;background:#3b342b;border-radius:3px;overflow:hidden;margin-top:14px}#carica .ca-barra i{display:block;height:100%;width:0;background:#e0b866;border-radius:3px;transition:width .25s}
#carica .ca-barra.ind i{width:28%!important;transition:none;animation:ca-ind 1.3s ease-in-out infinite alternate}
#carica .ca-n{font-size:13px;color:#c9bb9f;margin-top:7px;min-height:18px;font-variant-numeric:tabular-nums}
@keyframes ca-entra{from{opacity:.45;transform:scale(1.05)}}@keyframes ca-luce{from{left:-22%;opacity:1}to{left:100%;opacity:1}}@keyframes ca-riga{from{opacity:0;transform:translateX(10px)}}@keyframes ca-film{from{margin-left:-110px;opacity:0}}@keyframes ca-ind{from{transform:translateX(0)}to{transform:translateX(257%)}}
@media (max-width:800px){#carica .ca-scena{grid-template-columns:1fr;height:auto}#carica .ca-img{height:190px}#carica .ca-txt{height:150px}}
@media (prefers-reduced-motion:reduce){#carica *{animation:none!important}}
@media print{#carica{display:none!important}}
#book .ftree{margin:6px 0 2px;border-top:1px dotted #bbb;padding-top:4px;break-inside:avoid}
#book .ftl{font-size:9px;text-transform:uppercase;letter-spacing:.05em;color:#666;margin-bottom:2px}
#book .dcode{flex:0 0 auto;border:2px solid;font-size:18px;font-weight:700;padding:0 7px;line-height:1.3;text-decoration:none}
#book .dhm{flex:1}
#book .dhm .gn{font-size:14px;font-weight:700;text-transform:uppercase;letter-spacing:.03em}
#book .dhm .dd{font-size:10.5px;margin-left:6px}
#book .dsp,#book .dfr{font-size:10.5px;margin-top:1px}
#book .dfr{color:#444}
#book table.dst tr.let td{background:#f6f4f0;font-style:italic;font-size:10px}
#book table.dst td.c,#book table.dst th.c{text-align:center}
#book table.dst td.nk{color:#777;font-style:italic}
#book table.dst tr.hast td:nth-child(2) b{text-decoration:underline;text-decoration-thickness:1px}
#book .dpl{font-size:9px;color:#555}
#book td.fat{font-size:9px;line-height:1.25}
#book .fa b{display:inline-block;min-width:9px}
#book .ek{display:inline-block;font-size:7.5px;text-transform:uppercase;letter-spacing:.03em;padding:0 3px;border-radius:2px;border:1px solid #999;line-height:1.3}
#book .ek.ea{background:#1f5f3a;color:#fff;border-color:#1f5f3a}
#book .ek.ex{background:#2d4f86;color:#fff;border-color:#2d4f86}
#book .ek.e-sm{background:#f26b21;color:#fff;border-color:#d9561a}
#book .ek.e-fs{background:#87b940;color:#fff;border-color:#6f9a33}
#book .ek.e-geni{background:#1b9bd7;color:#fff;border-color:#1580b2}
#book .ek.e-rec{background:#cfe0f5;color:#1b1b1b;border-color:#9bb8de}
#book .ek.e-disc,#book .ek.e-src{background:#eee;color:#333}
#book .fi{color:#555}
#book .fi a{color:inherit}
@media print{#book .ek{-webkit-print-color-adjust:exact;print-color-adjust:exact}}
#book .lg{display:inline-block;width:7px;height:7px;border:1.2px solid #1b1b1b;border-radius:50%;background:#fff;vertical-align:baseline;-webkit-print-color-adjust:exact;print-color-adjust:exact}
#book .lg.doc{background:#1b1b1b}#book .lg.ded{background:linear-gradient(90deg,#1b1b1b 50%,#fff 50%)}
#book .ahn{display:inline-block;font:600 8.5px/1.3 Georgia,serif;color:#444;border-bottom:1px solid #999;white-space:nowrap}
#book .fa.alt{color:#444}#book .fa a{color:inherit}#book .sep-ind{font-size:7.5px;text-transform:uppercase;letter-spacing:.05em;color:#666}#book .sep-ind.dopo{border-top:1px dotted #999;margin-top:2px;padding-top:1px}
#book .fnote{border-left:3px solid var(--fc);padding:1px 0 1px 8px;margin:2px 0 8px}#book .fnote p{font-size:10px!important;line-height:1.4;margin:2px 0 0!important;text-align:left!important}#book .fnt{font-size:10.5px;color:var(--fc)}
#book table.tipo td{vertical-align:top;line-height:1.35}#book .hstati{font-size:13px;margin:10px 0 4px}#book table.tluo td{border-bottom:0}#book table.tluo tr.cap td{border-top:1px solid #bbb}
#book .pgintro h3{font-size:15px;margin:12px 0 5px}#book .pgintro p,#book .pgintro li{font-size:13.5px;line-height:1.55}#book .pgintro ul{margin:0 0 8px;padding-left:20px}
#book .dat{font-size:9.5px;margin-top:1px;color:#333}
#book .dat .fa{margin-right:10px}
@media print{#book table.dst th{-webkit-print-color-adjust:exact;print-color-adjust:exact}#book table.dst thead{display:table-header-group}}
@media print{#book table.gt.zb tr:nth-child(even) td{background:#f6f4f0;-webkit-print-color-adjust:exact;print-color-adjust:exact}}
@media print{
 @page{size:A4 landscape;margin:9mm 8mm}
 html,.main,.sec,#sec-libri{background:#fff!important}
 #book,#sec-libri #book{padding:0!important;zoom:1!important}
 body{background:#fff!important}
 #sec-libri>*:not(#book),#book .mh{display:none!important}
 #sec-libri{display:block!important;padding:0!important;margin:0!important;border:0!important;box-shadow:none!important}
 #book .pg{box-shadow:none;margin:0;padding:0;width:auto;min-height:0;border-radius:0;break-before:page;page-break-before:always}
 #book .pg:first-child{break-before:auto;page-break-before:auto}
 #book .cov{height:190mm}
 #book .pg>:last-child,#book .pg>:last-child>:last-child{margin-bottom:0!important}
 .app,.shell,.main,.sec,#sec-libri,#book{min-height:0!important;margin-top:0!important;margin-bottom:0!important;padding-top:0!important;padding-bottom:0!important}
 .main>*:not(#sec-libri),.main::after,.main::before{display:none!important}
 #book a{color:inherit;text-decoration:none}
}
"""

JS = r"""
(()=>{
const GC=['#8b1a1a','#1d2f6f','#1f5e3a','#6b3d12','#5a2a6e','#245f6b','#7a6a12','#7a1f4b','#333'];
let BL=null,CUR=null,CACHE={};
const E=s=>String(s??'').replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
const MHU=id=>CFG.sito_myheritage?'https://www.myheritage.it/profile-'+CFG.sito_myheritage+'-'+id+'/x':'#';
const mhid=i=>{const m=/@I(\d+)@/.exec(i||'');return m?String(1000000+ +m[1]):''};
function gcol(code){const L=String(code||'').replace(/\d+$/,'')||'A';const k='ABCDEFGHJKLMNOPQRSTUVWZ'.indexOf(L[0]);return GC[(k<0?8:k)%GC.length]}
function cd(code){if(!code)return'';return `<a class="cd" href="#tav-${E(code.replace(/ /g,'_'))}" data-tav="${E(code)}" style="color:${gcol(code)}">${E(code.replace(' ',' '))}</a>`}
function dt(p,pl){if(!p)return'';if(p.viv)return p.b?'n. '+p.b+(pl&&p.bp?' '+p.bp:''):'';let s='';if(p.b)s+='n. '+p.b+(pl&&p.bp?' '+p.bp:'');if(p.d&&p.d!=='†')s+=(s?' – ':'')+'† '+p.d+(pl&&p.dp&&p.dp!==p.bp?' '+p.dp:'');else if(p.d==='†'&&s)s+=' †';return s}
async function getj(u){const r=await fetch(u,{credentials:'same-origin'});if(!r.ok)throw new Error('elParet: '+r.status);return r.json()}
let DIS=[];
const NONNI={4:'Nonno paterno',5:'Nonna paterna',6:'Nonno materno',7:'Nonna materna',0:'Altri'},una=(n,s,p)=>n+' '+(n===1?s:p);
const anniB=b=>b.da?(b.da+(b.a&&b.a!==b.da?'–'+b.a:'')):'',senza=b=>b.madri&&!(b.genitori||[]).length,IN_ORDINE=()=>DIS.map(x=>x.sid);
function strada(sid){const k=DIS.findIndex(x=>x.sid===sid),out=[];if(k<0)return out;for(let i=k,l=DIS[k].l+1;i>=0&&l>0;i--)if(DIS[i].l<l){l=DIS[i].l;out.unshift(DIS[i])}return out}   // i cognomi da attraversare per arrivarci
function elenco(apri){const p=document.getElementById('bkl'),c=document.querySelector('.lbk-scegli');p.hidden=!apri;if(c)c.setAttribute('aria-expanded',String(apri));if(apri){p.azzera();document.getElementById('lbk-q').focus({preventScroll:true});const on=p.querySelector('button.on');if(on)p.scrollTop=Math.max(0,on.offsetTop-p.clientHeight/2)}}
function lbkCur(b){const x=(BL||[]).find(y=>y.sid===CUR)||{};b=Object.assign({},x,b);const via=strada(CUR),q=via.length?via[0].q:0,e=document.getElementById('lbk-ora'),aperto=!document.getElementById('bkl').hidden;
 document.querySelectorAll('#bkl button').forEach(y=>{const on=y.dataset.bk===CUR;y.classList.toggle('on',on);y.setAttribute('aria-pressed',on)});e.dataset.q=q;
 e.innerHTML=`<button class="lbk-scegli" aria-expanded="${aperto}" aria-controls="bkl" title="Scegli un altro libro">${E(x.cognome)}<i></i></button><button class="lbk-via" data-va="-1" title="Libro precedente" aria-label="Libro precedente">‹</button><button class="lbk-via" data-va="1" title="Libro successivo" aria-label="Libro successivo">›</button>`
  +`<span class="lbk-dove">${q?`<b>${NONNI[q]}</b> ${via.length>1?' › '+via.slice(0,-1).map(v=>E((BL.find(y=>y.sid===v.sid)||{}).cognome)).join(' › '):''}<br>`:''}${senza(b)?'genitori ancora da trovare':[una(b.tavole,'famiglia','famiglie'),una(b.persone,'persona','persone'),anniB(b)].filter(Boolean).join(' · ')}</span>`}
window.libriInit=async function(){
 const bar=document.getElementById('bkl'),ora=document.getElementById('lbk-ora');ora.textContent='Caricamento…';
 if(!BL){try{const j=await getj('/goocr/claude/libro/dati.json');DIS=j.distinta||[];BL=j.libri.sort((a,b)=>(a.ord||0)-(b.ord||0))}catch(e){ora.textContent=e.message;return}}
 document.querySelector('#lbk-libri').textContent=BL.length;
 if(!BL.length){ora.textContent='Nessun libro: l\'albero è vuoto o manca la persona radice.';return}
 const perSid=Object.fromEntries(BL.map(b=>[b.sid,b]));
 const riga=x=>{const b=perSid[x.sid],manca=senza(b);
  const t=`${x.chi} ${b.cognome}`+(x.entra?`. Entra con ${x.entra}${x.con?', moglie di '+x.con:''}`:'')+(manca?'. Genitori ancora da trovare':'. '+[una(b.tavole,'famiglia','famiglie'),una(b.persone,'persona','persone'),una(b.antenati,'antenato diretto','antenati diretti'),anniB(b)].filter(Boolean).join(', '));
  return `<button data-bk="${E(b.sid)}" data-cerca="${E(b.cognome.toLowerCase())}" title="${E(t)}"><b>${E(b.cognome)}</b><i>${E(x.chi)}</i>${manca?'<em>da cercare</em>':`<small>${b.tavole}</small>`}</button>`};
 const livelli=(L,l)=>{let h='';for(let i=0;i<L.length;){let j=i+1;while(j<L.length&&L[j].l>l)j++;h+=`<li>${riga(L[i])}${j>i+1?livelli(L.slice(i+1,j),l+1):''}</li>`;i=j}return `<ul>${h}</ul>`};
 bar.innerHTML=`<div class="lbk-cerca"><svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="10.5" cy="10.5" r="6"/><path d="M15 15l5 5"/></svg><input type="search" id="lbk-q" placeholder="Cerca un cognome" aria-label="Cerca un cognome" autocomplete="off"><span>famiglie per libro</span></div>`
  +'<div class="lbk-fam">'+[4,5,6,7].map(q=>[q,DIS.filter(x=>x.q===q)]).filter(x=>x[1].length).map(([q,L])=>`<section class="lbk-nonno" data-q="${q}"><h3>${NONNI[q]}</h3>${livelli(L,0)}</section>`).join('')+'</div><p class="lbk-vuoto" hidden>Nessun libro con questo cognome.</p>';
 const num=document.getElementById('lbk-cont');num.hidden=false;bar.querySelector('.lbk-cerca').after(num);
 const cerca=document.getElementById('lbk-q'),voci=()=>[...bar.querySelectorAll('button')].filter(x=>x.offsetParent);
 const filtra=()=>{const t=cerca.value.trim().toLowerCase();bar.classList.toggle('cercando',!!t);let n=0;
  [...bar.querySelectorAll('li')].reverse().forEach(li=>{const b=li.querySelector('button'),si=b.dataset.cerca.includes(t);n+=si;b.classList.toggle('no',!si);li.hidden=!si&&!li.querySelector('li:not([hidden])')});   // dal fondo: chi contiene un risultato resta, attenuato
  bar.querySelectorAll('section').forEach(x=>x.hidden=!x.querySelector('li:not([hidden])'));bar.querySelector('.lbk-vuoto').hidden=n>0};
 cerca.addEventListener('input',filtra);
 bar.addEventListener('keydown',e=>{const L=voci().filter(x=>!x.classList.contains('no')),k=L.indexOf(document.activeElement);
  if(e.key==='Enter'&&e.target===cerca&&cerca.value.trim()&&L[0]){e.preventDefault();L[0].click()}
  else if(e.key==='ArrowDown'){e.preventDefault();(L[k+1]||L[0]||cerca).focus()}
  else if(e.key==='ArrowUp'){e.preventDefault();(k>0?L[k-1]:cerca).focus()}});
 bar.azzera=()=>{cerca.value='';filtra()};
 const q=new URLSearchParams(location.search).get('cognome');if(!CUR){CUR=(q&&BL.some(b=>b.sid===q))?q:BL[0].sid;lbkCur({});if(!q)elenco(true);render()}
};
async function load(sid){if(CACHE[sid])return CACHE[sid];const r=await getj('/goocr/claude/libro/'+encodeURIComponent(sid)+'.json');const m=r.libro;const T=m.tables;const fD=v=>typeof v!=='string'?v:v.replace(/\b(\d{1,2})\.(\d{1,2})\.(\d{3,4})\b/g,(_,g,mm,a)=>g.padStart(2,'0')+'/'+mm.padStart(2,'0')+'/'+a).replace(/\b(\d{1,2})\.(\d{4})\b/g,(_,mm,a)=>mm.padStart(2,'0')+'/'+a);
 const walk=o=>{if(Array.isArray(o))o.forEach(walk);else if(o&&typeof o==='object')for(const k in o){if((k==='b'||k==='d'||k==='m')&&typeof o[k]==='string')o[k]=fD(o[k]);else walk(o[k])}};walk(T);walk(m);
 window.FONTI_C=Object.assign(window.FONTI_C||{},r.fonti||{});
 return CACHE[sid]={...m,tables:T,intro:r.intro||'',ipotesi:r.ipotesi||[],registri:r.registri||[],copertura:r.copertura||[],revisioni:r.revisioni||[],luoghiE:r.luoghi_estesi||{},appErr:r.appendici_errore}}
""" + r"""
function mhOfG(p){return p&&(p.mh||(/^@I(\d+)@$/.exec(p.id||'')?'1'+/^@I(\d+)@$/.exec(p.id)[1]:''))}
const ALT_PAG=192;   // mm utili: A4 orizzontale meno i margini di 9 mm
function famTree(t,hd,pad,col){
 const hideV=document.getElementById('bkv').checked;
 const yr=x=>{const m=/(\d{4})/.exec(x||'');return m?m[1]:''};
 const anni=p=>{if(!p)return'';if(p.viv)return p.b?p.b+'–':'';const a=yr(p.b),d=p.d&&p.d!=='†'?yr(p.d):'';return a||d?(a||'?')+'–'+(d||(p.d==='†'?'†':'')):''};
 const kids=[];t.fam.forEach((f,fi)=>f.ch.forEach(k=>{if(!(hideV&&k.viv))kids.push({k,fi})}));
 const wives=t.fam.map(f=>f.w&&!(hideV&&f.w.viv)?f.w:null);
 const W=1000,per=Math.min(10,Math.max(kids.length,1)),gap=8,bw=Math.min(150,(W-gap*(per-1))/per),bh=36;
 const rows=Math.ceil(kids.length/per)||0;
 const PA=t.pa&&!(hideV&&t.pa.viv)?t.pa:null,MA=t.mo&&!(hideV&&t.mo.viv)?t.mo:null,gen=!!(pad||PA||MA),yP=4,yC=gen?60:4,yBar=yC+bh+14,yK=yBar+12,H=(kids.length?yK+rows*(bh+10):yC+bh+4);
 const fit=(s,w,fs)=>{const n=Math.floor(w/(fs*0.55));return s.length>n?s.slice(0,n-1)+'…':s};
 const box=(x,y,w,nome,sub,st,code)=>{const fs=w<90?9:11;const ap=code?`<a href="#tav-${E(code.replace(/ /g,'_'))}">`:'<g>',ch=code?'</a>':'</g>';return `${ap}<rect x="${x}" y="${y}" width="${w}" height="${bh}" rx="4" fill="#fff" stroke="${st||'#888'}" stroke-width="${st?1.6:1}"/><text x="${x+w/2}" y="${y+15}" text-anchor="middle" font-size="${fs}" font-weight="600">${E(fit(nome,w-6,fs))}</text><text x="${x+w/2}" y="${y+29}" text-anchor="middle" font-size="${fs-1}" fill="#555">${E(sub)}${code?`${sub?' · ':''}<tspan fill="${st}" font-weight="700">${E(code)}</tspan>`:''}</text>${ch}`};
 let g='';const cw=170,sg=34,LT=['I°','II°','III°','IV°','V°'];
 // ordine sulla riga: con due o più mogli la I° a sinistra del marito, le altre a destra
 const ord=wives.length>=2?['w0','h',...wives.slice(1).map((_,i)=>'w'+(i+1))]:['h',...wives.map((_,i)=>'w'+i)];
 const nC=ord.length,cx0=(W-(nC*cw+(nC-1)*sg))/2,X={};ord.forEach((k,i)=>X[k]=cx0+i*(cw+sg));
 const hx=X.h,hc=hx+cw/2,yM=yC+bh/2;
 const nome=p=>!p||((!p.n||p.n==='?')&&!p.cg)?'':(p.n+' '+(p.cg||'')).trim();   // ignoto: rettangolo vuoto
 if(gen){const xp=hc-sg/2-cw,xm=hc+sg/2,yg=yP+bh/2;
  g+=box(xp,yP,cw,PA?nome(PA):(pad?pad.n:''),PA?anni(PA):'',t.f?'#999':'',t.f)+box(xm,yP,cw,nome(MA),anni(MA),'','');
  g+=`<line x1="${xp+cw}" y1="${yg}" x2="${xm}" y2="${yg}" stroke="#444"/><line x1="${hc}" y1="${yg}" x2="${hc}" y2="${yC}" stroke="#444"/>`}
 g+=box(hx,yC,cw,hd.n,anni(hd),col,'');
 const mid=[];   // punto da cui scendono i figli di ogni matrimonio
 wives.forEach((w,i)=>{const x=X['w'+i];const sub=[wives.length>1?LT[i]:'',w?anni(w):''].filter(Boolean).join(' · ');
  g+=box(x,yC,cw,nome(w),sub,'','');
  if(Math.abs(x-hx)<=cw+sg+1){const x1=Math.min(x,hx)+cw,x2=Math.max(x,hx);g+=`<line x1="${x1}" y1="${yM}" x2="${x2}" y2="${yM}" stroke="#444"/>`;mid[i]=(x1+x2)/2}
  else{const yy=yC-7;g+=`<path d="M${hc+30} ${yC} V${yy} H${x+cw/2} V${yC}" fill="none" stroke="#444"/>`;mid[i]=x+cw/2}});
 if(!wives.length)mid[0]=hc;
 if(kids.length){
  for(let r=0;r<rows;r++){const sl=kids.slice(r*per,(r+1)*per);const tot=sl.length*bw+(sl.length-1)*gap,x0=(W-tot)/2,y=yK+r*(bh+10),yb=y-10;
   const grp={};sl.forEach(({fi},i)=>{(grp[fi]=grp[fi]||[]).push(x0+i*(bw+gap)+bw/2)});
   for(const fi in grp){const xs=grp[fi],m=mid[fi]??hc,dy=wives.length>1?(+fi)*4:0;
    g+=`<line x1="${Math.min(...xs,m)}" y1="${yb-dy}" x2="${Math.max(...xs,m)}" y2="${yb-dy}" stroke="#444"/>`;
    g+=`<line x1="${m}" y1="${r?yBar:yM+(mid[fi]===undefined?bh/2:0)}" x2="${m}" y2="${yb-dy}" stroke="#444"${r?' stroke-dasharray="2 2"':''}/>`;
    xs.forEach(x=>{g+=`<line x1="${x}" y1="${yb-dy}" x2="${x}" y2="${y}" stroke="#444"/>`})}
   sl.forEach(({k,fi},i)=>{const x=x0+i*(bw+gap);g+=box(x,y,bw,t.madre?nome(k):k.n,[wives.length>1?LT[fi]:'',anni(k)].filter(Boolean).join(' '),k.t?col:'',k.t||'')})}}
 return `<div class="ftree"><div class="ftl">Albero della famiglia</div><svg viewBox="0 0 ${W} ${H}" width="100%" style="max-height:${Math.round(H*0.9)}px" font-family="Georgia,serif">${g}</svg></div>`}
// ---- caricamento: avanzamento vero (atti scaricati su atti totali), con l'atto appena arrivato in primo piano
let GIRO=0,GUASTO='',PRONTO=false,REV=null;
const BOZZA='Bozza, non registrata',revt=()=>REV?`${REV.rev} del ${REV.data.slice(0,10)}`:BOZZA;   // REV: la revisione che sta uscendo
const IMG={};   // immagini già scaricate: restano per i ridisegni e per il file da scaricare
const Carica={
 apri(t,s){this.chiudi();const e=this.e=document.createElement('div');e.id='carica';
  e.innerHTML=`<div class="ca-t"><b></b><span></span></div><div class="ca-scena" hidden><div class="ca-img"><img alt=""><i></i></div><div class="ca-txt"><div class="ca-chi"></div><div class="ca-dati"></div><ol></ol></div></div><div class="ca-film" hidden><div></div></div><div class="ca-barra ind" role="progressbar" aria-label="Caricamento del libro"><i></i></div><div class="ca-n"></div>`;
  document.getElementById('book').before(e);this.fase(t,s)},
 q(x){return this.e.querySelector(x)},
 fase(t,s){if(!this.e)return;this.q('.ca-t b').textContent=t;this.q('.ca-t span').textContent=s||''},
 ind(){const b=this.q('.ca-barra');b.classList.add('ind');b.removeAttribute('aria-valuenow')},
 avanza(n,tot){const b=this.q('.ca-barra'),pc=Math.round(100*n/tot);b.classList.remove('ind');b.setAttribute('aria-valuenow',pc);b.firstElementChild.style.width=pc+'%';this.q('.ca-n').textContent=`${n} di ${tot} atti · ${pc}%`},
 atto(d,src){if(!this.e)return;this.q('.ca-scena').hidden=this.q('.ca-film').hidden=false;
  const f=this.q('.ca-film div'),m=document.createElement('img');m.src=src;m.alt='';f.prepend(m);while(f.children.length>14)f.lastChild.remove();
  this.ult=[d,src];if(!this.t){this.mostra();this.t=setInterval(()=>this.mostra(),1100)}},
 mostra(){if(!this.ult||!this.e)return;const [d,src]=this.ult;this.ult=null;
  const p=(d.persone||[]).find(x=>/^(Neonato|Defunto|Spos|Coniuge)/.test(x.ruolo))||(d.persone||[])[0];
  const i=this.q('.ca-img');i.querySelector('img').src=src;this.q('.ca-chi').textContent=p?p.n:d.tipo;
  this.q('.ca-dati').textContent=[d.tipo+(d.numero?' n. '+d.numero:''),d.data,d.comune].filter(Boolean).join(' · ');
  this.q('.ca-txt ol').innerHTML=(d.righe||[]).filter(Boolean).slice(0,11).map((x,k)=>`<li style="animation-delay:${k*30}ms">${E(x)}</li>`).join('');
  i.classList.remove('via');void i.offsetWidth;i.classList.add('via')},
 chiudi(){clearInterval(this.t);this.t=null;this.ult=null;if(this.e)this.e.remove();this.e=null}};
async function scaricaAtti(D,vivo){let n=0,k=0;const uno=async()=>{while(k<D.length&&vivo()){const d=D[k++];
  for(const u of [d.img,d.img,d.img_pagina]){if(!u||IMG[d.img])continue;try{const x=await fetch(u);if(x.ok&&/^image/.test(x.headers.get('content-type')||''))IMG[d.img]=URL.createObjectURL(await x.blob())}catch(e){}}
  if(!vivo())return;d.src=IMG[d.img]||'';d.rotta=!!d.img&&!d.src;Carica.avanza(++n,D.length);if(IMG[d.img])Carica.atto(d,d.src)}};
 await Promise.all([1,2,3,4].map(uno))}
let STAMPA_S='';
function stampaCss(S){STAMPA_S=S;let e=document.getElementById('libro-stampa');if(!e){e=document.createElement('style');e.id='libro-stampa';document.head.appendChild(e)}
 e.textContent=`@page{@top-center{content:"${S.replace(/["\\]/g,'')} · Libro di famiglia · ${revt()}";font:9px Georgia,serif;color:#555}}`}
// Divide il contenuto in pagine A4 vere, misurate a grandezza naturale: a schermo e in stampa le pagine sono le stesse.
function impagina(box){
 box.style.zoom=1;box.classList.add('misura');
 const r=document.createElement('div');r.style.cssText='height:100mm;width:1px;position:absolute;visibility:hidden';box.appendChild(r);const mm=r.getBoundingClientRect().height/100;r.remove();
 const H=ALT_PAG*mm-6;
 const su=pg=>pg.getBoundingClientRect().top+parseFloat(getComputedStyle(pg).paddingTop);
 const giu=(pg,el)=>el.getBoundingClientRect().bottom-su(pg);
 const usato=pg=>Math.max(0,...[...pg.children].map(x=>giu(pg,x)));
 const stringi=(pg,el,min)=>{for(let z=.97;z>=min;z-=.03){el.style.zoom=z.toFixed(2);if(usato(pg)<=H)return true}return false};
 const nuova=(pg)=>{const n=document.createElement('div');n.className='pg'+(pg.classList.contains('pgdoc')?' pgdoc':'');if(pg.style.cssText)n.style.cssText=pg.style.cssText;pg.after(n);return n};
 const spezza=(pg,c,n)=>{   // divide una tabella alla riga che non ci sta, ripetendo le intestazioni; false se non conviene
  const tb=c.matches('table')?c:c.querySelector(':scope>table');if(!tb||!tb.tBodies.length)return false;
  const R=[...tb.tBodies[0].rows],dst=tb.classList.contains('dst');const testa=!dst&&R[0]&&R[0].querySelector('th')?1:0;
  let k=R.findIndex(x=>giu(pg,x)>H);if(k<0)return false;
  while(k>testa&&R[k-1].classList.contains('let'))k--;
  if(k-testa<(c===pg.firstElementChild?1:2))return false;
  const p=n(),t2=tb.cloneNode(false);t2.removeAttribute('id');
  if(dst){tb.querySelectorAll(':scope>colgroup').forEach(x=>t2.appendChild(x.cloneNode(true)));
   const th=document.createElement('thead'),cod=tb.querySelector('.dcode');
   th.innerHTML=`<tr class="segue"><td colspan="9">${cod?E(cod.textContent.trim()):''} · segue</td></tr>`;const ult=tb.tHead&&[...tb.tHead.rows].pop();if(ult)th.appendChild(ult.cloneNode(true));t2.appendChild(th)}
  const b2=document.createElement('tbody');if(testa)b2.appendChild(R[0].cloneNode(true));R.slice(k).forEach(x=>b2.appendChild(x));t2.appendChild(b2);
  const h=pg.querySelector(':scope>h2');if(h&&!dst){const h2=h.cloneNode(true);if(!/\(segue\)/.test(h2.textContent))h2.insertAdjacentHTML('beforeend',' <small>(segue)</small>');p.appendChild(h2)}
  if(c!==tb){const w=c.cloneNode(false);w.removeAttribute('id');w.appendChild(t2);p.appendChild(w)}else p.appendChild(t2);
  return p};
 const scorri=pg=>{for(let giro=0;pg&&giro<400;giro++){
  if(usato(pg)<=H)return;
  const ch=[...pg.children];
  // di poco oltre la pagina: si rimpicciolisce appena, niente pagina con due righe
  if(!pg.classList.contains('pggrp')&&!pg.classList.contains('pgdoc')&&usato(pg)<=H*1.2){const w=document.createElement('div');w.append(...ch);pg.appendChild(w);if(stringi(pg,w,.84))return;pg.append(...w.childNodes);w.remove()}
  let i=ch.findIndex(x=>giu(pg,x)>H);const c=ch[i];let p=null;const crea=()=>p=nuova(pg);
  if(spezza(pg,c,crea)){ch.slice(i+1).forEach(x=>p.appendChild(x));pg=p;continue}
  while(i>0&&/^H[23]$/.test(ch[i-1].tagName))i--;
  if(i>0){p=nuova(pg);ch.slice(i).forEach(x=>p.appendChild(x));pg=p;continue}
  if(c.classList.contains('blocco')){const u=c.querySelector('ul');u.style.columns=2;
   if(usato(pg)>H&&!stringi(pg,c,.8)){   // albero grandissimo: righe piane con i rami disegnati, su più pagine a due colonne
    c.style.zoom=1;const rg=[];const giu2=(ul,pre)=>[...ul.children].forEach((li,k,L)=>{const ult=k===L.length-1,sub=li.querySelector(':scope>ul'),d=document.createElement('div'),top=ul===u;
     d.className='ttr';[...li.childNodes].forEach(x=>x!==sub&&d.appendChild(x.cloneNode(true)));d.insertAdjacentHTML('afterbegin',`<i>${top?'':pre+(ult?'└─':'├─')}</i>`);rg.push(d);if(sub)giu2(sub,top?'':pre+(ult?'  ':'│ '))});
    giu2(u,'');const tit=c.querySelector('h2'),cas=()=>{const w=document.createElement('div');w.className='ttp';return w};
    let w=cas();u.replaceWith(w);w.appendChild(rg[0]);const hr=rg[0].getBoundingClientRect().height,n=2*Math.floor((H-giu(pg,tit)-14)/hr);
    w.append(...rg.slice(1,n));let dopo=pg;for(let k=n;k<rg.length;k+=n){const q=nuova(dopo),t2=tit.cloneNode(true);t2.insertAdjacentHTML('beforeend',' <small>(segue)</small>');const w2=cas();w2.append(...rg.slice(k,k+n));q.append(t2,w2);dopo=q}
    const altri=ch.slice(1);if(altri.length){const q=nuova(dopo);altri.forEach(x=>q.appendChild(x));pg=q;continue}return}}
  if(usato(pg)>H)stringi(pg,c,.4);if(ch.length<2)return;
  const resto=ch.slice(1);if(usato(pg)<=H)return;p=nuova(pg);resto.forEach(x=>p.appendChild(x));pg=p}};
 // atti: due per pagina quando basta rimpicciolirli poco; quelli lunghissimi col testo in colonne sotto l'immagine
 const META=(H-5*mm)/2,entra=(x,h,min)=>{const alt=()=>x.getBoundingClientRect().height;for(let z=1;z>=min;z-=.03){x.style.zoom=z.toFixed(2);if(alt()<=h)return true}x.style.zoom=1;return false};
 box.querySelectorAll('.docx').forEach(x=>{if(entra(x,META,.72))return;x.classList.add('solo');if(!entra(x,H,.75)){x.classList.remove('solo');x.classList.add('lungo');entra(x,H,.6)}});
 box.querySelectorAll('.pgal .alt').forEach(x=>{const c=x.firstElementChild;for(let z=1;z>=.55&&c.getBoundingClientRect().height>x.getBoundingClientRect().height;z-=.03)c.style.zoom=z.toFixed(2)});   // si rimpicciolisce il testo, non la colonna
 [...box.children].filter(x=>x.matches('.pg:not(.cov):not(.pgal)')).forEach(scorri);
 box.classList.remove('misura');adatta()}
function adatta(){const box=document.getElementById('book'),pg=box&&box.querySelector('.pg');if(!pg)return;box.style.zoom=1;
 const cs=getComputedStyle(box),av=box.parentElement.clientWidth-parseFloat(cs.paddingLeft)-parseFloat(cs.paddingRight)-4;box.style.zoom=Math.min(1,av/pg.offsetWidth).toFixed(3)}
addEventListener('resize',adatta);
// testo libero in Markdown semplice (titoli, grassetto, corsivo, elenchi): prima si rende innocuo, poi si formatta
function md(t){const il=x=>E(x).replace(/\*\*(.+?)\*\*/g,'<b>$1</b>').replace(/(^|[^*])\*([^*]+)\*/g,'$1<i>$2</i>');
 return String(t||'').replace(/\r/g,'').split(/\n\s*\n/).map(b=>{const L=b.split('\n').filter(x=>x.trim());let o='',ul=[],pa=[];
  const chiudi=()=>{if(pa.length)o+=`<p>${pa.map(il).join(' ')}</p>`;if(ul.length)o+=`<ul>${ul.map(x=>`<li>${il(x)}</li>`).join('')}</ul>`;pa=[];ul=[]};
  for(const x of L){const t=/^(#{1,4})\s+(.*)/.exec(x),l=/^\s*[-*]\s+(.*)/.exec(x);if(t){chiudi();o+=t[1].length===1?`<h2>${il(t[2])}</h2>`:`<h3>${il(t[2])}</h3>`}else if(l){if(pa.length)chiudi();ul.push(l[1])}else if(ul.length)ul[ul.length-1]+=' '+x.trim();else pa.push(x.trim())}
  chiudi();return o}).join('')}
// grado di prova del legame coi genitori: [documentato|dedotto|ipotesi, spiegazione]; niente segno = non ancora valutato
const LEG={documentato:['doc','documentato'],dedotto:['ded','indiretto'],ipotesi:['ipo','ipotesi']};
const leg=l=>l&&LEG[l[0]]?`<span class="lg ${LEG[l[0]][0]}" title="legame coi genitori: ${LEG[l[0]][1]}${l[1]?' – '+E(l[1]):''}"></span>`:'';
const ahn=p=>p&&p.ahn?` <span class="ahn" title="numero Ahnentafel (Sosa-Stradonitz)">Sosa ${p.ahn}</span>`:'';
async function render(){const g=GIRO+1;try{await disegna()}catch(e){console.error(e);if(GIRO===g)fallito(e)}}
function fallito(e){Carica.chiudi();GUASTO='';document.getElementById('bks').innerHTML=`<div class="lbk-guasto" role="alert"><b>Il libro non si è caricato.</b> ${E(e.message||e)} <button type="button" id="bkr">Riprova</button></div>`}
async function disegna(){if(!BL||!CUR)return;
 const box=document.getElementById('book'),st=document.getElementById('bks');const giro=++GIRO,vivo=()=>giro===GIRO,sid=CUR;st.textContent='';box.innerHTML='';
 const cogn=((BL||[]).find(x=>x.sid===sid)||{}).cognome||'';Carica.apri('Libro '+cogn,'Leggo l\'albero e ricompongo le famiglie…');
 let b;try{b=await load(sid)}catch(e){if(vivo())fallito(e);return}
 if(!vivo())return;
 const AT=document.getElementById('bkat').checked;
 let DOCS=[],avviso='',guasto='';PRONTO=false;if(AT){Carica.fase('Libro '+cogn,'Cerco gli atti nei registri…');
  const u='/goocr/claude/libro/'+encodeURIComponent(sid)+'/documenti.json';let j=null;
  try{j=await getj(u)}catch(e){if(!vivo())return;await new Promise(x=>setTimeout(x,2500));if(!vivo())return;try{j=await getj(u)}catch(e2){guasto=`Gli atti non si sono caricati (${e2.message}): il libro qui sotto è senza l'appendice degli atti.`}}
  if(j){DOCS=(j.documenti||[]).sort((a,b)=>(a.tipo==='Allegato')-(b.tipo==='Allegato'));if((j.saltati||[]).length)guasto=`${j.saltati.length} atti su ${DOCS.length+j.saltati.length} non si sono caricati e mancano dall'appendice.`}
  if(!vivo())return;
  if(!DOCS.length&&!guasto)avviso='Nessun atto collegato alle persone di questo libro.';
  if(DOCS.length){Carica.fase('Libro '+cogn,'Apro i registri e ritaglio gli atti');Carica.avanza(0,DOCS.length);await scaricaAtti(DOCS,vivo);if(!vivo())return;const m=DOCS.filter(d=>d.rotta).length;if(m)guasto=(guasto?guasto+' ':'')+`Di ${m} atti non si è caricata l'immagine: c'è solo il testo.`}}
 Carica.fase('Libro '+cogn,'Impagino…');Carica.ind();await new Promise(x=>setTimeout(x,30));if(!vivo())return;
 const DN={};DOCS.forEach((d,i)=>DN[d.ev]=i+1);
 const hideV=document.getElementById('bkv').checked,pl=document.getElementById('bkpl').checked;
 const S=b.cognome,SU=S.toUpperCase(),oggi=new Date().toLocaleDateString('it-IT',{year:'numeric',month:'long'});
 const luoghi=(b.luoghi||[]).map(x=>x[0]).slice(0,4);
 if(hideV){const m=x=>({...x,da:x.da_d,a:x.a_d});b={...m(b),gruppi:(b.gruppi||[]).filter(g=>!g.root.viv).map(g=>({...m(g),stat:{...g.stat,nascite:(g.stat||{}).nascite_d,piu_numerosa:((g.stat||{}).piu_numerosa||{}).viv?null:(g.stat||{}).piu_numerosa}})),indice:(b.indice||[]).filter(x=>!x.v),nostra:(b.nostra||[]).filter(x=>!x.viv)}}
 // ipotesi scelte per il libro, numerate come stampate: da verificare, confermate, smentite
 const STI=[['aperta','Da verificare'],['confermata','Confermate'],['smentita','Smentite']],IPL=STI.flatMap(([k])=>b.ipotesi.filter(x=>x.stato===k&&!(hideV&&x.v))),IPO={};
 IPL.forEach((x,i)=>{x.num=i+1;x.persone.forEach(p=>(IPO[p.k]=IPO[p.k]||[]).push(x))});
 let h='';
 h+=`<div class="pg cov"><h1>${E(SU)}</h1><div class="s1">Libro di famiglia</div><div class="s2">${b.madri?'La famiglia di '+E(b.madri.join(' e '))+' '+E(S):'Le famiglie '+E(S)}${luoghi.length?' di '+E(luoghi.slice(0,3).join(', ')):''}<br>${b.da||''}${b.a?' – '+b.a:''}</div><div class="s3">${CFG.curatore?'a cura di '+E(CFG.curatore)+' · ':''}${E(oggi)}<br>dall'albero di famiglia in elParet<br><b class="revn">${revt()}</b></div></div>`;
 if(b.revisioni.length)h+=`<div class="pg"><h2>Indice delle revisioni</h2><p>Ogni volta che questo libro viene stampato o salvato prende un numero progressivo. Qui c'è la sua storia, dalla prima uscita. Gli atti sono quelli citati nelle famiglie.</p><table class="gt zb ix"><tr><th class="c">Rev.</th><th class="c">Data e ora</th><th>Uscita</th><th class="c">Persone</th><th class="c">Famiglie</th><th class="c">Atti</th><th>Rispetto alla precedente</th><th>Nota</th></tr>${b.revisioni.map(r=>`<tr><td class="c"><b>${E(r.rev)}</b></td><td class="c">${E(r.data)}</td><td>${E(r.uscita)}</td><td class="c">${r.persone}</td><td class="c">${r.famiglie}</td><td class="c">${r.atti}</td><td>${E(r.cambiato)}</td><td class="rvn" data-rvn="${r.id}" tabindex="0">${E(r.nota)}</td></tr>`).join('')}</table></div>`;
 const G=b.gruppi||[],LUO={},lu=x=>{LUO[x]=(LUO[x]||0)+1;return E(x)};   // luoghi davvero stampati: solo questi vanno in appendice
 if(b.intro)h+=`<div class="pg pgintro">${md(b.intro)}</div>`;
 if(b.madri){const MA=b.tables.map(t=>{const m=t.fam.map(f=>f.w).filter(w=>w&&!(hideV&&w.viv));return `<b>${E(t.h.n)} ${E(S)}</b>${m.length?', moglie di '+m.map(w=>{const l=(BL||[]).find(x=>x.cognome===w.cg&&!x.madri);return E(w.n+' '+(w.cg||''))+(l?` (vedi il libro <a href="?cognome=${E(l.sid)}">${E(l.cognome)}</a>)`:'')}).join(' e di '):''}`});
  h+=`<div class="pg"><h2>Introduzione</h2><p>Il cognome ${E(S)} è entrato nella nostra famiglia con ${MA.join('; ')}. ${b.genitori.length?'I suoi genitori nell\'albero sono '+b.genitori.map(E).join(' e ')+': il cognome è scritto in modo diverso, e potrebbe essere lo stesso. Con questa grafia':'Dei suoi genitori non sappiamo ancora niente: per questo'} il libro comincia da lei, con il marito e i figli, che portano il cognome del padre.</p><p>È alla generazione ${b.gen_radice} (0 = ${E(CFG.nome_radice||'la radice dell\'albero')}). ${b.genitori.length?'':'Quando si troveranno i suoi genitori, questo diventerà da solo un libro come gli altri, ordinato per linea paterna.'}</p><p>Le date indicate con «c.» sono stimate; «†» senza data indica una morte certa ma non datata.${hideV?' Per riservatezza, le persone viventi non compaiono.':''}</p></div>`}
 else h+=`<div class="pg"><h2>Introduzione</h2><p>Questo libro raccoglie i ${b.persone} ${E(S)} presenti nell'albero di famiglia, dal ${b.da||'?'} al ${b.a||'?'}, ordinati per linea paterna. ${b.antenati?`Del cognome ${E(S)} sono nostri antenati diretti ${b.antenati} persone; il più vicino a noi è alla generazione ${b.gen_radice} (0 = ${E(CFG.nome_radice||'la radice dell\'albero')}).`:''}</p><p>Ogni <b>famiglia</b> ha la sua pagina, intestata al capofamiglia: in alto il suo nome con le date, a destra il codice della famiglia. Sotto, per ogni matrimonio (I° letto, II° letto…), i figli numerati in ordine di nascita con le date, il coniuge e, per i maschi che hanno avuto figli, il rimando alla loro famiglia. Il codice è formato dalla lettera del <b>gruppo</b> e da un numero progressivo: A01, A02…</p><p>Un gruppo riunisce le famiglie che discendono da uno stesso capostipite documentato. Gruppi diversi possono essere parenti tra loro: semplicemente le fonti consultate finora non hanno ancora mostrato il collegamento. Le date indicate con «c.» sono stimate; «†» senza data indica una morte certa ma non datata.${hideV?' Per riservatezza, le persone viventi non compaiono.':''}</p>
 <table class="gt"><tr><th class="c">Gruppo</th><th>Capostipite</th>${G.some(g=>g.root.nick)?'<th>Detto</th>':''}<th class="c">Famiglie</th><th class="c">Persone</th><th>Periodo</th><th>Luoghi principali</th><th>Contrada</th><th>Nostra linea</th></tr>${G.map(g=>`<tr><td class="c"><a class="cd gl" href="#grp-${E(g.L)}" data-grp="${E(g.L)}" title="vai al gruppo ${E(g.L)}" style="color:${GC[('ABCDEFGHJKLMNOPQRSTUVWZ'.indexOf(g.L[0])+GC.length)%GC.length]}">${E(g.L)}</a></td><td>${E(g.root.n)} ${E(g.root.cg)}${g.root.b?' ('+E(g.root.b)+')':''}</td>${G.some(g=>g.root.nick)?`<td><i>${E(g.root.nick||'')}</i></td>`:''}<td class="c">${g.n}</td><td class="c">${g.persone??""}</td><td>${g.da||''}${g.a&&g.a!==g.da?'–'+g.a:''}</td><td>${E((g.luoghi||[]).join(', '))}</td><td>${g.contrada?(g.contrada_dedotta?'<i title="dedotta dagli atti di figli e discendenti, non del capostipite">'+E(g.contrada)+' (dedotta)</i>':E(g.contrada)):''}</td><td>${g.anc?'sì':''}</td></tr>`).join('')}</table>
 ${(b.soprannomi||[]).length?`<p>Soprannomi noti: ${E(b.soprannomi.join(', '))}.</p>`:''}
 <p class="ft">Fonte: albero di famiglia in elParet ${CFG.nome_albero_myheritage?'(importato da MyHeritage «'+E(CFG.nome_albero_myheritage)+'»'+(CFG.data_import?' il '+E(CFG.data_import):'')+')':''}, atti di stato civile e parrocchiali trascritti. I numeri di profilo MyHeritage compaiono solo a schermo.</p></div>`;
 h+=`<div class="pg"><h2>Come leggere le prove</h2><p>Un libro di famiglia vale quanto le sue fonti. Qui si distinguono tre cose: che cosa dice un atto, che cosa suggerisce un albero altrui, e quanto è sicuro il legame fra un figlio e i suoi genitori.</p>
 <table class="gt"><tr><th style="width:20%">Segno</th><th>Significato</th></tr>
 <tr><td><span class="lg doc"></span> documentato</td><td>Un atto scrive il legame: nomina il figlio insieme al padre, alla madre o a entrambi.</td></tr>
 <tr><td><span class="lg ded"></span> indiretto</td><td>Nessun atto lo scrive in modo diretto: si ricava mettendo insieme più atti. Il ragionamento è nelle note sotto la famiglia.</td></tr>
 <tr><td><span class="lg ipo"></span> ipotesi</td><td>Plausibile, non provato.</td></tr>
 <tr><td>nessun segno</td><td>Il legame viene dall'albero e non è ancora stato confrontato con un atto: non vuol dire che sia sbagliato, né che sia provato.</td></tr>
 <tr><td><span class="ek ea">Atto</span> <span class="ek ex">Registro</span></td><td><b>Atti</b>: documenti originali visti in immagine. <b>N</b> nascita o battesimo, <b>M</b> matrimonio, <b>D</b> morte. Prima quelli della persona, poi, col ruolo in corsivo, quelli in cui compare come padre, madre, padrino o testimone. «p» è il numero dell'immagine nel registro, «n» il numero dell'atto. «+ indice»: la stessa registrazione è anche nell'indice del registro. «Registro» è una pagina senza un atto singolo, per esempio di un registro di popolazione.</td></tr>
 <tr><td><span class="ek e-sm">MyHeritage</span> <span class="ek e-fs">FamilySearch</span> <span class="ek e-geni">Geni</span></td><td><b>Indizi</b>: alberi e raccolte compilati da altri. Servono a orientare la ricerca e da soli non provano nulla.</td></tr>
 <tr><td><span class="ahn">Sosa 12</span></td><td>Solo per gli antenati diretti di ${E(CFG.nome_radice||'chi ha compilato l\'albero')}: è la numerazione Ahnentafel o Sosa-Stradonitz. La persona di partenza è 1; il padre di una persona ha il doppio del suo numero, la madre il doppio più uno.</td></tr></table></div>`;
 const yr=x=>{const m=/(\d{4})/.exec(x||'');return m?m[1]:''};
 const span=p=>{if(!p)return'';if(p.viv)return yr(p.b)?yr(p.b)+'–':'';const a=yr(p.b),d=p.d&&p.d!=='†'?yr(p.d):'';if(!a&&!d)return'';return (a||'?')+'–'+(d||(p.d==='†'?'†':''))};
 const colL=L=>GC[('ABCDEFGHJKLMNOPQRSTUVWZ'.indexOf(L[0])+GC.length)%GC.length];
 if((b.nostra||[]).length&&document.getElementById('bknl').checked){h+=`<div class="pg"><h2>La nostra linea</h2><p>Dal più antico ${E(S)} nostro antenato fino a ${E(CFG.nome_radice||'noi')}. La colonna «Famiglia» rimanda alla sua pagina.</p><table class="gt zb"><tr><th class="c">Gen.</th><th class="c">N. Sosa</th><th>Persona</th><th class="c">Nato</th><th class="c">Famiglia</th></tr>`+b.nostra.map((x,k)=>`<tr><td class="c">${b.nostra.length-1-k}</td><td class="c">${x.ahn||''}</td><td>${x.sur?'<b>'+E(x.n)+' '+E(S)+'</b>':'<i>'+E(x.n)+'</i>'}</td><td class="c">${x.y||''}</td><td class="c">${x.c?cd(x.c):''}</td></tr>`).join('')+`</table><div style="text-align:center"><div class="stamp" style="color:${gcol(b.nostra[0].c)}">${E(S)}</div></div></div>`}
 const byG={};for(const t of b.tables){const L=t.c.replace(/\d+$/,'');(byG[L]=byG[L]||[]).push(t)}
 h+=`<div class="pg"><h2>Riepilogo delle famiglie</h2><table class="gt zb ix"><tr><th class="c">Famiglia</th><th>${b.madri?'Antenata':'Capofamiglia'}</th><th class="c">Anni</th><th>Coniuge</th><th class="c">Figli</th><th class="c">Figlio di</th></tr>`;
 for(const g of G){for(const t of (byG[g.L]||[])){const hd=t.h;if(hideV&&hd.viv)continue;const nk=t.fam.reduce((a,f)=>a+f.ch.length,0);const w=t.fam.map(f=>f.w?(f.w.viv&&hideV?'':E(f.w.n+' '+(f.w.cg||''))):'').filter(Boolean).join('; ');h+=`<tr><td class="c">${cd(t.c)}</td><td><b>${E(hd.n)}</b>${hd.occ?' <i>'+E(hd.occ)+'</i>':''}</td><td class="c">${span(hd)}</td><td>${w}</td><td class="c">${nk}</td><td class="c">${t.f?cd(t.f):''}</td></tr>`}}
 h+=`</table></div>`;
 for(const g of G){const T=byG[g.L]||[];if(!T.length)continue;const col=colL(g.L);
  const kids={};let root=null;for(const t of T){if(t.f&&T.some(x=>x.c===t.f))(kids[t.f]=kids[t.f]||[]).push(t);else if(!root)root=t}
  const roots=T.filter(t=>!(t.f&&T.some(x=>x.c===t.f)));
  const node=t=>(hideV&&t.h.viv)?'':`<li>${cd(t.c)}<span class="an">${E(t.h.n)}</span> <span style="font-size:10px">${span(t.h)}</span>${(kids[t.c]||[]).length?'<ul>'+kids[t.c].map(node).join('')+'</ul>':''}</li>`;
  const st=g.stat||{},pc=(x,n)=>n?Math.round(100*x/n)+'%':'–',num=(v,l,d)=>`<div class="gs-n"><b>${v??'–'}</b><span>${l}</span>${d?`<small>${d}</small>`:''}</div>`;
  const nmax=Math.max(1,...(st.nascite||[]).map(x=>x[1]));{const m=new Map(st.nascite||[]),k=[...m.keys()];st.nascite=k.length?Array.from({length:(Math.max(...k)-Math.min(...k))/25+1},(_,i)=>{const y=Math.min(...k)+25*i;return [y,m.get(y)||0]}):[]}
  h+=`<div class="${b.madri?'':'pg '}pggrp" id="grp-${E(g.L)}" style="--fc:${col}${b.madri?';display:none':''}"><div class="gsep"><div class="stamp" style="color:${col}">Gruppo ${E(g.L)}</div><p><b>${E(S)}</b> · discendenti di ${E(g.root.n)} ${E(S)}${g.root.nick?' detto <i>'+E(g.root.nick)+'</i>':''}${g.root.b?' (n. '+E(g.root.b)+')':''}${(g.luoghi||[]).length?' – '+E(g.luoghi.join(', ')):''}${g.contrada?' · contrada '+E(g.contrada)+(g.contrada_dedotta?' <i>(dedotta)</i>':''):''}</p></div>
  <div class="gs-grid">${num(g.persone,'persone',(st.sangue??'–')+' '+E(S)+' di nascita · '+(st.mogli??'–')+' mogli')}${num(T.length,'famiglie',(st.matrimoni??'–')+' matrimoni'+(st.seconde_nozze?' · '+st.seconde_nozze+' con seconde nozze':''))}${num(st.generazioni,'generazioni',g.da?(g.da+(g.a&&g.a!==g.da?'–'+g.a:'')):'')}${num(st.figli_media!=null?String(st.figli_media).replace('.',','):null,'figli per famiglia',st.piu_numerosa?'la più numerosa: '+cd(st.piu_numerosa.c)+' '+E(st.piu_numerosa.n)+', '+st.piu_numerosa.figli+' figli':'')}${num(st.maschi!=null?st.maschi+' / '+st.femmine:null,'maschi / femmine','')}${num(st.vita_media_adulti&&st.adulti_con_eta>=10?st.vita_media_adulti+' anni':null,'vita media',st.adulti_con_eta>=10?'di chi ha superato i 15 anni ('+st.adulti_con_eta+' casi)':'troppo pochi casi ('+(st.adulti_con_eta||0)+')')}${num(st.con_eta?(st.con_eta>=10?pc(st.morti_bambini,st.con_eta):st.morti_bambini):null,'morti prima dei 5 anni',st.con_eta?(st.con_eta>=10?st.morti_bambini+' ':'')+'su '+st.con_eta+' con date note':'')}${num(st.piu_longevo?st.piu_longevo.eta+' anni':null,'il più longevo',st.piu_longevo?E(st.piu_longevo.n)+' '+(st.piu_longevo.c?cd(st.piu_longevo.c)+' ':'')+st.piu_longevo.da+'–'+st.piu_longevo.a:'')}${num(st.antenati||0,'nostri antenati',g.anc?'la nostra linea passa di qui':'')}${num(st.con_atti??0,'con atti',(st.sangue>=10?pc(st.con_atti,st.sangue)+' dei '+st.sangue:'su '+st.sangue)+' di nascita'+(st.solo_indizi?' · altri '+st.solo_indizi+' con soli indizi':''))}${num(st.viventi??0,'viventi',hideV?'non compaiono nel libro':'')}</div>
  <div class="gs-row"><div class="gs-box"><h3>Nascite per quarto di secolo</h3><div class="gs-bars">${(st.nascite||[]).map(([y,n])=>`<div class="gs-bar" title="${y}–${y+24}: ${n}"><i style="height:${Math.round(100*n/nmax)}%;background:${col}"></i><b>${n}</b><span>${y}</span></div>`).join('')||'<span class="dpl">nessuna data</span>'}</div></div>
  <div class="gs-box"><h3>Nomi più usati</h3><p><b>Maschi:</b> ${E((st.nomi_m||[]).join(', ')||'–')}</p><p><b>Femmine:</b> ${E((st.nomi_f||[]).join(', ')||'–')}</p><h3>Mestieri</h3><p>${E((st.mestieri||[]).join(', ')||'non indicati')}</p></div></div>
  ${T.length>1?`<div class="blocco"><h2 style="font-size:14px;margin:8px 0 4px">Come si collegano le famiglie</h2><ul class="tt">${roots.map(node).join('')}</ul></div>`:''}`;
  const one1p=true;let firstT=true;
  for(const t of T){const hd=t.h;
   if(hideV&&hd.viv)continue;
   const one=t.fam.length===1;
   const sp1=one&&t.fam[0].w&&!(hideV&&t.fam[0].w.viv)?t.fam[0].w:null;
   const mhL=id=>id?`<a class="mh" href="${MHU(id)}" target="_blank" rel="noopener">${id}</a>`:'';
   const cel=(dd,pp)=>dd?E(dd)+(pl&&pp?`<br><span class="dpl">${lu(pp)}</span>`:''):'';
   const mhOf=p=>p&&(p.mh||(/^@I(\d+)@$/.exec(p.id||'')?'1'+/^@I(\d+)@$/.exec(p.id)[1]:(/^@P(\d+)@$/.exec(p.id||'')?'P'+/^@P(\d+)@$/.exec(p.id)[1]:'')));
   const TL={N:'Nascita',M:'Matrimonio',D:'Morte'};
   const KL={sm:'MyHeritage',fs:'FamilySearch',geni:'Geni',rec:'Record MH',disc:'Photo Discovery',src:'Fonte MH'};
   const ORD=x=>(x.r?10:0)+(x.k==='Registro'?5:'NMD'.indexOf(x.t)),bre=x=>E((x||'').replace(/^Lumezzane /,'').replace('S. Apollonio','S.Ap.').replace('Matrimoni','Matr.'));
   const prove=(p,tg,soli)=>((window.FONTI_C||{})[mhOf(p)]||[]).filter(x=>!soli||!x.r).sort((x,y)=>ORD(x)-ORD(y)||(x.anno||0)-(y.anno||0)).map(x=>`<${tg} class="fa${x.r?' alt':''}" title="${E(TL[x.t]||x.t||x.k)} – ${E(x.reg)}${x.nota?' – '+E(x.nota):''}${x.ep?' – elParet ev. '+x.ep:''} (${E(x.fonte||'')})"><span class="ek ${x.k?'ex':'ea'}">${x.k?E(x.k):(x.ep&&DN[x.ep]?`<a class="aref" href="#doc-${x.ep}" title="vedi l'atto in fondo al libro">Atto ${DN[x.ep]}</a>`:'Atto')}</span> ${x.t?`<b>${E(x.t)}</b> `:''}${x.u?`<a href="${E(x.u)}" target="_blank" rel="noopener">${bre(x.reg)}</a>`:bre(x.reg)}${x.pag?' p'+E(x.pag):''}${x.n?' n'+E(x.n):''}${x.ind?' + indice':''}${x.r?` <i>${E(x.r)}</i>`:''}${x.cz?` <i>(${x.cz==='ipotesi'?'ipotesi':'identità dedotta'})</i>`:''}</${tg}>`).join('');
   const indizi=(p,tg)=>((p&&p.ev)||[]).filter(x=>x.k!=='disc').map(x=>`<${tg} class="fa fi" title="Indizio, non prova – ${E(KL[x.k]||x.k)}: ${E(x.t)}"><span class="ek e-${E(x.k)}">${E(KL[x.k]||x.k)}</span> ${x.u?`<a href="${E(x.u)}" target="_blank" rel="noopener">`:''}${E((x.k==='fs'||x.k==='geni')?'albero (record su MH)':x.k==='sm'?((/\(([^()]+)\)\s*$/.exec(x.t||'')||[])[1]||(x.t||'').replace(/ Web Site/,'')):(x.t||''))}${x.u?'</a>':''}</${tg}>`).join('');
   const atti=p=>{if(p.viv)return'';const A=(window.FONTI_C||{})[mhOf(p)]||[],fuori=p.t&&p.t!==t.c?A.filter(x=>x.r).length:0,a=prove(p,'div',fuori>0)+(fuori?`<div class="fa alt">e altri ${fuori} atti: ${cd(p.t)}</div>`.replace('altri 1 atti','un altro atto'):''),i=indizi(p,'div');return a||i?a+(i?`<div class="sep-ind${a?' dopo':''}">Indizi</div>`+i:''):'<span class="dpl">—</span>'};
   const rinvio=(p,cgn)=>{const L=p&&!p.viv&&IPO[p.id];if(L)NOTE.push(['ipotesi',`<b>${E(p.n)}${cgn?' '+E(cgn):''}</b>: vedi ${L.map(x=>`<a class="aref" href="#ipo-${x.id}">ipotesi ${x.num}</a>${x.stato==='aperta'?'':' ('+x.stato+')'}`).join(', ')}.`])};
   const NOTE=[],nota=(p,cgn)=>{if(!p||p.viv)return;const altrove=p.t&&p.t!==t.c;const chi=`<b>${E(p.n)}${cgn?' '+E(cgn):''}</b>`;if(!altrove)rinvio(p,cgn);if(!altrove)for(const [k,x,v] of p.note||[])if(!(v&&hideV))NOTE.push([k,`${chi}${k==='ragionamento'?':':','} ${E(x)}${k==='conflitto'?'.':k==='ragionamento'?'':'.'}`]);
    if(p.leg&&p.leg[0]!=='documentato')NOTE.push(['legame',`${leg(p.leg)} ${chi}, legame ${LEG[p.leg[0]]?LEG[p.leg[0]][1]:''}: ${p.leg[1]?E(p.leg[1]).replace(/\.$/,''):'motivo non ancora scritto'}.`])};
   const spDates=x=>{if(x.viv)return x.b?`<br><span class="dpl">n. ${E(x.b)}</span>`:'';const a=[];if(x.b)a.push((x.viv?'n. ':'n. ')+x.b);if(!x.viv&&x.d&&x.d!=='†')a.push('† '+x.d);return a.length?`<br><span class="dpl">${E(a.join(' – '))}</span>`:''};
   const COLS=`<colgroup><col style="width:3.5%"><col style="width:15%"><col style="width:6.5%"><col style="width:10.5%"><col style="width:10.5%"><col style="width:18%"><col style="width:10%"><col style="width:21%"><col style="width:5%"></colgroup>`;
   h+=`</div><div class="pg">`;firstT=false;      // ogni famiglia su una pagina nuova, dopo quella del gruppo
   const pad=t.f&&!(hideV&&t.pa&&t.pa.viv)?t.line[t.line.length-2]:null;
   const dcel=(d,pp)=>d?(d==='†'?'†':E(d))+(pl&&pp?`<br><span class="dpl">${lu(pp)}</span>`:''):'';
   const rig=(ruolo,p,nome,mat,ult)=>`<tr><th>${ruolo}</th><td>${nome}</td><td class="c">${p?dcel(p.b,p.bp):''}</td><td class="c">${p&&!p.viv?dcel(p.d,p.d&&p.dp!==p.bp?p.dp:''):''}</td><td class="c">${mat||''}</td><td class="c">${ult||''}</td></tr>`;
   let hr=rig(t.madre?'Antenata':'Capofamiglia',hd,`<span class="gn">${E(hd.n)} ${E(S)}</span>${ahn(hd)}${hd.nick?` <i>detto ${E(hd.nick)}</i>`:''}${hd.occ||hd.dom?`<br><span class="dpl">${[hd.occ,hd.dom?'contrada '+hd.dom:''].filter(Boolean).map(E).join(' · ')}</span>`:''}`,'',mhL(hd.mh));
   t.fam.forEach((f,fi)=>{const w=f.w&&!(hideV&&f.w.viv)?f.w:null;const lab=(one?'':['I°','II°','III°','IV°','V°'][fi]+' ')+(t.madre?'Marito':'Moglie');
    hr+=rig(lab,w,w?`<b>${E(w.n)} ${E(w.cg||'')}</b>${ahn(w)}`:`<span class="dpl">${t.madre?'ignoto':'ignota'}</span>`,f.m&&!(hd.viv||(w&&w.viv))?E(f.m)+(pl&&f.mp?`<br><span class="dpl">${lu(f.mp)}</span>`:''):'',w?mhL(mhOf(w)):'')});
   if(pad)hr+=rig('Padre',null,`${leg(t.leg)} ${E(pad.n)} ${E(S)}`,'',`fam. ${cd(t.f)}`);
   {const a=hd.viv?'':prove(hd,'span'),i=hd.viv?'':indizi(hd,'span');if(a)hr+=`<tr><th>Atti</th><td colspan="5" class="dat">${a}</td></tr>`;if(i)hr+=`<tr><th>Indizi</th><td colspan="5" class="dat">${i}</td></tr>`;nota(hd);t.fam.forEach(f=>{if(f.w&&!(hideV&&f.w.viv))nota(f.w,f.w.cg)})}
   h+=`<div class="tv3" style="--fc:${col}" id="tav-${E(t.c.replace(/ /g,'_'))}"><table class="dst">${COLS}<thead><tr class="dh"><td colspan="9"><div class="dhw"><a class="dcode" href="#tav-${E(t.c.replace(/ /g,'_'))}" style="color:${col};border-color:${col}">${E(t.c)}</a><table class="dht"><colgroup><col style="width:11%"><col style="width:31%"><col style="width:17%"><col style="width:17%"><col style="width:16%"><col style="width:8%"></colgroup><tr class="dhh"><th></th><th>Nome</th><th class="c">Nascita</th><th class="c">Morte</th><th class="c">Matrimonio</th><th class="c">Fam. / MH</th></tr>${hr}</table></div>${famTree(t,hd,pad,col)}`;
   h+=`</td></tr><tr><th class="c">N°</th><th>Figlio/a</th><th class="c">MH</th><th class="c">Nascita</th><th class="c">Morte</th><th>Coniuge</th><th class="c">Matrimonio</th><th>Atti e indizi</th><th class="c">Fam.</th></tr></thead><tbody>`;
   let nn=0;
   t.fam.forEach((f,fi)=>{const kids2=f.ch.filter(k=>!(hideV&&k.viv));
    if(!one){const w=f.w&&!(hideV&&f.w.viv)?`sp. <b>${E(f.w.n)} ${E(f.w.cg||'')}</b>${dt(f.w,pl)?' ('+E(dt(f.w,pl))+')':''}`:t.madre?'sp. ignoto':'sp. ignota';h+=`<tr class="let"><td colspan="9">${['I°','II°','III°','IV°','V°'][fi]||(fi+1)+'°'} letto – ${w}${f.m?' · matr. '+E(f.m):''}</td></tr>`}
    if(!kids2.length){h+=`<tr><td></td><td colspan="8" class="nk">nessun figlio noto</td></tr>`;return}
    for(const k of kids2){nn++;nota(k);const SP=(k.sp||[]).filter(x=>!(hideV&&x.viv));if(!k.t)SP.forEach(x=>rinvio(x,x.cg));
     const sps=SP.map(x=>`${E(x.n)} ${E(x.cg||'')}${spDates(x)}`).join('<hr class="sps">');
     const mrs=SP.map(x=>x.m&&!(x.viv||k.viv)?E(x.m)+(pl&&x.mp?`<br><span class="dpl">${lu(x.mp)}</span>`:''):'&nbsp;').join('<hr class="sps">');
     h+=`<tr${k.t?' class="hast"':''}><td class="c">${nn}</td><td>${leg(k.leg)} <b>${E(k.n)}${t.madre?' '+E(k.cg||''):''}</b>${ahn(k)}${k.occ?` <i>(${E(k.occ)})</i>`:''}</td><td class="c">${mhL(mhOf(k))}</td><td class="c">${cel(k.b,k.bp)}</td><td class="c">${k.viv?'':cel(k.d,k.d&&k.dp!==k.bp?k.dp:'')}</td><td>${sps}</td><td class="c">${mrs}</td><td class="fat">${atti(k)}</td><td class="c">${k.t?cd(k.t):''}</td></tr>`}
   });
   h+=`</tbody></table></div>`;
   if(NOTE.length){const sez=(k,t)=>{const L=NOTE.filter(x=>x[0]===k);return L.length?`<p><i>${t}</i> ${L.map(x=>x[1]).join(' ')}</p>`:''};
    h+=`<div class="fnote" style="--fc:${col}"><b class="fnt">Note alla famiglia ${E(t.c)}</b>${sez('legame','Legami ricostruiti.')}${sez('ipotesi','Ipotesi.')}${sez('ragionamento','Ragionamenti.')}${sez('conflitto','Date in disaccordo (nel libro resta quella dell\'albero; può essere sbagliato l\'albero o la lettura dell\'atto).')}${sez('stima','Date stimate.')}</div>`}}
  h+=`</div>`}
 const iso=(b.isolati||[]).filter(p=>!(hideV&&p.viv));
 if(iso.length)h+=`<div class="pg"><h2>Altri ${E(S)} non ancora collegati</h2><p>Persone col cognome ${E(S)} presenti nell'albero ma non inserite in nessuna famiglia (di solito donne entrate per matrimonio, o persone isolate in attesa di collegamento).</p><table class="gt zb ix"><tr><th>Nome</th><th class="c">Nascita</th><th class="c">Morte</th><th class="mh">MyHeritage</th></tr>${iso.map(p=>`<tr><td><b>${E(p.n)}</b> ${E(S)}</td><td class="c">${E(p.b||'')}</td><td class="c">${p.viv?'':(p.d&&p.d!=='†'?E(p.d):(p.d||''))}</td><td class="mh">${mhid(p.id)?`<a href="${MHU(mhid(p.id))}" target="_blank" rel="noopener">${mhid(p.id)}</a>`:''}</td></tr>`).join('')}</table></div>`;
 if(IPL.length){const par=x=>E(x||'').replace(/\n+/g,'<br>')||'<span class="dpl">—</span>';
  h+=`<div class="pg"><h2>Ipotesi da verificare</h2><p>Quello che pensiamo ma non abbiamo ancora provato, con gli indizi, i dubbi e il documento che deciderebbe. Un'ipotesi non cambia le famiglie del libro: lì c'è solo il rimando «vedi ipotesi». Quelle confermate e quelle smentite restano qui, perché nessuno rifaccia la stessa strada.</p>${STI.map(([k,t])=>{const L=IPL.filter(x=>x.stato===k);return L.length?`<h3 class="hstati">${t}</h3><table class="gt zb ix tipo"><tr><th class="c" style="width:7%">N.</th><th style="width:30%">Ipotesi</th><th style="width:25%">A favore</th><th style="width:14%">Cosa non torna</th><th style="width:12%">Documento che decide</th><th style="width:12%">Fonti</th></tr>${L.map(x=>`<tr id="ipo-${x.id}"><td class="c"><b>${x.num}</b>${x.forza?`<br><span class="dpl">${E(x.forza)}</span>`:''}</td><td>${E(x.testo)}<br><span class="dpl">${x.persone.map(p=>E(p.n)+(p.y?' ('+p.y+')':'')+(p.c?' '+cd(p.c):p.lib?' – '+E(p.lib):'')).join(' · ')}</span></td><td>${par(x.motivo)}</td><td>${par(x.contro)}</td><td>${par(x.decide)}</td><td>${x.fonti.map(E).join('<br>')}</td></tr>`).join('')}</table>`:''}).join('')}</div>`}
 if(b.appErr)guasto=(guasto?guasto+' ':'')+'Le appendici sui registri non si sono calcolate.';
 if(b.registri.length)h+=`<div class="pg"><h2>Registri citati</h2><p>La citazione completa dei registri da cui vengono gli atti di questo libro, per ritrovarli anche senza elParet. «p.» è il numero dell'immagine nel registro, «n.» il numero dell'atto, «doc» il numero del registro in elParet, usato anche nelle note.${b.registri.some(r=>r.catalogo)?' Con l\'asterisco: segnatura e indirizzo ricavati dal catalogo del portale per comune, tipo e anno, non salvati al momento dell\'acquisizione.':''}</p><table class="gt zb ix"><tr><th style="width:57%">Registro</th><th>Dove è citato</th></tr>${b.registri.map(r=>`<tr><td><span class="dpl">doc ${r.doc}</span> · ${[r.archivio,r.fondo&&r.archivio!==r.fondo?r.fondo:'',r.comune,'<b>'+E(r.tipo+' '+r.anni)+'</b>'].filter(Boolean).map((x,i,L)=>i===L.length-1?x:E(x)).join(', ')}${r.segnatura?', segnatura '+E(r.segnatura)+(r.catalogo?'*':''):''}. ${r.link?`Immagine digitale, Portale Antenati, <a href="${E(r.link)}" target="_blank" rel="noopener">${E(r.link.replace(/^https?:\/\/[^/]+\//,''))}</a>${r.catalogo?'*':''}`:r.fonte?'Riproduzione: '+E(r.fonte.toLowerCase()):'Immagine digitale; indirizzo non registrato'}, acquisita in elParet il ${E(r.acquisito)}.</td><td>${E(r.voci.filter(Boolean).join('; '))}</td></tr>`).join('')}</table></div>`;
 if(b.copertura.length)h+=`<div class="pg"><h2>Dove si è cercato</h2><p>I registri presenti in elParet per i comuni citati in questo libro. Serve a distinguere «non c'era» da «non abbiamo ancora guardato»: un anno che manca non è stato esaminato, e può esistere altrove. «Letti» sono i registri con almeno un atto o una voce d'indice in archivio; la lettura può essere parziale. I comuni senza nessun atto citato qui non compaiono.</p><table class="gt zb ix"><tr><th>Comune</th><th>Tipo</th><th>Anni presenti</th><th>Anni mancanti nel mezzo</th><th class="c">Registri</th><th class="c">Letti</th></tr>${b.copertura.map((r,i,L)=>`<tr><td>${i&&L[i-1].comune===r.comune?'':'<b>'+E(r.comune)+'</b>'}</td><td>${E(r.tipo)}</td><td>${E(r.anni)}</td><td>${E(r.mancano||'nessuno')}</td><td class="c">${r.registri}</td><td class="c">${r.letti}</td></tr>`).join('')}</table></div>`;
 {const L=Object.keys(LUO).sort((x,y)=>x.localeCompare(y,'it')),per=x=>x.da&&x.a?(x.da===x.a?x.da:x.da+'–'+x.a):x.da?'dal '+x.da:x.a?'fino al '+x.a:'';
 if(L.length)h+=`<div class="pg"><h2>Luoghi</h2><p>Nelle tabelle i luoghi sono in forma breve. Qui c'è la forma estesa di oggi (località, comune, provincia, regione, Stato) e i nomi che il luogo ha avuto, con il periodo. Se la fonte sono i registri, gli anni dicono dove abbiamo trovato quel nome, non quando è nato o finito.</p><table class="gt ix tluo"><tr><th style="width:19%">Nelle tabelle</th><th style="width:33%">Forma estesa di oggi</th><th class="c" style="width:10%">Periodo</th><th>Nome nel periodo</th><th style="width:9%">Fonte</th><th class="c" style="width:5%">Volte</th></tr>${L.map(x=>{const v=b.luoghiE[x]||{},P=v.periodi||[],q=P.length?P:[{}];return q.map((y,i)=>`<tr${i?'':' class="cap"'}><td>${i?'':'<b>'+E(x)+'</b>'}</td><td>${i?'':(v.estesa?E(v.estesa):'<span class="dpl">da precisare</span>')+(v.nota?'<br><span class="dpl">'+E(v.nota)+'</span>':'')}</td><td class="c">${per(y)}</td><td>${E(y.nome||'')}</td><td>${E(y.fonte||'')}</td><td class="c">${i?'':LUO[x]}</td></tr>`).join('')}).join('')}</table>${L.some(x=>/, (Brescia|Bergamo), Lombardia/.test((b.luoghiE[x]||{}).estesa||''))?`<h3 class="hstati">A quale Stato appartenevano il Bresciano e la Bergamasca</h3><table class="gt zb ix"><tr><th class="c" style="width:19%">Periodo</th><th>Stato</th></tr>${[['fino al 1797','Repubblica di Venezia'],['1797–1805','Repubblica Cisalpina, dal 1802 Repubblica Italiana'],['1805–1814',"Regno d'Italia napoleonico: è il periodo dello stato civile dal 1806"],['1815–1859','Regno Lombardo-Veneto, sotto l\'Austria'],['1859–1861','Regno di Sardegna'],['1861–1946',"Regno d'Italia"],['dal 1946','Repubblica Italiana']].map(r=>`<tr><td class="c">${r[0]}</td><td>${E(r[1])}</td></tr>`).join('')}</table>`:''}</div>`}
 const idx=(b.indice||[]);const half=Math.ceil(idx.length/2);
 const ir=x=>x?`<td>${E(x.n)}${x.k==='capo'?'':' <i style="font-size:9px">(figlio/a)</i>'}</td><td class="c">${x.y||''}</td><td class="c">${cd(x.c)}</td>`:'<td></td><td></td><td></td>';
 h+=`<div class="pg"><h2>Indice dei nomi</h2><table class="gt zb ix"><tr><th>Nome</th><th class="c">Anno</th><th class="c">Fam.</th><th style="border-left:1px solid #bbb">Nome</th><th class="c">Anno</th><th class="c">Fam.</th></tr>`;
 for(let i=0;i<half;i++){h+=`<tr>${ir(idx[i])}${ir(idx[i+half]).replace('<td','<td style="border-left:1px solid #bbb"')}</tr>`}
 h+=`</table></div>`;
 if(DOCS.length){
  const who={};for(const t of b.tables){const add=(p,c)=>{const m=p&&mhOfG(p);if(m&&!who[m])who[m]={n:(p.n||'')+' '+(p.cg||S),c,viv:p.viv}};add(t.h,t.c);t.fam.forEach(f=>{add(f.w,t.c);f.ch.forEach(k=>add(k,k.t||t.c))})}
  const vis=DOCS.filter(d=>!d.mh.every(m=>who[m]&&who[m].viv));   // atti di soli viventi: mai nel libro
  h+=`<div class="pg"><h2>Atti</h2><p>Gli atti di stato civile e parrocchiali citati nelle famiglie, nell'ordine degli anni. Per ognuno: il ritaglio dell'atto dalla pagina del registro e il testo letto riga per riga${vis.some(d=>!d.verificato)?' (letture automatiche non ancora verificate a mano: possono contenere errori)':''}. Nelle famiglie il rimando è «Atto N».</p><table class="gt zb ix"><tr><th class="c">N.</th><th>Atto</th><th class="c">Data</th><th>Riguarda</th><th>Registro</th></tr>${vis.map(d=>`<tr><td class="c"><a href="#doc-${d.ev}">${DN[d.ev]}</a></td><td>${E(d.tipo)}${d.numero?' n. '+d.numero:''}</td><td class="c">${E(d.data||'')}</td><td>${d.mh.map(m=>who[m]?E(who[m].n)+' '+cd(who[m].c):'').filter(Boolean).join(', ')}</td><td>${E(d.registro)}${d.pagina?", pag. "+d.pagina:""}</td></tr>`).join('')}</table></div>`;
  const AL=vis.filter(d=>d.tipo==='Allegato'),AT2=vis.filter(d=>d.tipo!=='Allegato');
  if(AT2.length){h+=`<div class="pg pgdoc">`;
   for(const d of AT2){const rg=d.mh.map(m=>who[m]?E(who[m].n)+' '+cd(who[m].c):'').filter(Boolean).join(', ');
    h+=`<div class="docx" id="doc-${d.ev}"><div class="doch"><span class="docn">Atto ${DN[d.ev]}</span> <b>${E(d.tipo)}${d.numero?' n. '+d.numero:''}</b> · ${E(d.data||'')} · ${E(d.comune||'')} · <span class="dpl">${E(d.registro)}${d.pagina?', pag. '+d.pagina:''}${d.indice?' (voce d\'indice)':''}</span>${rg?' · riguarda '+rg:''}${d.verificato?' · <i>verificato</i>':''}</div>
    <div class="docb"><div class="doci${d.src?'':' senza'}">${d.src?`<img src="${E(d.src)}" alt="atto">`:`<span>${d.img?'Immagine non caricata':'Pagina del registro non indicata: nessuna immagine'}</span>`}</div><div class="doct"><ol class="docr">${d.righe.filter(Boolean).map(r=>`<li>${E(r)}</li>`).join('')||'<li class="dpl">testo non disponibile</li>'}</ol>
    <table class="docp">${d.persone.map(p=>`<tr><th>${E(p.ruolo)}</th><td>${E(p.n)}${p.eta?', '+E(p.eta):''}${p.occ?', '+E(p.occ):''}${p.dom?' <span class="dpl">'+E(p.dom)+'</span>':''}</td></tr>`).join('')}</table></div></div></div>`}
   h+=`</div>`}
  // allegati di matrimonio: una pagina ciascuno, il foglio intero a tutta altezza e accanto la lettura
  AL.forEach((d,k)=>{const rg=d.mh.map(m=>who[m]?E(who[m].n)+' '+cd(who[m].c):'').filter(Boolean).join(', ');
   h+=`<div class="pg pgal" id="doc-${d.ev}"><div class="alf${d.src?'':' senza'}">${d.src?`<img src="${E(d.src)}" alt="allegato ${DN[d.ev]}">`:`<span>${d.img?'Immagine non caricata':'Pagina del registro non indicata: nessuna immagine'}</span>`}</div>
   <div class="alt"><div class="alin">${k?'':`<h2>Allegati di matrimonio</h2><p class="alint">I documenti che gli sposi portavano in Comune per sposarsi: fedi di battesimo e di morte, consensi, certificati. Ogni foglio è riprodotto intero${AL.some(d=>!d.verificato)?'; la lettura è automatica e non ancora verificata a mano, può contenere errori':''}.</p>`}
   <div class="doch"><span class="docn">Atto ${DN[d.ev]}</span> <b>Allegato</b> · ${E(d.data||'')} · ${E(d.comune||'')}</div><div class="dpl alr">${E(d.registro)}${d.pagina?', pag. '+d.pagina:''}${d.verificato?' · <i>verificato</i>':''}</div>${rg?`<div class="alr">Riguarda ${rg}</div>`:''}
   <ol class="docr">${d.righe.filter(Boolean).map(r=>`<li>${E(r)}</li>`).join('')||'<li class="dpl">testo non disponibile</li>'}</ol>
   <table class="docp">${d.persone.map(p=>`<tr><th>${E(p.ruolo)}</th><td>${E(p.n)}${p.eta?', '+E(p.eta):''}${p.occ?', '+E(p.occ):''}${p.dom?' <span class="dpl">'+E(p.dom)+'</span>':''}</td></tr>`).join('')}</table></div></div></div>`})}
 box.innerHTML=h;stampaCss(S);Carica.e.style.display='none';impagina(box);{const P=box.querySelectorAll(':scope>.pg');P.forEach((x,i)=>x.insertAdjacentHTML('beforeend',`<div class="pgn">Pag. ${i+1} di ${P.length}</div>`))}Carica.chiudi();GUASTO=guasto;PRONTO=true;if(guasto)st.innerHTML=`<div class="lbk-guasto" role="alert"><b>Libro incompleto.</b> ${E(guasto)} <button type="button" id="bkr">Riprova</button></div>`;else st.textContent=avviso;lbkCur(b);
}
// ---- PDF navigabile: le pagine già impaginate, con una barra di collegamenti in alto e i segnalibri; lo stampa il servizio «pdf»
const PDFCSS=`@page{size:A4 landscape;margin:0;@top-center{content:none}@bottom-center{content:none}}
html,body{margin:0!important;background:#fff!important}#book{padding:0!important;zoom:1!important}#book .mh,#book .pgn{display:none!important}
#book .pg{width:297mm;height:210mm;min-height:0;margin:0;padding:9mm 8mm;overflow:hidden;box-shadow:none;border-radius:0;position:relative;box-sizing:border-box}
#book .pg.cov{width:281mm;height:191mm;margin:9mm 8mm 10mm;padding:0}
#book .pdt{position:absolute;top:3mm;left:8mm;right:8mm;display:flex;justify-content:space-between;font:9px Georgia,serif;color:#555}
#book .pdt nav{display:flex;gap:4mm}#book .pdt a{color:#1d4f8f!important;text-decoration:underline!important}
#book .pdp{position:absolute;bottom:3mm;left:0;right:0;text-align:center;font:9px Georgia,serif;color:#555}`;
async function riduci(src){   // immagine dell'atto a misura di stampa: il file resta maneggevole
 const im=new Image();im.src=src;await im.decode();const k=Math.min(1,1400/Math.max(im.naturalWidth,im.naturalHeight)),c=document.createElement('canvas');
 c.width=Math.round(im.naturalWidth*k);c.height=Math.round(im.naturalHeight*k);c.getContext('2d').drawImage(im,0,0,c.width,c.height);return c.toDataURL("image/jpeg",.7)}
// La nota di una revisione si corregge dall'indice: la pagina resta ferma, cambia solo la cella
async function cambiaNota(td){const sid=CUR,L=((CACHE[sid]||{}).revisioni)||[],r=L.find(x=>String(x.id)===td.dataset.rvn);if(!r)return;
 const n=await notaRevisione(r.id,`${BL.find(x=>x.sid===sid).cognome} ${r.rev}: nota`,r.nota);if(n===null)return;r.nota=n;td.textContent=n}
document.addEventListener('click',e=>{const td=e.target.closest('#sec-libri .rvn');if(td)cambiaNota(td)});
document.addEventListener('keydown',e=>{if(e.key==='Enter'&&e.target.matches&&e.target.matches('#sec-libri .rvn')){e.preventDefault();cambiaNota(e.target)}});
// Un'uscita del libro: prima si registra la revisione, poi si ricompone il libro col suo numero e si stampa o si salva
async function esci(uscita){
 const sid=CUR,S=BL.find(x=>x.sid===sid).cognome,st=document.getElementById('bks'),BT=['bkp','bkd','bkpdf'].map(x=>document.getElementById(x));
 const n=(CACHE[sid].revisioni.length+1+'').padStart(4,'0');
 const nota=prompt(`Libro ${S}: registro la revisione REV${n}.\nNota facoltativa (cosa è cambiato, per chi è):`,'');if(nota===null)return;
 BT.forEach(x=>x.disabled=true);
 try{
  const on=x=>document.getElementById(x).checked;
  const r=await fetch('/goocr/claude/libro/'+encodeURIComponent(sid)+'/revisione',{method:'POST',credentials:'same-origin',headers:{'Content-Type':'application/json','X-CSRFToken':ELP.csrf()},
   body:JSON.stringify({uscita,nota,opzioni:{viventi_nascosti:on('bkv'),luoghi:on('bkpl'),atti:on('bkat'),nostra_linea:on('bknl')}})});
  if(!r.ok)throw new Error('revisione non registrata ('+r.status+')');
  const v=await r.json();delete CACHE[sid];REV=v;await render();      // dati riletti: gli stessi appena fotografati
  if(!PRONTO||CUR!==sid)throw new Error(`${v.rev} è registrata, ma il libro non si è ricomposto`);
  if(uscita==='stampa'){const t=document.title;document.title=v.nome;window.print();document.title=t}
  if(uscita==='html')await salvaHtml(v);
  const arch=creaPdf(v,uscita!=='pdf');REV=null;document.querySelectorAll('#book .revn').forEach(x=>x.textContent=BOZZA);stampaCss(STAMPA_S);await arch;
 }catch(x){console.error(x);st.innerHTML=`<div class="lbk-guasto" role="alert"><b>Uscita non completata.</b> ${E(x.message||x)}.</div>`}
 finally{REV=null;BT.forEach(x=>x.disabled=false)}}
async function salvaHtml(rev){document.getElementById('bks').textContent='Preparo il file…';const cp=document.getElementById('book').cloneNode(true);cp.style.zoom=1;
  for(const m of cp.querySelectorAll('.doci img')){try{const bl=await (await fetch(m.src)).blob();m.src=await new Promise((ok,no)=>{const f=new FileReader();f.onload=()=>ok(f.result);f.onerror=no;f.readAsDataURL(bl)})}catch(x){}}
  const css=(document.getElementById('libro-css').textContent+document.getElementById('libro-stampa').textContent).replace(/#sec-libri[^{]*\{[^}]*\}/g,'');const b=BL.find(x=>x.sid===CUR);const html=`<!DOCTYPE html><html lang="it"><head><meta charset="utf-8"><title>${E(rev.nome)}</title><style>${css} body{margin:0;background:#eee} @media print{body{background:#fff}}</style></head><body><div id="book">${cp.innerHTML}</div></body></html>`;const u=URL.createObjectURL(new Blob([html],{type:'text/html'}));const l=document.createElement('a');l.href=u;l.download=rev.nome+'.html';l.click();setTimeout(()=>URL.revokeObjectURL(u),5000);document.getElementById('bks').textContent='File salvato: aprilo nel browser e stampa (Ctrl+P, A4 orizzontale).'}
async function creaPdf(rev,soloArchivio){
 const st=document.getElementById('bks'),b=BL.find(x=>x.sid===CUR),S=b.cognome,giro=GIRO,RT=revt();
 try{
  st.textContent='PDF: preparo le pagine…';
  const cp=document.getElementById('book').cloneNode(true),P=[...cp.querySelectorAll(':scope>.pg')],SEG=[[0,'Copertina',0]],VAI=[];
  const im=[...cp.querySelectorAll('.doci img')];let n=0;
  for(const m of im){try{m.src=await riduci(m.src)}catch(x){m.replaceWith(Object.assign(document.createElement('span'),{textContent:'Immagine non caricata'}))}if(++n%10===0)st.textContent=`PDF: preparo le immagini, ${n} di ${im.length}…`}
  // i collegamenti esterni restano; quelli alle pagine di elParet funzionano solo su questo computer e diventano testo
  for(const a of cp.querySelectorAll('a[href]')){const h=a.getAttribute('href');if(h[0]==='#'){if(h.length<2||!cp.querySelector('#'+CSS.escape(h.slice(1))))a.removeAttribute('href');continue}
   const u=new URL(h,location.href);if(u.origin===location.origin||!/^https?:$/.test(u.protocol))a.removeAttribute('href')}
  const tx=x=>x.textContent.replace(/\s+/g,' ').trim(),sez=(p,i,t,breve)=>{SEG.push([0,t,i]);if(breve){if(!p.id)p.id='sez-'+i;VAI.push([breve,p.id])}};
  const BREVI={'Allegati di matrimonio':'Allegati','Introduzione':'Introduzione','La nostra linea':'La nostra linea','Riepilogo delle famiglie':'Famiglie','Indice dei nomi':'Nomi','Atti':'Atti','Ipotesi da verificare':'Ipotesi'};
  let gruppo=null;const GR=[];
  P.forEach((p,i)=>{if(i&&p.classList.contains('pggrp')&&p.id){const L=p.id.slice(4);gruppo=[`Gruppo ${L}`,p.id];SEG.push([0,`Gruppo ${L}`,i])}
   else if(i)for(const h of p.querySelectorAll('h2')){if(/\(segue\)\s*$/.test(tx(h))||h.closest('.blocco'))continue;gruppo=null;sez(p,i,tx(h),BREVI[tx(h)])}
   for(const t of p.querySelectorAll('.tv3[id]'))SEG.push([1,tx(t.querySelector('.dcode'))+' '+tx(t.querySelector('.gn')),i]);
   for(const d of p.querySelectorAll('.docx[id]')){gruppo=null;const D=d.querySelector('.doch');SEG.push([1,tx(D).split(' · ').slice(0,2).join(' · '),i])}
   GR[i]=gruppo});
  P.forEach((p,i)=>{if(!i)return;const v=VAI.slice();if(GR[i])v.splice(v.findIndex(x=>x[0]==='Famiglie')+1,0,GR[i]);
   p.insertAdjacentHTML('beforeend',`<div class="pdt"><span>${E(S)} · Libro di famiglia · ${E(RT)}</span><nav>${v.map(([t,id])=>`<a href="#${E(id)}">${E(t)}</a>`).join('')}</nav></div><div class="pdp">Pag. ${i+1} di ${P.length}</div>`)});
  const html=`<!DOCTYPE html><html lang="it"><head><meta charset="utf-8"><title>${E(S)}</title><style>${document.getElementById('libro-css').textContent}${PDFCSS}</style></head><body><div id="book">${cp.innerHTML}</div></body></html>`;
  const err=async r=>{let m='';try{m=(await r.json()).errore}catch(x){}throw new Error(m||(r.status===413?'il libro è troppo grande':'errore '+r.status))};
  st.textContent=`PDF: creo il file, ${P.length} pagine…`;
  let r=await fetch('/goocr/claude/libro/pdf',{method:'POST',credentials:'same-origin',headers:{'Content-Type':'application/json','X-CSRFToken':ELP.csrf()},body:JSON.stringify({html,titolo:rev.nome,segnalibri:SEG,pagine:P.length})});
  if(!r.ok)await err(r);const {id}=await r.json(),t0=Date.now();
  for(;;){await new Promise(x=>setTimeout(x,1500));r=await fetch('/goocr/claude/libro/pdf/'+id+'?revisione='+rev.id,{credentials:'same-origin'});if(r.status!==202)break;if(Date.now()-t0>9e5)throw new Error('ci mette troppo tempo');if(GIRO===giro)st.textContent=`PDF: creo il file, ${P.length} pagine… ${Math.round((Date.now()-t0)/1000)} s`}
  if(!r.ok)await err(r);const f=await r.blob();if(!soloArchivio){const l=document.createElement('a');l.href=URL.createObjectURL(f);l.download=rev.nome+'.pdf';l.click();setTimeout(()=>URL.revokeObjectURL(l.href),60000)}
  if(GIRO===giro)st.textContent=`${soloArchivio?rev.rev+' registrata, copia in archivio':'PDF salvato'}: ${rev.nome}.pdf, ${P.length} pagine, ${(f.size/1048576).toFixed(1).replace('.',',')} MB.`;
 }catch(x){console.error(x);if(GIRO===giro)st.innerHTML=`<div class="lbk-guasto" role="alert"><b>PDF non creato.</b> ${E(x.message||x)}. ${E(rev.rev)} resta registrata con i suoi dati, senza PDF.${soloArchivio?'':' Puoi usare «Stampa» e scegliere «Salva come PDF»: i collegamenti restano, senza segnalibri.'}</div>`}}
document.addEventListener('click',async e=>{const t=e.target,va=t.closest('[data-va]'),bt=t.closest('#bkl button');
 if(t.closest('.lbk-scegli')){elenco(document.getElementById('bkl').hidden);return}
 if(!t.closest('#bkl'))elenco(false);
 if(bt||va){if(va){const L=IN_ORDINE();CUR=L[(L.indexOf(CUR)+Number(va.dataset.va)+L.length)%L.length]}else CUR=bt.dataset.bk;
  elenco(false);lbkCur({});history.replaceState(null,'','?cognome='+encodeURIComponent(CUR));scrollTo(0,0);render();return}
 const gl=e.target.closest('#book a.gl');if(gl){e.preventDefault();const el=document.getElementById('grp-'+gl.dataset.grp);if(el)el.scrollIntoView({behavior:'smooth',block:'start'});return}
 const a=e.target.closest('#book a.cd');if(a){e.preventDefault();const el=document.getElementById('tav-'+a.dataset.tav.replace(/ /g,'_'));if(el)el.scrollIntoView({behavior:'smooth',block:'start'});return}
 if(e.target.id==='bkr'){render();return}
 if(['bkp','bkd','bkpdf'].includes(e.target.id)){if(!PRONTO){alert('Il libro si sta ancora caricando: aspetta che finisca.');return}
  if(GUASTO&&!confirm('Libro incompleto. '+GUASTO+'\n\nContinuo lo stesso?'))return}
 if({bkp:1,bkd:1,bkpdf:1}[e.target.id])esci({bkp:'stampa',bkd:'html',bkpdf:'pdf'}[e.target.id])
});
document.addEventListener('keydown',e=>{if(e.key==='Escape'&&!document.getElementById('bkl').hidden){elenco(false);document.querySelector('.lbk-scegli').focus()}});
['bkv','bkpl','bkat','bknl'].forEach(id=>document.getElementById(id).addEventListener('change',render));
libriInit();
})();
"""
