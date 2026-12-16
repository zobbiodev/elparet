"""elParet: home con la ricerca nell'archivio indicizzato, scheda evento, aggiornamento, Excel."""
import csv
import difflib
import html
import io
import re
import unicodedata
import urllib.parse

from django.contrib.auth.decorators import login_required
from django.db.models import Count, Q
from django.http import Http404, HttpResponse
from django.shortcuts import redirect
from django.template import RequestContext, Template
from django.utils import timezone

from .models import RUOLI, TIPI, Evento, Persona, Relazione

STILE = """<style>
.ep{font-size:13px;padding:8px 14px}.ep h1{font-size:20px;margin:0}.ep table{border-collapse:collapse;width:100%}
.ep th,.ep td{padding:2px 6px;border-bottom:1px solid rgba(128,128,128,.25);text-align:left;vertical-align:top}
.ep th{position:sticky;top:0;background:var(--bs-body-bg,#fff)}.ep .box{border:1px solid rgba(128,128,128,.35);border-radius:6px;padding:6px 10px;margin:6px 0}
.ep input,.ep select{font-size:13px;padding:1px 4px}.ep .riga{display:flex;gap:8px;flex-wrap:wrap;align-items:center}
.ep .muto{color:#888;font-size:12px}.ep .av{background:rgba(255,170,0,.12)}.ep a.btn-s{padding:2px 8px;border:1px solid #888;border-radius:4px;text-decoration:none}
.ep .ok{background:rgba(40,167,69,.15);padding:4px 8px}.ep .err{background:rgba(220,53,69,.15);padding:4px 8px}
.ep .eltab{overflow:auto;display:block}.ep .eltab th{position:sticky;top:0;z-index:2;padding-bottom:18px;background:var(--bar,#5f6368);color:var(--bartx,#fff);font-weight:500}
.ep .eltab .thb{display:block;border:0;background:none;padding:0 2px;font:inherit;color:inherit;cursor:pointer;text-align:left}
.ep .eltab th[style*="right"] .thb{text-align:right;width:100%}
.ep .eltab .fbtn{position:absolute;right:4px;bottom:2px;cursor:pointer;border:1px solid rgba(255,255,255,.35);background:transparent;color:inherit;border-radius:4px;padding:0 4px;font-size:10px;line-height:14px}
.ep .eltab .fbtn.on{background:#fff;color:#333}.ep .eltab td.num{text-align:right}.ep .eltab td.b{font-weight:bold}
.ep .eltab td.muted{color:#888;font-size:12px}.ep .eltab td{white-space:nowrap}.ep .eltab td.wr{white-space:normal}.ep .eltab tr.sel>td{background:rgba(66,133,244,.12)}
</style>"""
# le tabelle ElTab di queste pagine stanno nelle pagine di eScriptorium: lo stile di ElTab del guscio vale solo dentro #elp,
# qui sopra le regole essenziali (intestazione, pulsanti di ordinamento e filtro) per .ep


def _pagina(request, titolo, corpo):
    """Pagina dentro il layout di eScriptorium. Il contenuto è passato come variabile (non come
    codice di template), così il testo delle trascrizioni non può mai essere interpretato."""
    from django.middleware.csrf import get_token
    corpo = corpo.replace('{% csrf_token %}',
                          f'<input type="hidden" name="csrfmiddlewaretoken" value="{get_token(request)}">')
    t = Template('{% extends "base.html" %}{% block head_title %}{{ titolo }}{% endblock %}'
                 '{% block body %}{{ stile|safe }}<div class="ep">{{ corpo|safe }}</div>{% endblock %}')
    return HttpResponse(t.render(RequestContext(request, {'titolo': titolo, 'stile': STILE, 'corpo': corpo})))


def _norm(s):
    s = unicodedata.normalize('NFKD', s or '').encode('ascii', 'ignore').decode().lower()
    return re.sub(r'[^a-z ]', '', s).strip()


def _documenti(user):
    from core.models import Document
    return Document.objects.for_user(user)


def _eventi(user):
    return Evento.objects.filter(fonte__documento__in=_documenti(user))


def _cerca(user, q, tipo, da, a):
    ev = _eventi(user)
    if tipo:
        ev = ev.filter(tipo=tipo)
    if da:
        ev = ev.filter(anno__gte=int(da))
    if a:
        ev = ev.filter(anno__lte=int(a))
    varianti = []
    if q.strip():
        parole = q.split()
        cogn = _norm(parole[0])
        tutti = set(Persona.objects.filter(evento__in=ev).values_list('cognome', flat=True))
        varianti = sorted(c for c in tutti if c and (_norm(c).startswith(cogn) or
                          difflib.SequenceMatcher(None, _norm(c), cogn).ratio() >= 0.75))
        filtro = Q(persone__cognome__in=varianti)
        if len(parole) > 1:
            filtro &= Q(persone__nomi__icontains=' '.join(parole[1:]))
        ev = ev.filter(filtro | Q(persone__testo__icontains=q)).distinct()
    return ev, varianti


def _riga_vista(e):
    rel = {}
    for r in e.relazioni.all():
        rel.setdefault((r.ruolo, r.ordine), r.persona)
    nome = lambda p: (f'{p.cognome} {p.nomi}'.strip() if p else '')
    from .models import ruoli_soggetto
    sogg = next((rel[(r, 1)] for r in ruoli_soggetto(e.tipo) if (r, 1) in rel), None)
    return {'p': nome(sogg), 'padre': nome(rel.get(('Padre', 1))),
            'madre': nome(rel.get(('Madre', 1))), 'coniuge': nome(rel.get(('Coniuge', 2)) or rel.get(('Sposa', 1)))}


@login_required
def home(request):
    msg = ''
    if request.method == 'POST' and request.POST.get('azione') == 'aggiorna':
        from .indice import aggiorna
        try:
            c, m, r = aggiorna(list(_documenti(request.user)), log=lambda *_: None)
            msg = f'<p class="ok">Indice aggiornato: {c} eventi creati o aggiornati, {m} corretti a mano lasciati com\'erano, {r} rimossi.</p>'
        except Exception as e:
            msg = f'<p class="err">Errore: {html.escape(type(e).__name__ + ": " + str(e))}</p>'
    g = request.GET
    q, tipo, da, a = g.get('q', ''), g.get('tipo', ''), g.get('da', ''), g.get('a', '')
    ev, varianti = _cerca(request.user, q, tipo, da, a)
    tot = ev.count()
    from .ui import tabella
    dati = []
    for e in ev.select_related('fonte').prefetch_related('relazioni__persona').order_by('data', 'anno', 'numero_atto')[:500]:
        v = _riga_vista(e)
        dati.append({'id': e.pk, 'tipo': e.tipo, 'data': e.data.strftime('%d/%m/%Y') if e.data else str(e.anno or ''),
                     'persona': v['p'], 'persona_h': f'<a href="/archivio/evento/{e.pk}/"><b>{html.escape(v["p"])}</b></a>',
                     'padre': v['padre'], 'coniuge': v['coniuge'], 'foglio': str(e.foglio or ''), 'atto': str(e.numero_atto or ''),
                     'registro': f'{e.fonte.registro.replace("Sale_con_Marasino_", "")} p.{e.fonte.pagina}',
                     'immagine': 'immagine', 'immagine_h': f'<a href="{html.escape(e.fonte.link or "")}">immagine</a>',
                     'avvisi': e.avvisi or ''})
    tab = tabella([{'k': 'tipo', 'n': 'Tipo'}, {'k': 'data', 'n': 'Data', 'tipo': 'data'}, {'k': 'persona', 'n': 'Persona', 'h': True},
                   {'k': 'padre', 'n': 'Padre'}, {'k': 'coniuge', 'n': 'Coniuge'}, {'k': 'foglio', 'n': 'Fog.', 'cls': 'num'},
                   {'k': 'atto', 'n': 'Atto', 'cls': 'num'}, {'k': 'registro', 'n': 'Registro', 'cls': 'muted'},
                   {'k': 'immagine', 'n': 'Immagine', 'h': True}, {'k': 'avvisi', 'n': 'Avvisi', 'cls': 'muted wr'}], dati, ordina='data')
    stat = ' · '.join(f'{d["tipo"]}: {d["n"]}' for d in _eventi(request.user).values('tipo').order_by().annotate(n=Count('pk')).order_by('tipo')) or 'archivio vuoto: premi "Aggiorna l\'indice"'
    opt = ''.join(f'<option{" selected" if t == tipo else ""}>{t}</option>' for t in TIPI)
    filtro = request.GET.urlencode()
    corpo = (
        '<div class="riga"><h1>elParet · archivio</h1><span class="muto">' + html.escape(stat) + '</span></div>' + msg +
        '<form method="get" class="box riga"><input name="q" value="' + html.escape(q) + '" placeholder="cognome e nome (trova anche le varianti)" size="34" autofocus>'
        '<select name="tipo"><option value="">tutti i tipi</option>' + opt + '</select>'
        'anni <input name="da" value="' + html.escape(da) + '" size="4"> - <input name="a" value="' + html.escape(a) + '" size="4">'
        '<button>Cerca</button>'
        f'<a class="btn-s" href="/archivio/excel/?{filtro}">Scarica Excel</a>'
        '</form>'
        '<form method="post" class="riga" style="margin:0">{% csrf_token %}<input type="hidden" name="azione" value="aggiorna">'
        '<button title="ricostruisce l\'archivio dalle trascrizioni (le correzioni fatte a mano restano)">Aggiorna l\'indice</button>'
        '<span class="muto">Strumenti:</span> <a href="/projects/">Progetti</a> · <a href="/models/">Modelli</a> · '
        '<a href="/goocr/claude/campagna/">Campagne Oracolo</a> · <a href="/goocr/claude/addestra/">Addestramento</a> · '
        '<a href="/goocr/claude/tabella/">CSV</a> · <a href="/goocr/claude/">Scambio Oracolo</a></form>'
        + (f'<p class="muto">Varianti trovate: {html.escape(", ".join(varianti[:30]))}</p>' if varianti else '') +
        f'<p class="muto">{tot} eventi{" (mostrati i primi 500)" if tot > 500 else ""}</p>'
        + tab +
        '<p class="muto" style="margin-top:12px">elParet, basato su eScriptorium (EPHE/PSL, licenza MIT).</p>')
    return _pagina(request, 'Archivio', corpo)


def _vocabolo(parola, f, categoria):
    """Link al vocabolario della parola, nell'ambito della pagina dell'evento."""
    if not parola or not f:
        return ''
    q = urllib.parse.urlencode({'parola': parola.split(' ')[0], 'parte': f.parte_id or '',
                                'documento': f.documento_id or '', 'ambito': 'pagina', 'cat': categoria})
    return f' <a href="/goocr/claude/vocabolario/?{q}" title="vocabolario: parole simili">Aa</a>'


@login_required
def evento(request, pk):
    try:
        e = _eventi(request.user).select_related('fonte').get(pk=pk)
    except Evento.DoesNotExist:
        raise Http404
    msg = ''
    if request.method == 'POST':
        p = request.POST
        e.data_testo = p.get('data_testo', e.data_testo)[:300]
        for campo in ('anno', 'foglio', 'numero_atto'):
            v = p.get(campo, '').strip()
            setattr(e, campo, int(v) if v.isdigit() else None)
        d = p.get('data', '').strip()
        from datetime import date
        try:
            e.data = date.fromisoformat(d) if d else None
        except ValueError:
            msg = '<p class="err">Data non valida (formato AAAA-MM-GG)</p>'
        e.corretto_a_mano = True
        e.save()
        for per in e.persone.all():
            for campo in ('cognome', 'nomi', 'sesso', 'eta', 'professione', 'domicilio'):
                k = f'{campo}_{per.pk}'
                if k in p:
                    setattr(per, campo, p[k].strip()[:300])
            per.save()
        nuovo = p.get('nuovo_ruolo')
        if nuovo and (p.get('nuovo_cognome') or p.get('nuovo_nomi')):
            np = Persona.objects.create(evento=e, cognome=p.get('nuovo_cognome', ''), nomi=p.get('nuovo_nomi', ''))
            ordine = e.relazioni.filter(ruolo=nuovo).count() + 1
            Relazione.objects.create(evento=e, persona=np, ruolo=nuovo, ordine=ordine)
        msg = msg or '<p class="ok">Salvato. L\'evento è marcato "corretto a mano": gli aggiornamenti automatici non lo toccheranno.</p>'
    from .ui import tabella
    CAMPI = (('cognome', 'Cognome', 14), ('nomi', 'Nomi', 18), ('sesso', 'Sesso', 2), ('eta', 'Età', 5),
             ('professione', 'Professione', 14), ('domicilio', 'Domicilio', 14))
    dati = []
    for r in e.relazioni.select_related('persona').order_by('ruolo', 'ordine'):
        per = r.persona
        riga = {'id': per.pk, 'ruolo': f'{r.ruolo}{" " + str(r.ordine) if r.ordine > 1 else ""}', 'testo': per.testo or ''}
        for c, _n, w in CAMPI:
            valore = getattr(per, c) or ''
            riga[c] = valore
            riga[c + '_h'] = (f'<input name="{c}_{per.pk}" value="{html.escape(valore)}" size="{w}">'
                              + (_vocabolo(valore, e.fonte, 'cognome' if c == 'cognome' else 'nome') if c in ('cognome', 'nomi') else ''))
        dati.append(riga)
    # i campi sono dentro il <form>: ElTab disegna nel riquadro, che sta nel form. Lo script tiene i valori scritti
    # quando la tabella si ridisegna (ordinamento o filtro), altrimenti tornerebbero quelli salvati.
    tab = tabella([{'k': 'ruolo', 'n': 'Ruolo'}] + [{'k': c, 'n': n, 'h': True} for c, n, _w in CAMPI]
                  + [{'k': 'testo', 'n': 'Testo originale', 'cls': 'muted wr'}], dati, ordina='ruolo')
    tieni = ('<script>(function(){var v={},f=document.getElementById("ep-persone");if(!f)return;'
             'f.addEventListener("input",function(e){if(e.target.name)v[e.target.name]=e.target.value});'
             'new MutationObserver(function(){Object.keys(v).forEach(function(n){var i=f.querySelector("[name=\\""+n+"\\"]");'
             'if(i&&i.value!==v[n])i.value=v[n]})}).observe(f,{childList:true,subtree:true})})();</script>')
    opt = ''.join(f'<option>{x}</option>' for x in RUOLI)
    f = e.fonte
    corpo = (
        f'<div class="riga"><h1>{e.tipo} · {e.data.strftime("%d/%m/%Y") if e.data else (e.anno or "")}</h1>'
        f'<span class="muto">{e.origine} · {html.escape(f.registro)} p.{f.pagina}{" · corretto a mano" if e.corretto_a_mano else ""}</span>'
        f'<a class="btn-s" href="{f.link}">apri l\'immagine</a> <a href="/">torna alla ricerca</a></div>' + msg +
        '<form method="post" id="ep-persone">{% csrf_token %}<div class="box riga">'
        f'data <input name="data" value="{e.data.isoformat() if e.data else ""}" size="10" placeholder="AAAA-MM-GG">'
        f'anno <input name="anno" value="{e.anno or ""}" size="4"> foglio <input name="foglio" value="{e.foglio or ""}" size="3">'
        f'atto <input name="numero_atto" value="{e.numero_atto or ""}" size="4">'
        f'testo <input name="data_testo" value="{html.escape(e.data_testo)}" size="40"></div>'
        + tab +
        f'<div class="box riga">Aggiungi una persona: <select name="nuovo_ruolo"><option value="">+ aggiungi…</option>{opt}</select>'
        '<input name="nuovo_cognome" size="14" placeholder="cognome"><input name="nuovo_nomi" size="18" placeholder="nomi"></div>'
        f'<p class="muto">Avvisi: {html.escape(e.avvisi) or "nessuno"} · Trascrizione: {html.escape(e.trascrizione)} · Righe: {html.escape(e.righe)}</p>'
        '<button>Salva le correzioni</button></form>' + tieni)
    return _pagina(request, f'{e.tipo}', corpo)


@login_required
def excel(request):
    from .excel import crea_vista
    g = request.POST if request.method == 'POST' else request.GET
    ids = None
    if 'ids' in g:                                    # solo le righe visibili dopo i filtri di colonna
        ids = {int(x) for x in g.get('ids', '').split(',') if x.strip().isdigit()}
    dati = crea_vista(request.user, g.get('q', ''), int(g.get('interesse') or 0), False,
                      request.build_absolute_uri('/')[:-1], None, ids)
    nome = 'elParet_' + timezone.localtime().strftime('%Y%m%d_%H%M') + '.xlsx'
    from .esportazioni import registra
    registra(request.user, 'xlsx', ('righe scelte nella tabella' if ids is not None else 'archivio') + (f' · ricerca «{g.get("q")}»' if g.get('q') else ''),
             nome, len(ids) if ids is not None else None, len(dati))
    resp = HttpResponse(dati, content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
    resp['Content-Disposition'] = f'attachment; filename="{nome}"'
    return resp
