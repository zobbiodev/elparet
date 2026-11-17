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
</style>"""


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
    principale = {'Nascita': 'Neonato', 'Morte': 'Defunto'}.get(e.tipo, 'Coniuge')
    return {'p': nome(rel.get((principale, 1))), 'padre': nome(rel.get(('Padre', 1))),
            'madre': nome(rel.get(('Madre', 1))), 'coniuge': nome(rel.get(('Coniuge', 2)))}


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
    righe = ''
    for e in ev.select_related('fonte').prefetch_related('relazioni__persona').order_by('data', 'anno', 'numero_atto')[:500]:
        v = _riga_vista(e)
        righe += (f'<tr{" class=av" if e.avvisi else ""}><td>{e.tipo}</td><td>{e.data.strftime("%d/%m/%Y") if e.data else (e.anno or "")}</td>'
                  f'<td><a href="/archivio/evento/{e.pk}/"><b>{html.escape(v["p"])}</b></a></td><td>{html.escape(v["padre"])}</td>'
                  f'<td>{html.escape(v["coniuge"])}</td><td>{e.foglio or ""}</td><td>{e.numero_atto or ""}</td>'
                  f'<td class="muto">{html.escape(e.fonte.registro.replace("Sale_con_Marasino_", ""))} p.{e.fonte.pagina}</td>'
                  f'<td><a href="{e.fonte.link}">immagine</a></td><td class="muto">{html.escape(e.avvisi)}</td></tr>')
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
        '<table><tr><th>Tipo</th><th>Data</th><th>Persona</th><th>Padre</th><th>Coniuge</th><th>Fog.</th><th>Atto</th>'
        '<th>Registro</th><th></th><th>Avvisi</th></tr>' + righe + '</table>'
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
    righe = ''
    for r in e.relazioni.select_related('persona').order_by('ruolo', 'ordine'):
        per = r.persona
        campi = ''.join(f'<td><input name="{c}_{per.pk}" value="{html.escape(getattr(per, c))}" size="{w}">'
                        + (_vocabolo(getattr(per, c), e.fonte, 'cognome' if c == 'cognome' else 'nome') if c in ('cognome', 'nomi') else '') + '</td>'
                        for c, w in (('cognome', 14), ('nomi', 18), ('sesso', 2), ('eta', 5), ('professione', 14), ('domicilio', 14)))
        righe += f'<tr><td>{r.ruolo}{" " + str(r.ordine) if r.ordine > 1 else ""}</td>{campi}<td class="muto">{html.escape(per.testo)}</td></tr>'
    opt = ''.join(f'<option>{x}</option>' for x in RUOLI)
    f = e.fonte
    corpo = (
        f'<div class="riga"><h1>{e.tipo} · {e.data.strftime("%d/%m/%Y") if e.data else (e.anno or "")}</h1>'
        f'<span class="muto">{e.origine} · {html.escape(f.registro)} p.{f.pagina}{" · corretto a mano" if e.corretto_a_mano else ""}</span>'
        f'<a class="btn-s" href="{f.link}">apri l\'immagine</a> <a href="/">torna alla ricerca</a></div>' + msg +
        '<form method="post">{% csrf_token %}<div class="box riga">'
        f'data <input name="data" value="{e.data.isoformat() if e.data else ""}" size="10" placeholder="AAAA-MM-GG">'
        f'anno <input name="anno" value="{e.anno or ""}" size="4"> foglio <input name="foglio" value="{e.foglio or ""}" size="3">'
        f'atto <input name="numero_atto" value="{e.numero_atto or ""}" size="4">'
        f'testo <input name="data_testo" value="{html.escape(e.data_testo)}" size="40"></div>'
        '<table><tr><th>Ruolo</th><th>Cognome</th><th>Nomi</th><th>Sesso</th><th>Età</th><th>Professione</th><th>Domicilio</th><th>Testo originale</th></tr>'
        + righe +
        f'<tr><td><select name="nuovo_ruolo"><option value="">+ aggiungi…</option>{opt}</select></td>'
        '<td><input name="nuovo_cognome" size="14"></td><td><input name="nuovo_nomi" size="18"></td><td colspan=5></td></tr></table>'
        f'<p class="muto">Avvisi: {html.escape(e.avvisi) or "nessuno"} · Trascrizione: {html.escape(e.trascrizione)} · Righe: {html.escape(e.righe)}</p>'
        '<button>Salva le correzioni</button></form>')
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
