"""elParet: vocabolario delle parole trascritte, per pagina, registro o comune.

Dalla scheda di un evento (Archivio) si clicca un cognome o un nome: si apre la parola, in corsivo,
con le parole simili trovate nello stesso ambito, in ordine di frequenza. Un click su una parola simile
la corregge in tutte le righe dell'ambito (ogni riga corretta ha una nuova versione: la vecchia resta).

Categoria: ogni parola è marcata come cognome (C) o nome (N) se compare nel campo cognome o nomi delle
persone già estratte dall'Archivio, per lo stesso ambito. È un aiuto, non una certezza. Le parole comuni
non vengono escluse, perché a volte coincidono con cognomi. Cliccando un cognome o un nome, le parole
simili sono filtrate sulla stessa categoria.

Le parole sono quelle della trascrizione «Claude» (Oracolo), la stessa usata per l'addestramento.
La correzione cambia solo la parola esatta, con le stesse maiuscole, come parola intera.
"""
import collections
import difflib
import html
import json
import re
import urllib.parse

from django.contrib.auth.decorators import login_required
from django.core.cache import cache
from django.http import Http404, JsonResponse

from .archivio import _pagina
from .views import TRASCRIZIONE

PAROLA = re.compile(r"[A-Za-zÀ-ÿ][A-Za-zÀ-ÿ'-]*[A-Za-zÀ-ÿ]|[A-Za-zÀ-ÿ]{2}")
SIMILE_MINIMA = 0.72
MAX_SIMILI = 30
MAX_VOCABOLARIO = 300
CATEGORIE = ('tutti', 'cognome', 'nome')
NOME_CATEGORIA = {'tutti': 'Tutte', 'cognome': 'Solo cognomi', 'nome': 'Solo nomi'}
ETICHETTA = {frozenset({'cognome'}): 'C', frozenset({'nome'}): 'N', frozenset({'cognome', 'nome'}): 'C/N'}


def _righe(ambito, pk, user):
    """Righe di trascrizione «Claude» dell'ambito, solo se l'utente vi ha accesso. ambito: pagina | registro | comune."""
    from core.models import DocumentPart, LineTranscription
    from .archivio import _documenti
    docs = _documenti(user)
    qs = LineTranscription.objects.filter(transcription__name=TRASCRIZIONE, transcription__archived=False,
                                          line__document_part__document__in=docs)
    if ambito == 'pagina':
        if not DocumentPart.objects.filter(pk=pk, document__in=docs).exists():
            raise Http404
        return qs.filter(line__document_part_id=pk)
    if ambito == 'registro':
        if not docs.filter(pk=pk).exists():
            raise Http404
        return qs.filter(line__document_part__document_id=pk)
    if ambito == 'comune':
        if not docs.filter(project_id=pk).exists():
            raise Http404
        return qs.filter(line__document_part__document__project_id=pk)
    raise Http404


def classi(user, ambito, pk):
    """Parola (minuscola) → insieme di categorie {'cognome', 'nome'}, dalle persone dell'Archivio nell'ambito."""
    from .archivio import _eventi
    from .models import Persona
    persone = Persona.objects.filter(evento__in=_eventi(user))
    if ambito == 'pagina':
        persone = persone.filter(evento__fonte__parte_id=pk)
    elif ambito == 'registro':
        persone = persone.filter(evento__fonte__documento_id=pk)
    else:
        persone = persone.filter(evento__fonte__documento__project_id=pk)
    out = collections.defaultdict(set)
    for cognome, nomi in persone.values_list('cognome', 'nomi'):
        for w in PAROLA.findall(cognome or ''):
            out[w.lower()].add('cognome')
        for w in PAROLA.findall(nomi or ''):
            out[w.lower()].add('nome')
    return out


def conta_parole(righe):
    """Quante volte compare ogni parola (maiuscole e minuscole distinte) nelle righe."""
    conta = collections.Counter()
    for testo in righe.exclude(content='').values_list('content', flat=True).iterator():
        conta.update(PAROLA.findall(testo))
    return conta


def _ammessa(w, categoria, cl):
    return categoria == 'tutti' or categoria in cl.get(w.lower(), ())


def etichetta(w, cl):
    return ETICHETTA.get(frozenset(cl.get(w.lower(), ())), '')


def simili(parola, conta, cl, categoria='tutti'):
    """Parole dell'ambito simili a «parola», dalla più frequente. Con una categoria, solo quelle di quella categoria."""
    base = parola.lower()
    trovate = []
    for w, n in conta.items():
        if w == parola or not _ammessa(w, categoria, cl):
            continue
        s = difflib.SequenceMatcher(None, base, w.lower())
        if s.real_quick_ratio() < SIMILE_MINIMA or s.quick_ratio() < SIMILE_MINIMA:
            continue
        if s.ratio() >= SIMILE_MINIMA:
            trovate.append((w, n))
    return sorted(trovate, key=lambda x: (-x[1], x[0]))[:MAX_SIMILI]


def correggi(righe, da, a, user):
    """Sostituisce la parola «da» con «a» come parola intera, in tutte le righe. Restituisce il numero di righe cambiate."""
    if not da or not a or da == a:
        return 0
    rx = re.compile(r"(?<![A-Za-zÀ-ÿ'-])" + re.escape(da) + r"(?![A-Za-zÀ-ÿ'-])")
    cambiate = 0
    for lt in righe.filter(content__contains=da).select_related('line'):
        nuovo = rx.sub(a, lt.content)
        if nuovo == lt.content:
            continue
        lt.new_version()
        lt.version_author = user.username
        lt.version_source = f'Vocabolario: {da} → {a}'
        lt.content = nuovo
        lt.graphs = None
        lt.avg_confidence = None
        lt.save()
        cambiate += 1
    return cambiate


def _link(parola, parte, documento, comune, ambito, categoria='tutti'):
    q = urllib.parse.urlencode({'parola': parola, 'parte': parte or '', 'documento': documento or '',
                                'comune': comune or '', 'ambito': ambito, 'cat': categoria})
    return f'/goocr/claude/vocabolario/?{q}'


def _scelta_ambito(parola, parte, documento, comune, ambito, categoria):
    voci = [('pagina', 'Pagina', parte), ('registro', 'Registro', documento), ('comune', 'Comune', comune)]
    return ' '.join(
        (f'<b>{nome}</b>' if amb == ambito else
         f'<a href="{_link(parola, parte, documento, comune, amb, categoria)}">{nome}</a>')
        for amb, nome, pk in voci if pk)


def _scelta_categoria(parola, parte, documento, comune, ambito, categoria):
    return ' · '.join(
        (f'<b>{NOME_CATEGORIA[c]}</b>' if c == categoria else
         f'<a href="{_link(parola, parte, documento, comune, ambito, c)}">{NOME_CATEGORIA[c]}</a>')
        for c in CATEGORIE)


@login_required
def vocabolario(request):
    g = request.GET
    parola = g.get('parola', '').strip()
    ambito = g.get('ambito', 'registro')
    if ambito not in ('pagina', 'registro', 'comune'):
        ambito = 'registro'
    categoria = g.get('cat', 'tutti')
    if categoria not in CATEGORIE:
        categoria = 'tutti'
    parte, documento, comune = g.get('parte', ''), g.get('documento', ''), g.get('comune', '')
    pk = {'pagina': parte, 'registro': documento, 'comune': comune}[ambito]
    if not pk.isdigit():
        raise Http404
    pk = int(pk)
    msg = ''
    righe = _righe(ambito, pk, request.user)
    if request.method == 'POST' and request.POST.get('azione') == 'correggi':
        da, a = request.POST.get('da', ''), request.POST.get('a', '').strip()
        if not a or len(a) > 100 or not re.fullmatch(r"[^\s,;:.()\[\]]+", a):
            msg = '<p class="err">Parola corretta non valida (una sola parola, senza spazi né punteggiatura).</p>'
        else:
            n = correggi(righe, da, a, request.user)
            msg = f'<p class="ok">«{html.escape(da)}» → «{html.escape(a)}»: corrette {n} righe.</p>'
            parola = a
    conta = conta_parole(righe)
    cl = classi(request.user, ambito, pk)
    if parola:
        corpo_parola = (f'<h1><i>{html.escape(parola)}</i> <span class="muto">{conta.get(parola, 0)} volte · '
                        f'{etichetta(parola, cl) or "non classificata"}</span></h1>')
        lista = simili(parola, conta, cl, categoria)
        if lista:
            # un form per riga: l'HTML della cella va in un attributo (data-eltab-json), quindi il token csrf è scritto
            # per esteso e non con {% csrf_token %}
            from django.middleware.csrf import get_token
            from .ui import tabella
            csrf = f'<input type="hidden" name="csrfmiddlewaretoken" value="{html.escape(get_token(request))}">'
            dati = [{'id': w, 'parola': w, 'parola_h': f'<i>{html.escape(w)}</i> <span class="muto">{html.escape(etichetta(w, cl))}</span>',
                     'volte': str(n), 'correggi': f'corregge in {parola}',
                     'correggi_h': (f'<form method="post" style="margin:0">{csrf}'
                                    f'<input type="hidden" name="azione" value="correggi"><input type="hidden" name="da" value="{html.escape(w)}">'
                                    f'<input type="hidden" name="a" value="{html.escape(parola)}">'
                                    f'<button>corregge in <i>{html.escape(parola)}</i></button></form>')}
                    for w, n in lista]
            corpo_lista = (tabella([{'k': 'parola', 'n': 'Parola simile', 'h': True}, {'k': 'volte', 'n': 'Quante volte', 'cls': 'num'},
                                    {'k': 'correggi', 'n': 'Correzione', 'h': True}], dati, ordina='volte', dir=-1) +
                           f'<p class="muto">Un click sul pulsante cambia la parola simile in <i>{html.escape(parola)}</i> '
                           'in tutte le righe di questo ambito. La versione precedente resta nella storia della riga.</p>')
        else:
            corpo_lista = '<p class="muto">Nessuna parola simile in questa categoria e in questo ambito.</p>'
        corpo_parola += corpo_lista
    else:
        corpo_parola = '<p class="muto">Scegli un cognome o un nome dalla scheda di un evento in Archivio.</p>'
    voci = [(w, n) for w, n in conta.most_common() if _ammessa(w, categoria, cl)][:MAX_VOCABOLARIO]
    top = ''.join(f'<span style="display:inline-block;margin:2px 8px 2px 0;white-space:nowrap">'
                  f'<a href="{_link(w, parte, documento, comune, ambito, categoria)}"><i>{html.escape(w)}</i></a> '
                  f'<span class="muto">{n}{(" " + etichetta(w, cl)) if etichetta(w, cl) else ""}</span></span>'
                  for w, n in voci)
    corpo = (f'<div class="riga"><h1>Vocabolario</h1><span>{_scelta_ambito(parola, parte, documento, comune, ambito, categoria)}</span></div>'
             f'<div class="riga"><span>{_scelta_categoria(parola, parte, documento, comune, ambito, categoria)}</span></div>'
             + msg + f'<div class="box">{corpo_parola}</div>'
             f'<div class="box"><b>Parole più frequenti</b> ({len(conta)} parole diverse in questo ambito). '
             'C = cognome, N = nome: presi dalle persone dell\'Archivio, sono un aiuto, non una certezza.'
             f'<div style="margin-top:6px;line-height:1.8">{top or "<span class=muto>nessuna parola in questa categoria</span>"}</div></div>')
    return _pagina(request, 'Vocabolario', corpo.replace('{CSRF}', '{% csrf_token %}'))


@login_required
def dati(request):
    """JSON per il pannello dell'Archivio. GET: parola e simili. POST {azione: 'correggi', da, a, ...}: corregge."""
    if request.method == 'POST':
        try:
            p = json.loads(request.body or b'{}')
        except ValueError:
            return JsonResponse({'errore': 'richiesta non valida'}, status=400)
    else:
        p = request.GET
    ambito = str(p.get('ambito', 'registro'))
    if ambito not in ('pagina', 'registro', 'comune'):
        ambito = 'registro'
    chiave = {'pagina': 'parte', 'registro': 'documento', 'comune': 'comune'}[ambito]
    pk = str(p.get(chiave, '') or '')
    if not pk.isdigit():
        raise Http404
    pk = int(pk)
    parola = str(p.get('parola', '') or '').strip()
    categoria = str(p.get('cat', 'tutti'))
    if categoria not in CATEGORIE:
        categoria = 'tutti'
    righe = _righe(ambito, pk, request.user)
    messaggio = ''
    if request.method == 'POST' and p.get('azione') == 'correggi':
        da, a = str(p.get('da', '') or ''), str(p.get('a', '') or '').strip()
        if not da or not re.fullmatch(r"[^\s,;:.()\[\]]{1,100}", a):
            return JsonResponse({'errore': 'parola corretta non valida'}, status=400)
        n = correggi(righe, da, a, request.user)
        messaggio = f'«{da}» → «{a}»: corrette {n} righe.'
        parola = a
    conta = conta_parole(righe)
    cl = classi(request.user, ambito, pk)
    trovate = simili(parola, conta, cl, categoria) if parola else []
    return JsonResponse({'parola': parola, 'volte': conta.get(parola, 0), 'etichetta': etichetta(parola, cl),
                         'simili': [[w, n, etichetta(w, cl)] for w, n in trovate], 'messaggio': messaggio})


TEMPO_CACHE = 600


def _simili_nome(testo, cat, conta, cl, sim):
    """Per ogni parola del nome: le parole simili della stessa categoria, [[parola, [[simile, n, etichetta], ...]], ...]."""
    out = []
    for w in PAROLA.findall(testo or ''):
        chiave = f'{cat}|{w}'
        if chiave not in sim:
            # parola classificata: solo parole della sua categoria; altrimenti tutte le parole del registro
            cat_w = cat if cat in cl.get(w.lower(), ()) else 'tutti'
            sim[chiave] = [[x, n, etichetta(x, cl)] for x, n in simili(w, conta, cl, cat_w)[:3]]
        out.append([w, sim[chiave]])
    return out


def simili_righe(user, righe):
    """Aggiunge a ogni riga le parole simili al cognome (simiCognome) e al nome (simiNome),
    dal vocabolario del registro della riga. Il vocabolario di ogni registro resta in cache per pochi minuti."""
    per_registro = collections.defaultdict(list)
    for r in righe:
        if r.get('vdoc'):
            per_registro[r['vdoc']].append(r)
    for doc, rs in per_registro.items():
        chiave = f'goocr:vocabolario:{doc}'
        try:
            dati = cache.get(chiave)
        except Exception:
            dati = None
        if dati is None:
            conta_r = conta_parole(_righe('registro', doc, user))
            if conta_r:
                dati = {'conta': dict(conta_r), 'cl': {k: set(v) for k, v in classi(user, 'registro', doc).items()}, 'sim': {}}
            else:
                # registro senza trascrizioni Oracolo: vocabolario del comune
                comune = rs[0].get('vcomune')
                conta_c = conta_parole(_righe('comune', comune, user)) if comune else collections.Counter()
                dati = {'conta': dict(conta_c),
                        'cl': {k: set(v) for k, v in classi(user, 'comune', comune).items()} if comune else {}, 'sim': {}}
        conta, cl, sim = collections.Counter(dati['conta']), dati['cl'], dati['sim']
        for r in rs:
            r['simiCognome'] = _simili_nome(r.get('cognome', ''), 'cognome', conta, cl, sim)
            r['simiNome'] = _simili_nome(r.get('nome', ''), 'nome', conta, cl, sim)
        try:
            cache.set(chiave, dati, TEMPO_CACHE)
        except Exception:
            pass
    return righe
