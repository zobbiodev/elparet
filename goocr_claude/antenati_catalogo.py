"""elParet: catalogo dei registri del portale Antenati e pagina «Antenati» a schede.

Due modi per riempire il catalogo. (1) «Raccolta dal portale»: il server legge da solo la ricerca registri, dichiarandosi
(User-Agent «elParet, uso personale di ricerca»); i collegamenti anonimi (curl, User-Agent generici) il portale li rifiuta con 403,
quello dichiarato no (verificato il 17/11/2026; vedi raccolta_antenati.py). (2) Il preferito «Raccogli catalogo»
(raccogli_catalogo_antenati.js) nel browser di chi lavora, che produce un file JSON da caricare in «Importa elenco»: serve se il
portale smette di rispondere al server. Lo scarico degli zip resta al preferito «Scarica registri» (scarica_registri_antenati.js),
che legge da qui la coda preparata nel catalogo.

Schede della pagina: Come si installa · Raccolta dal portale · Catalogo · Importa elenco · Scarico · Storico.
Il catalogo è in RegistroAntenati (ark «an_ua…»), gli import in ImportAntenati. Tipo e anni si ricavano dal testo; il testo
grezzo resta salvato per rianalizzarlo senza tornare sul sito."""
import csv
import io
import json
import re
import unicodedata
import urllib.parse
from datetime import timedelta

from django.contrib.auth.decorators import login_required
from django.core.cache import cache
from django.db.models import Count, Max, Q
from django.http import Http404, HttpResponse, JsonResponse
from django.utils import timezone

PORTALE = 'https://antenati.cultura.gov.it'
LIMITE_RIGHE = 2000
SCANSIONE_MAX = 200000          # righe lette al massimo quando il filtro «stato» si calcola in Python
_RX_ARK = re.compile(r'(an_ua\d+)')
_RX_ANNO = re.compile(r'\b(1[5-9]\d{2}|20\d{2})\b')
# l'ordine conta: «pubblicazioni di matrimonio» prima di «matrimoni»
_TIPI = [('Pubblicazioni', r'pubblicazion|opposizion'), ('Matrimoni', r'matrimon|nozze|divorzi'),
         ('Nati', r'\bnat[io]\b|nascit|battesim'), ('Morti', r'\bmort[io]\b|decess|sepolt'),
         ('Allegati', r'allegat'), ('Cittadinanze', r'cittadinanz'), ('Indici', r'\bindic[ei]\b')]
TIPI_NOMI = [t for t, _ in _TIPI]


# ---------------------------------------------------------------- analisi del testo
def norm(s):
    s = unicodedata.normalize('NFKD', str(s or '')).encode('ascii', 'ignore').decode().lower()
    return re.sub(r'\s+', ' ', re.sub(r'[^a-z0-9]+', ' ', s)).strip()


def tipo_da_testo(testo):
    t = norm(testo)
    for nome, rx in _TIPI:
        if re.search(rx, t):
            return nome
    return ''


def anni_da_testo(testo):
    anni = [int(x) for x in _RX_ANNO.findall(str(testo or '').replace('_', ' '))]   # «_» non separa le parole per \b
    return (min(anni), max(anni)) if anni else (None, None)


def _senza_parentesi(s):
    return re.sub(r'\([^)]*\)', ' ', str(s or ''))


def pulisci_conservato(t):
    """Toglie le etichette dell'interfaccia del portale che restano attaccate al nome dell'archivio."""
    return re.sub(r'\s*(Atti collegati|Vedi il registro).*$', '', str(t or '')).strip(' :')


def analizza(r):
    """Completa un registro (dict con almeno «ark») con tipo e anni ricavati dal testo; non sovrascrive i dati dati."""
    base = ' '.join(str(r.get(k) or '') for k in ('titolo', 'fondo'))
    r['tipo'] = r.get('tipo') or tipo_da_testo(base) or tipo_da_testo(r.get('testo'))
    if not r.get('anno_da'):
        r['anno_da'], r['anno_a'] = anni_da_testo(base)
        if not r['anno_da']:
            r['anno_da'], r['anno_a'] = anni_da_testo(r.get('testo'))
    return r


# ---------------------------------------------------------------- lettura dei file
def _registro(d):
    """Un dizionario qualunque (chiavi di vecchi preferiti, CSV, JSON) -> campi del modello, o None senza ark."""
    d = {str(k).strip().lower(): v for k, v in d.items()}
    ark = None
    for k in ('ark', 'id', 'url', 'link', 'href'):
        m = _RX_ARK.search(str(d.get(k) or ''))
        if m:
            ark = m.group(1)
            break
    if not ark:
        return None

    def prendi(*chiavi):
        for k in chiavi:
            if d.get(k) not in (None, ''):
                return str(d[k]).strip()
        return ''
    r = {'ark': ark, 'titolo': prendi('titolo', 'tit', 'registro')[:300], 'segnatura': prendi('segnatura', 'seg')[:100],
         'fondo': prendi('fondo')[:300], 'localita': prendi('localita', 'località', 'comune')[:150],
         'conservato': prendi('conservato', 'archivio')[:200], 'testo': prendi('testo')[:500], 'tipo': prendi('tipo')[:20],
         'manifest': prendi('manifest', 'download')[:200]}
    for k_in, k_out in (('anno_da', 'anno_da'), ('anno_a', 'anno_a'), ('tot', 'tot_pagine'), ('tot_pagine', 'tot_pagine'), ('pagine', 'tot_pagine')):
        v = str(d.get(k_in) or '').strip()
        if v.isdigit():
            r[k_out] = int(v)
    return r


def leggi_registri(dati, nome=''):
    """Bytes o testo di un file -> (elenco di registri, righe scartate). Accetta JSON (elenco o {registri:[…]}),
    CSV con intestazione, o testo con un link o ark per riga."""
    testo = dati.decode('utf-8-sig', errors='replace') if isinstance(dati, bytes) else str(dati)
    testo = testo.lstrip('﻿')
    grezzi, scartati = [], 0
    s = testo.lstrip()
    if s[:1] in '{[':
        j = json.loads(s)
        voci = j.get('registri', j.get('coda', [])) if isinstance(j, dict) else j
        grezzi = [v for v in voci if isinstance(v, dict)]
        scartati += len([v for v in voci if not isinstance(v, dict)])
    else:
        righe = [x for x in testo.splitlines() if x.strip()]
        intest = righe[0].lower() if righe else ''
        if righe and re.search(r'[;,\t]', intest) and re.search(r'\b(ark|link|url|titolo|registro)\b', intest):
            dialetto = csv.Sniffer().sniff(righe[0], delimiters=';,\t')
            grezzi = list(csv.DictReader(io.StringIO('\n'.join(righe)), dialect=dialetto))
        else:
            for x in righe:
                if x.lstrip().startswith('#'):
                    continue
                m = _RX_ARK.search(x)
                if m:
                    grezzi.append({'ark': m.group(1), 'titolo': _RX_ARK.sub('', re.sub(r'https?://\S+', '', x)).strip(' \t,;-')})
                else:
                    scartati += 1
    visti, registri = set(), []
    for g in grezzi:
        r = _registro(g)
        if r is None:
            scartati += 1
        elif r['ark'] not in visti:
            visti.add(r['ark'])
            registri.append(analizza(r))
    return registri, scartati


CAMPI = ('titolo', 'segnatura', 'fondo', 'localita', 'conservato', 'testo', 'tipo', 'anno_da', 'anno_a', 'tot_pagine', 'manifest')


def salva(registri, import_id=None):
    """Inserisce o aggiorna i registri (per ark). Un dato vuoto in arrivo non cancella uno già noto. Restituisce (nuovi, aggiornati)."""
    from .models import RegistroAntenati
    testuali = ('titolo', 'segnatura', 'fondo', 'localita', 'conservato', 'testo', 'tipo', 'manifest')
    nuovi = aggiornati = 0
    for i in range(0, len(registri), 2000):
        blocco = registri[i:i + 2000]
        esistenti = {o.ark: o for o in RegistroAntenati.objects.filter(ark__in=[r['ark'] for r in blocco])}
        da_creare, da_aggiornare = [], []
        for r in blocco:
            o = esistenti.get(r['ark'])
            if o is None:
                da_creare.append(RegistroAntenati(ark=r['ark'], import_id=import_id,
                                                  **{k: r.get(k) or ('' if k in testuali else None) for k in CAMPI}))
            else:
                for k in CAMPI:
                    if r.get(k) not in (None, ''):
                        setattr(o, k, r[k])
                da_aggiornare.append(o)
        RegistroAntenati.objects.bulk_create(da_creare, batch_size=1000)
        RegistroAntenati.objects.bulk_update(da_aggiornare, list(CAMPI) + ['aggiornato'], batch_size=1000)
        nuovi += len(da_creare)
        aggiornati += len(da_aggiornare)
    cache.delete('elparet:antenati:sommario')
    return nuovi, aggiornati


def importa(utente, registri, scartati, origine, nome=''):
    """Un import da file o da testo: registra l'ImportAntenati e salva i registri. Restituisce l'ImportAntenati."""
    from .models import ImportAntenati
    imp = ImportAntenati.objects.create(utente=getattr(utente, 'username', '')[:150], origine=origine, nome=nome[:300],
                                        ricevuti=len(registri) + scartati, scartati=scartati)
    imp.nuovi, imp.aggiornati = salva(registri, imp.pk)
    imp.save()
    return imp


# ---------------------------------------------------------------- confronto con i registri già in elParet
_VUOTE = {'con', 'di', 'del', 'della', 'dei', 'delle', 'in', 'val', 'san', 'santa', 'sul', 'sotto', 'sopra', 'terme', 'brescia', 'bs'}


def _parole_luogo(s):
    """Le parole che identificano un comune («Sale con Marasino» e «Sale Marasino (Brescia)» -> {sale, marasino})."""
    return frozenset(p for p in norm(_senza_parentesi(s)).split() if p not in _VUOTE and len(p) > 2 and p != 'e')


def _anni_registro(da, a):
    return list(range(da, (a if a and a - da <= 3 else da) + 1)) if da else [None]


def _chiavi_elparet(user):
    """Elenco di (parole del comune, tipo, anno) dei documenti di elParet, per dire «probabilmente già presente»: il comune è
    quello del progetto, tipo e anni sono ricavati dal nome del registro. Non è un abbinamento certo."""
    k = f'elparet:antenati:chiavi2:{user.pk}'
    r = cache.get(k)
    if r is not None:
        return r
    from .archivio import _documenti
    chiavi = set()
    for nome, comune in _documenti(user).values_list('name', 'project__name'):
        luogo, tipo = _parole_luogo(comune), tipo_da_testo(nome)
        if not luogo or not tipo:
            continue
        da, a = anni_da_testo(nome)
        for y in _anni_registro(da, a):
            chiavi.add((luogo, tipo, y))
    chiavi = sorted(chiavi, key=lambda x: (sorted(x[0]), x[1], x[2] or 0))
    cache.set(k, chiavi, 120)
    return chiavi


def _presente(r, chiavi):
    """Il registro del catalogo ha un documento con lo stesso comune (una parola in comune e tutte quelle del più corto), lo stesso
    tipo e un anno in comune; un documento senza anno nel nome vale per tutti gli anni."""
    if not r['tipo']:
        return False
    luogo = _parole_luogo(r['localita'])
    if not luogo:
        return False
    anni = _anni_registro(r['anno_da'], r['anno_a'])
    for l, t, y in chiavi:
        if t == r['tipo'] and (luogo <= l or l <= luogo) and (y is None or y in anni):
            return True
    return False


# ---------------------------------------------------------------- viste dati
def _filtra(g):
    from .models import RegistroAntenati
    qs = RegistroAntenati.objects.all()
    if g.get('localita'):
        qs = qs.filter(localita__icontains=g['localita'].strip())
    if g.get('tipo'):
        qs = qs.filter(tipo=g['tipo']) if g['tipo'] != '(nessuno)' else qs.filter(tipo='')
    da, a = (g.get('anno_da') or '').strip(), (g.get('anno_a') or '').strip()
    if da.isdigit():
        qs = qs.filter(Q(anno_a__gte=int(da)) | Q(anno_a__isnull=True, anno_da__gte=int(da)))
    if a.isdigit():
        qs = qs.filter(anno_da__lte=int(a))
    for parola in (g.get('q') or '').split():
        qs = qs.filter(Q(titolo__icontains=parola) | Q(fondo__icontains=parola) | Q(segnatura__icontains=parola)
                       | Q(localita__icontains=parola) | Q(conservato__icontains=parola) | Q(ark__icontains=parola))
    return qs.order_by('localita', 'anno_da', 'tipo', 'ark')


def _riga(o, presente):
    anni = '' if not o.anno_da else (str(o.anno_da) if not o.anno_a or o.anno_a == o.anno_da else f'{o.anno_da}-{o.anno_a}')
    return {'id': o.ark, 'ark': o.ark, 'localita': o.localita, 'titolo': o.titolo, 'segnatura': o.segnatura, 'fondo': o.fondo,
            'conservato': o.conservato, 'manifest': o.manifest, 'tipo': o.tipo or '(nessuno)', 'anni': anni, 'anno_da': o.anno_da or '',
            'stato': 'probabilmente in elParet' if presente else 'da scaricare', 'pagine': o.tot_pagine or '',
            'importato': timezone.localtime(o.creato).strftime('%Y-%m-%d'), 'link': f'{PORTALE}/ark:/12657/{o.ark}'}


def _archivi():
    """Quanti registri ha il catalogo per archivio e quando sono stati letti dal portale (il raggruppamento costa: in cache un'ora)."""
    from .models import RegistroAntenati
    r = cache.get('elparet:antenati:archivi')
    if r is None:
        r = [{'archivio': x['conservato'], 'registri': x['n'], 'letto': timezone.localtime(x['ult']).strftime('%d/%m/%Y')}
             for x in RegistroAntenati.objects.exclude(conservato='').values('conservato').annotate(n=Count('pk'), ult=Max('creato')).order_by('-n')]
        cache.set('elparet:antenati:archivi', r, 3600)
    return r


def _sommario():
    k = 'elparet:antenati:sommario'
    s = cache.get(k)
    if s is None:
        from .models import ImportAntenati, RegistroAntenati
        tot = RegistroAntenati.objects.count()
        ultimo = ImportAntenati.objects.first()
        s = {'totale': tot, 'localita': RegistroAntenati.objects.exclude(localita='').values('localita').distinct().count() if tot else 0,
             'tipi': {(x['tipo'] or '(nessuno)'): x['n'] for x in RegistroAntenati.objects.values('tipo').annotate(n=Count('pk')).order_by('-n')},
             'ultimo': timezone.localtime(ultimo.creato).strftime('%d/%m/%Y %H:%M') if ultimo else '',
             'ultimo_nuovi': ultimo.nuovi if ultimo else 0, 'archivi': _archivi() if tot else []}
        cache.set(k, s, 60)
    return s


@login_required
def catalogo_json(request):
    g = request.GET
    try:
        limite = int(g.get('limite', LIMITE_RIGHE))
    except ValueError:
        limite = LIMITE_RIGHE
    stato = g.get('stato') or ''
    chiavi = _chiavi_elparet(request.user)
    righe, altre, letti = [], False, 0
    qs = _filtra(g)
    for o in (qs.iterator(chunk_size=3000) if stato else qs[:limite + 1] if limite else qs.iterator(chunk_size=3000)):
        letti += 1
        r = _riga(o, _presente({'localita': o.localita, 'tipo': o.tipo, 'anno_da': o.anno_da, 'anno_a': o.anno_a}, chiavi))
        if stato and (stato == 'presenti') != (r['stato'] != 'da scaricare'):
            if letti >= SCANSIONE_MAX:
                break
            continue
        righe.append(r)
        if limite and len(righe) > limite:
            altre = True
            righe.pop()
            break
        if letti >= SCANSIONE_MAX:
            break
    return JsonResponse({'righe': righe, 'altre': altre, 'sommario': _sommario(), 'tipi': TIPI_NOMI + ['(nessuno)']})


@login_required
def catalogo_csv(request):
    from .esportazioni import registra
    chiavi = _chiavi_elparet(request.user)
    buf = io.StringIO()
    campi = ['ark', 'link', 'manifest', 'localita', 'titolo', 'segnatura', 'fondo', 'conservato', 'tipo', 'anni', 'pagine', 'stato']
    w = csv.DictWriter(buf, fieldnames=campi, delimiter=';', extrasaction='ignore')
    w.writeheader()
    n = 0
    for o in _filtra(request.GET).iterator(chunk_size=3000):
        r = _riga(o, _presente({'localita': o.localita, 'tipo': o.tipo, 'anno_da': o.anno_da, 'anno_a': o.anno_a}, chiavi))
        if request.GET.get('stato') and (request.GET['stato'] == 'presenti') != (r['stato'] != 'da scaricare'):
            continue
        w.writerow(r)
        n += 1
    nome = 'catalogo_antenati_' + timezone.localtime().strftime('%Y%m%d_%H%M') + '.csv'
    registra(request.user, 'csv', 'catalogo Antenati · filtri: ' + (urllib.parse.urlencode({k: v for k, v in request.GET.items() if v}) or 'nessuno'), nome, n, len(buf.getvalue()))
    resp = HttpResponse('﻿' + buf.getvalue(), content_type='text/csv; charset=utf-8')
    resp['Content-Disposition'] = f'attachment; filename="{nome}"'
    return resp


@login_required
def importa_json(request):
    if request.method != 'POST':
        raise Http404
    registri, scartati, nomi, origine = [], 0, [], 'testo'
    for f in request.FILES.getlist('file'):
        origine = 'file'
        try:
            r, s = leggi_registri(f.read(), f.name)
        except (ValueError, csv.Error) as e:
            return JsonResponse({'errore': f'«{f.name}» non è un file valido: {e}'}, status=400)
        registri += r
        scartati += s
        nomi.append(f.name)
    if request.POST.get('testo', '').strip():
        try:
            r, s = leggi_registri(request.POST['testo'])
        except (ValueError, csv.Error) as e:
            return JsonResponse({'errore': f'il testo non è valido: {e}'}, status=400)
        registri += r
        scartati += s
    if not registri:
        return JsonResponse({'errore': 'nessun registro riconosciuto: servono link o codici «an_ua…»'}, status=400)
    visti = {}
    for r in registri:
        visti[r['ark']] = {**visti.get(r['ark'], {}), **{k: v for k, v in r.items() if v not in (None, '')}}
    imp = importa(request.user, list(visti.values()), scartati, origine, ', '.join(nomi))
    return JsonResponse({'ricevuti': imp.ricevuti, 'nuovi': imp.nuovi, 'aggiornati': imp.aggiornati, 'scartati': imp.scartati,
                         'totale': _sommario()['totale'] if cache.get('elparet:antenati:sommario') else None})


def rianalizza():
    """Ricalcola tipo e anni (e ripulisce «conservato») dal testo già salvato, senza tornare sul portale: da usare quando le
    regole migliorano. Restituisce quante righe sono cambiate."""
    from .models import RegistroAntenati
    cambiate, blocco = 0, []
    for o in RegistroAntenati.objects.iterator(chunk_size=3000):
        r = analizza({'titolo': o.titolo, 'fondo': o.fondo, 'testo': o.testo})
        nuovo = (r['tipo'] or '', r['anno_da'], r['anno_a'], pulisci_conservato(o.conservato))
        if nuovo != (o.tipo, o.anno_da, o.anno_a, o.conservato):
            o.tipo, o.anno_da, o.anno_a, o.conservato = nuovo
            blocco.append(o)
        if len(blocco) >= 2000:
            RegistroAntenati.objects.bulk_update(blocco, ['tipo', 'anno_da', 'anno_a', 'conservato'])
            cambiate += len(blocco)
            blocco = []
    if blocco:
        RegistroAntenati.objects.bulk_update(blocco, ['tipo', 'anno_da', 'anno_a', 'conservato'])
        cambiate += len(blocco)
    cache.delete('elparet:antenati:sommario')
    return cambiate


_RX_MANIFEST = re.compile(r'https?://dam-antenati[^"\'\s<]*/manifest')


def ricava_manifest(arks, pausa=1.2):
    """Per ogni registro senza link diretto apre la sua pagina sul portale (una richiesta ciascuno, con pausa) e salva l'indirizzo del
    manifest IIIF (elenco delle immagini): non compare tra i risultati di ricerca. Restituisce ({ark: link}, motivo di arresto o '')."""
    import time
    import urllib.error
    import urllib.request
    from .models import RegistroAntenati
    trovati, motivo = {}, ''
    for i, ark in enumerate(a for a in dict.fromkeys(arks) if _RX_ARK.fullmatch(a)):
        o = RegistroAntenati.objects.filter(ark=ark).first()
        if o is None:
            continue
        if o.manifest:
            trovati[ark] = o.manifest
            continue
        if i:
            time.sleep(pausa)
        try:
            with urllib.request.urlopen(urllib.request.Request(f'{PORTALE}/ark:/12657/{ark}', headers={'User-Agent': 'Mozilla/5.0 (elParet, uso personale di ricerca)'}), timeout=60) as r:
                m = _RX_MANIFEST.search(r.read().decode('utf-8', 'replace'))
        except urllib.error.HTTPError as e:
            motivo = f'il portale ha risposto {e.code}' + (': mi fermo, riprova più tardi' if e.code in (403, 429) else '')
            if e.code in (403, 429):
                break
            continue
        except Exception as e:
            motivo = f'{type(e).__name__}: {e}'
            continue
        if m:
            o.manifest = m.group(0)[:200]
            o.save(update_fields=['manifest', 'aggiornato'])
            trovati[ark] = o.manifest
        else:
            motivo = f'{ark}: link non trovato nella pagina'
    return trovati, motivo


@login_required
def manifest_json(request):
    if request.method != 'POST':
        raise Http404
    try:
        arks = [str(x) for x in json.loads(request.body or b'{}').get('arks', [])][:6]
    except (ValueError, AttributeError):
        return JsonResponse({'errore': 'dati non validi'}, status=400)
    trovati, motivo = ricava_manifest(arks)
    return JsonResponse({'manifest': trovati, 'motivo': motivo})


@login_required
def rianalizza_json(request):
    if request.method != 'POST':
        raise Http404
    return JsonResponse({'cambiate': rianalizza()})


@login_required
def storico_json(request):
    from .models import ImportAntenati
    righe = [{'id': str(i.pk), 'quando': timezone.localtime(i.creato).strftime('%Y-%m-%d %H:%M'), 'utente': i.utente, 'origine': i.origine,
              'nome': i.nome, 'ricevuti': i.ricevuti, 'nuovi': i.nuovi, 'aggiornati': i.aggiornati, 'scartati': i.scartati}
             for i in ImportAntenati.objects.all()[:500]]
    return JsonResponse({'righe': righe})


@login_required
def scarico_json(request):
    """Gli zip nella cartella del lotto e lo stato dello scarico dal server (il log si crea solo se si usa)."""
    from .caricamento import _cartella, _in_corso, _righe
    d = _cartella(request.user)
    righe = [{'id': nome, 'file': nome, 'origine': o, 'mb': mb, 'esito': esito} for nome, (o, esito, mb) in sorted(_righe(d).items())]
    return JsonResponse({'righe': righe, 'in_corso': _in_corso(d)})


@login_required
def raccolta_stato(request):
    from . import raccolta_antenati as ra
    from .models import RaccoltaAntenati
    ultime = list(RaccoltaAntenati.objects.all()[:30])
    attiva = next((r for r in ultime if r.stato == 'in_corso'), None) or (ultime[0] if ultime else None)
    return JsonResponse({'attiva': ra.stato_json(attiva), 'storia': [ra.stato_json(r) for r in ultime]})


@login_required
def raccolta_avvia(request):
    from . import raccolta_antenati as ra
    if request.method != 'POST':
        raise Http404
    try:
        d = json.loads(request.body or b'{}')
        comuni = [x for x in str(d.get('comuni') or '').splitlines() if x.strip()]
        da, a = str(d.get('anno_da') or '').strip(), str(d.get('anno_a') or '').strip()
        tutto = bool(d.get('tutto'))
        archivi = [x for x in str(d.get('archivi') or '').splitlines() if x.strip()]
        da = int(da) if da else None
        a = int(a) if a else da
        if da and (not 1500 <= da <= 2100 or not da <= a <= 2100 or a - da > 400):
            raise ValueError('anni non validi: da 1500 a 2100, al massimo 400 anni')
        if len(comuni) > 3000:
            raise ValueError('troppi comuni in una volta (massimo 3000)')
        r = ra.avvia(request.user, ra.crea_unita(comuni, da, a, tutto, archivi), float(d.get('pausa') or 1.5))
    except (ValueError, TypeError) as e:
        return JsonResponse({'errore': str(e) or 'dati non validi'}, status=400)
    return JsonResponse({'pk': r.pk, 'unita': len(r.unita)})


@login_required
def raccolta_ferma(request):
    from .models import RaccoltaAntenati
    if request.method != 'POST':
        raise Http404
    n = RaccoltaAntenati.objects.filter(stato='in_corso').update(richiesta_stop=True)
    return JsonResponse({'fermate': n})


@login_required
def raccolta_riprendi(request):
    from . import raccolta_antenati as ra
    from .models import RaccoltaAntenati
    if request.method != 'POST':
        raise Http404
    r = RaccoltaAntenati.objects.filter(pk=json.loads(request.body or b'{}').get('pk')).first()
    if r is None or r.stato == 'finita':
        return JsonResponse({'errore': 'niente da riprendere'}, status=400)
    if RaccoltaAntenati.objects.filter(stato='in_corso').exclude(pk=r.pk).exists():
        return JsonResponse({'errore': 'c\'è un\'altra raccolta in corso'}, status=400)
    ra.riprendi(r)
    return JsonResponse({'pk': r.pk})


@login_required
def comuni_json(request):
    """I comuni (progetti) già in elParet: per non scriverli a mano nella raccolta."""
    from .archivio import _documenti
    nomi = sorted({n for n in _documenti(request.user).exclude(project=None).values_list('project__name', flat=True) if n})
    return JsonResponse({'comuni': nomi})


@login_required
def prova_json(request):
    """Un solo collegamento alla home del portale, per dire com'è la situazione adesso (dal server)."""
    import urllib.error
    import urllib.request
    if request.method != 'POST':
        raise Http404
    try:
        r = urllib.request.urlopen(urllib.request.Request(PORTALE + '/', headers={'User-Agent': 'Mozilla/5.0 (elParet, uso personale di ricerca)'}), timeout=15)
        codice = r.status
    except urllib.error.HTTPError as e:
        codice = e.code
    except Exception as e:
        return JsonResponse({'codice': None, 'messaggio': f'nessun collegamento: {e}'})
    if codice == 200:
        msg = 'il portale risponde al server: l\'elenco dei registri si può leggere da qui. Le immagini no: il server dei file (dam-antenati) rifiuta il server con 403, si scaricano dal browser'
    elif codice in (403, 429):
        msg = 'il portale rifiuta i collegamenti dal server: usa il preferito «Raccogli catalogo» nel browser'
    else:
        msg = 'risposta inattesa del portale'
    return JsonResponse({'codice': codice, 'messaggio': msg, 'quando': timezone.localtime().strftime('%d/%m/%Y %H:%M')})


# ---------------------------------------------------------------- pagina
def _preferito(nome_file, origine=''):
    import os
    try:
        with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), nome_file), encoding='utf-8') as f:
            return 'javascript:' + urllib.parse.quote(f.read().replace('__ELPARET__', origine), safe='')
    except OSError:
        return '#'


def _modulo(nome_file):
    import os
    with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), nome_file), encoding='utf-8') as f:
        return f.read()


def scarica_js(request):
    """Lo stesso codice del preferito «Scarica registri» come file .js, per caricarlo da una scheda di Antenati con un tag script.
    Senza accesso: dal sito Antenati i cookie di elParet non arrivano. È solo il programma (pubblico), senza dati."""
    from django.http import HttpResponse
    r = HttpResponse(_modulo('scarica_registri_antenati.js').replace('__ELPARET__', request.build_absolute_uri('/')[:-1]),
                     content_type='application/javascript; charset=utf-8')
    r['Access-Control-Allow-Origin'] = PORTALE
    r['Cache-Control'] = 'no-cache'
    return r


@login_required
def ricevi(request):
    """La finestra che riceve dal preferito (sul sito Antenati) le pagine dei registri e le carica sul server con la sessione dell'utente."""
    from .ui import guscio
    corpo = ('<div class="col"><div class="row wrap" style="gap:10px"><h1 style="margin:0">Ricevo da Antenati</h1><span class="grow"></span>'
             '<span class="small muted">in coda dal Catalogo: <b id="rx-coda-n">0</b></span></div>'
             '<div class="card flat" style="padding:10px 14px"><div id="rx-stato" class="small"></div><div id="rx-tot" class="small muted" style="margin-top:4px"></div>'
             '<div class="small" id="rx-log" style="max-height:340px;overflow:auto;margin-top:8px"></div></div>'
             '<div class="small muted">Lascia aperta questa finestra mentre il preferito scarica. Un registro completo viene importato in elParet da solo, nel suo comune (creato se manca): non serve altro.</div></div>')
    resp = guscio(request, 'Ricevo da Antenati', 'scarico', corpo, _modulo('ricevi_da_antenati.js'))
    # Django manda «Cross-Origin-Opener-Policy: same-origin» (SecurityMiddleware, setdefault): su localhost (contesto sicuro) il browser
    # taglia il legame con la finestra che l'ha aperta, window.opener resta null e il preferito non riesce a parlarle. Solo qui si toglie.
    resp['Cross-Origin-Opener-Policy'] = 'unsafe-none'
    return resp


def _modulo(nome_file):
    import os
    with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), nome_file), encoding='utf-8') as f:
        return f.read()


@login_required
def pagina(request):
    from .ui import guscio
    s = _sommario()
    origine = request.build_absolute_uri('/')[:-1]
    corpo = PAGINA_HTML.replace('%PREF_RACCOGLI%', _preferito('raccogli_catalogo_antenati.js')).replace('%PREF_SCARICA%', _preferito('scarica_registri_antenati.js', origine))
    js = JS.replace('%VERIFICA_JS%', _modulo('verifica_antenati.js')).replace('%INIZIALE%', json.dumps('catalogo' if s['totale'] else 'raccolta')).replace('%PORTALE%', PORTALE)
    return guscio(request, 'Antenati', 'scarico', corpo, js)


PAGINA_HTML = r"""
<div class="col">
<div class="row wrap" style="gap:10px"><h1 style="margin:0">Antenati</h1>
<a class="btn btn-o btn-s" href="https://antenati.cultura.gov.it/" target="_blank" rel="noopener">Apri il portale</a>
<span class="grow"></span><span class="small muted" id="an-somm"></span></div>
<div class="seg" id="an-schede" style="align-self:flex-start">
<button data-s="installa">Come si installa</button><button data-s="raccolta">Raccolta dal portale</button><button data-s="catalogo">Catalogo</button><button data-s="verifica">Verifica</button><button data-s="importa">Importa elenco</button>
<button data-s="scarico">Scarico</button><button data-s="storico">Storico</button></div>

<div id="s-installa" class="an-s">
<div class="card flat" style="padding:12px 14px;max-width:980px;border-left:4px solid var(--p)">
<b>Come scaricare un comune dentro elParet</b>
<ol class="small" style="margin:6px 0 0 18px;line-height:1.55"><li>Nel <b>Catalogo</b> filtra per località (per esempio <i>Castro</i>), scegli le righe (anche tutte con la casella in alto) e premi <b>Metti in coda per lo scarico</b>.</li>
<li>Apri <b>antenati.cultura.gov.it</b>, clicca il preferito <b>Scarica registri</b> e premi <b>Collega elParet</b>: si apre una finestra di elParet che resta aperta.</li>
<li>Nel pannello compaiono i registri in coda: premi <b>Scarica tutti</b>. Le pagine vanno direttamente a elParet, senza zip nei Download.</li>
<li>A registro completo elParet lo <b>importa da solo</b>: sceglie il comune (lo crea se non esiste), crea il documento con archivio, fondo e segnatura veri e cancella i file temporanei. Niente zip, niente Lotto da avviare. Segmentazione e trascrizione le fa l'autopilota.</li></ol>
<div class="small muted" style="margin-top:6px">Il preferito lavora sul sito Antenati (l'unico che il server dei file accetta) e passa le pagine a elParet con un messaggio tra finestre: non serve altro.
Può fermarsi e riprendere: le pagine già ricevute non si riscaricano. Se il browser blocca la finestra, consenti i popup per Antenati.</div></div>
<div class="card flat" style="padding:12px 14px;max-width:980px">
<b>Perché serve un preferito</b>
<p class="small" style="margin:4px 0 8px">L'elenco dei registri può leggerlo il server da solo (scheda <b>Raccolta dal portale</b>). I preferiti servono per lavorare dal tuo browser,
con la tua sessione: <b>Raccogli catalogo</b> è l'alternativa se il portale smette di rispondere al server; <b>Scarica registri</b> scarica gli zip dei registri scelti
nei Download del tuo computer. Un <i>preferito</i> è un piccolo programma salvato nella barra dei segnalibri: lo clicchi mentre sei su Antenati e fa il lavoro lì.
Si installano una volta sola.</p>
<div class="row wrap" style="gap:14px;align-items:stretch">
<div class="card flat" style="flex:1 1 320px;padding:10px 12px"><b>1 · Raccogli catalogo</b>
<div class="small muted" style="margin:2px 0 8px">Elenca i registri del portale (per comune o da una ricerca) e li salva in un file da caricare qui.</div>
<a class="btn btn-f" id="pref-raccogli" href="%PREF_RACCOGLI%" onclick="return false" title="Non cliccare qui: trascinalo nella barra dei segnalibri">Raccogli catalogo</a>
<button class="btn btn-o btn-s" data-copia="pref-raccogli">Copia il codice</button></div>
<div class="card flat" style="flex:1 1 320px;padding:10px 12px"><b>2 · Scarica registri</b>
<div class="small muted" style="margin:2px 0 8px">Scarica gli zip dei registri scelti (uno per registro) nei Download del tuo computer.</div>
<a class="btn btn-f" id="pref-scarica" href="%PREF_SCARICA%" onclick="return false" title="Non cliccare qui: trascinalo nella barra dei segnalibri">Scarica registri</a>
<button class="btn btn-o btn-s" data-copia="pref-scarica">Copia il codice</button></div></div>
</div>
<div class="row wrap" style="gap:14px;align-items:flex-start;max-width:1000px">
<div class="card flat" style="flex:1 1 440px;padding:10px 14px"><b>Su un computer (Chrome, Edge, Firefox)</b>
<ol class="small" style="margin:6px 0 0 18px;line-height:1.55">
<li>Mostra la barra dei segnalibri: <b>Ctrl + Maiusc + B</b> (su Mac: Cmd + Maiusc + B).</li>
<li><b>Trascina</b> il pulsante «Raccogli catalogo» qui sopra nella barra dei segnalibri. Poi fai lo stesso con «Scarica registri».</li>
<li>Apri <b>antenati.cultura.gov.it</b> in una scheda. Non su elParet: il preferito lavora sul sito del portale.</li>
<li>Clicca il preferito: compare un pannello in alto a destra.</li>
<li>Con «Raccogli catalogo»: scrivi uno o più comuni e premi <i>Raccogli</i>, oppure fai una ricerca sul portale e premi <i>Raccogli questa ricerca</i>.
Alla fine scarica il file e caricalo nella scheda <b>Importa elenco</b>.</li>
<li>Con «Scarica registri»: scegli i registri (o importa la coda preparata nel Catalogo) e premi <i>Scarica tutti</i>. Gli zip finiscono nei Download:
caricali da <b>Caricamento</b>.</li></ol></div>
<div class="card flat" style="flex:1 1 380px;padding:10px 14px"><b>Su tablet o telefono (non si può trascinare)</b>
<ol class="small" style="margin:6px 0 0 18px;line-height:1.55">
<li>Premi <b>Copia il codice</b> sotto il preferito che vuoi.</li>
<li>Nel browser crea un segnalibro qualsiasi (menu → aggiungi ai preferiti) e poi <b>modificalo</b>: nel campo indirizzo incolla il codice (parte con <code>javascript:</code>) e chiamalo come il preferito.</li>
<li>Apri antenati.cultura.gov.it. Su Chrome per Android scrivi il nome del segnalibro nella barra degli indirizzi e scegli il suggerimento; su Safari iPad/iPhone apri i segnalibri e toccalo.</li>
<li>Se il browser toglie «javascript:» incollando, riscrivilo a mano all'inizio.</li></ol>
<div class="small muted" style="margin-top:6px">Su schermi piccoli il pannello è stretto: meglio un computer o un tablet in orizzontale.</div></div></div>
<div class="card flat small" style="padding:10px 14px;max-width:980px"><b>Se non funziona</b>
<ul style="margin:4px 0 0 18px;line-height:1.55"><li>Non succede niente al clic: il browser ha bloccato il preferito o sei su elParet invece che sul portale.</li>
<li>Il pannello dice «accesso rifiutato» o si ferma: il portale limita le richieste. Aspetta qualche minuto e riprendi: ricorda dove era arrivato.</li>
<li>Il codice è lo stesso per tutti e non invia nulla a elParet: i dati escono solo come file che carichi tu.</li></ul></div>
</div>

<div id="s-raccolta" class="an-s" style="display:none">
<div class="card flat" style="padding:12px 14px;max-width:980px">
<b>Leggi l'elenco dei registri dal portale</b>
<p class="small muted" style="margin:2px 0 8px">Il server di elParet percorre la ricerca registri di Antenati, una richiesta alla volta e con una pausa (cento registri per richiesta),
e riempie il catalogo. Puoi fermarla e riprenderla: ricorda dove era. Scegli cosa percorrere:
<b>per archivio</b> (pulsante <i>Lombardia</i>), <b>per comune</b> (uno per riga) o <b>per anni</b>, che copre tutte le località (un anno ha decine di migliaia di registri). Le scelte si sommano.</p>
<div class="row wrap" style="gap:18px;align-items:flex-start">
<div style="flex:1 1 300px"><label class="small muted">Archivi di Stato, uno per riga <button class="btn btn-o btn-s" id="r-lomb" type="button" title="Bergamo, Brescia, Como, Cremona, Mantova, Milano, Sondrio">Lombardia</button></label>
<textarea id="r-arch" rows="3" style="width:100%" placeholder="Archivio di Stato di Brescia"></textarea>
<div class="small muted" style="margin-bottom:6px">Il nome deve essere quello esatto del portale. La Lombardia (7 archivi) ha circa 235.000 registri.</div>
<label class="small muted">Comuni, uno per riga <button class="btn btn-o btn-s" id="r-miei" type="button">Usa i miei comuni</button></label>
<textarea id="r-com" rows="5" style="width:100%" placeholder="Lovere&#10;Sale Marasino"></textarea></div>
<div style="flex:0 1 260px"><label class="small muted">Anni (da – a)</label><div class="row" style="gap:6px"><input id="r-da" size="5" inputmode="numeric" placeholder="1800"><input id="r-a" size="5" inputmode="numeric" placeholder="1950"></div>
<label class="small muted" style="display:block;margin-top:8px">Pausa tra le richieste (secondi, minimo 1)</label><input id="r-pausa" size="4" value="1.5" inputmode="decimal">
<div class="small muted" style="margin-top:8px" id="r-stima"></div></div></div>
<label class="small" style="display:block;margin-top:10px"><input type="checkbox" id="r-tutto"> <b>Tutto il portale</b> <span class="muted" id="r-tutto-n">(circa 1,97 milioni di registri, 17/11/2026: ignora comuni e anni)</span></label>
<div class="row wrap" style="gap:8px;margin-top:10px;align-items:center"><button class="btn btn-f" id="r-avvia">Avvia la raccolta</button><button class="btn btn-o btn-s" id="r-ferma" disabled>Ferma</button>
<button class="btn btn-o btn-s" id="r-riprendi" style="display:none">Riprendi</button><span class="small" id="r-msg"></span></div></div>
<div class="card flat" id="r-stato" style="padding:10px 14px;max-width:980px;display:none"></div>
<div class="small muted" style="margin:6px 2px 2px">Raccolte precedenti</div><div class="card flat" id="t-rac"></div></div>

<div id="s-catalogo" class="an-s" style="display:none">
<details class="card flat small" id="an-come" style="padding:8px 14px;max-width:1000px"><summary style="cursor:pointer"><b>Come si scarica</b></summary><div id="an-come-t" class="muted">carico…</div></details>
<div class="card flat" style="padding:8px 12px"><div class="row wrap small" style="gap:8px;align-items:center">
<label class="muted">Località <input id="f-loc" size="14"></label>
<label class="muted">Tipo <select id="f-tipo"><option value="">tutti</option></select></label>
<label class="muted">Anni <input id="f-da" size="4" inputmode="numeric" placeholder="da"> <input id="f-a" size="4" inputmode="numeric" placeholder="a"></label>
<label class="muted">Stato <select id="f-stato"><option value="">tutti</option><option value="nuovi">da scaricare</option><option value="presenti">probabilmente in elParet</option></select></label>
<label class="muted">Cerca <input id="f-q" size="16" placeholder="titolo, fondo, segnatura"></label>
<button class="btn btn-s" id="f-vai">Cerca</button><button class="btn btn-o btn-s" id="f-csv">CSV</button>
<span class="grow"></span><span class="muted" id="f-info"></span></div>
<div class="row wrap small" style="gap:8px;align-items:center;margin-top:6px">
<span class="muted" id="f-sel">Nessuna riga scelta.</span>
<button class="btn btn-o btn-s" id="f-link" disabled>Copia i link</button>
<button class="btn btn-o btn-s" id="f-man" disabled title="Apre la pagina di ciascun registro scelto sul portale e salva il link diretto di scarico">Ricava i link di scarico</button><span class="small muted" id="f-man-i"></span>
<button class="btn btn-f btn-s" id="f-scarica" disabled title="Mette le righe scelte in coda AL POSTO di quelle di prima: poi il preferito «Scarica registri» sul sito Antenati le scarica e le manda a elParet">Metti in coda per lo scarico</button>
<button class="btn btn-o btn-s" id="f-aggiungi" disabled title="Aggiunge le righe scelte in fondo alla coda di adesso, senza togliere niente; quelle già in coda non si ripetono">Aggiungi alla coda</button>
<span class="small" id="f-coda-ora"></span>
<button class="btn btn-f btn-s" id="f-coda" disabled title="Un file da dare al preferito «Scarica registri» (pulsante Importa)">Prepara la coda di scarico</button>
<button class="btn btn-o btn-s" id="f-tutti" style="display:none">Tutte le righe</button></div>
<div class="small muted" id="an-arch" style="margin-top:6px"></div></div>
<div class="card flat" id="t-cat"></div></div>

<div id="s-verifica" class="an-s" style="display:none">
<div class="card flat" style="padding:10px 14px;max-width:1000px"><b>Cosa manca rispetto ad Antenati</b>
<p class="small muted" style="margin:2px 0 0">Per ogni tuo comune confronta i registri del catalogo con i documenti già in elParet. <b>Nuovi</b>: ci sono su Antenati e non in elParet (in molti comuni sono seconde copie e allegati: li nascondo, si possono mostrare).
<b>Pagine mancanti o in più</b>: le pagine di elParet contro quelle attese. Le attese vengono dal numero di pagine di Antenati, se il preferito lo ha letto («Conta pagine»), altrimenti da quelle dello zip con cui il documento fu importato: in quel caso trova solo importazioni incomplete,
non pagine aggiunte dopo da Antenati. Il confronto è fatto sul catalogo salvato, senza interrogare il portale: per vedere registri comparsi da poco aggiorna il catalogo del comune. Clic su un comune per il dettaglio.</p></div>
<div class="card flat" id="v-pan"></div>
<div id="v-det" style="display:none">
<div class="card flat" style="padding:8px 12px"><div class="row wrap small" style="gap:10px;align-items:center">
<b id="v-com"></b><span class="muted" id="v-riep"></span><span class="grow"></span><span class="muted" id="v-info"></span></div>
<div class="row wrap small" style="gap:10px;align-items:center;margin-top:6px">
<label class="muted">Stato <select id="v-stato"><option value="">tutti</option><option>nuovo</option><option>mancano pagine</option><option>più pagine</option><option>da verificare</option><option>completo</option><option>solo in elParet</option></select></label>
<label class="muted"><input type="checkbox" id="v-extra"> anche seconde copie e allegati</label><label class="muted"><input type="checkbox" id="v-nov"> solo comparsi negli ultimi 30 giorni</label></div>
<div class="row wrap small" style="gap:8px;align-items:center;margin-top:6px"><span class="muted" id="v-sel">Nessuna riga scelta.</span>
<button class="btn btn-o btn-s" id="v-scegli">Scegli i nuovi e quelli con pagine mancanti</button>
<button class="btn btn-f btn-s" id="v-coda" disabled title="Al posto di quelli in coda adesso">Metti in coda per lo scarico</button>
<button class="btn btn-o btn-s" id="v-aggiungi" disabled title="In fondo alla coda di adesso, senza togliere niente">Aggiungi alla coda</button>
<button class="btn btn-o btn-s" id="v-agg" title="Rilegge dal portale i registri di questo comune e aggiorna il catalogo">Aggiorna il catalogo di questo comune</button><span class="small" id="v-msg"></span></div></div>
<div class="card flat" id="t-ver"></div></div></div>

<div id="s-importa" class="an-s" style="display:none">
<div class="card flat" style="padding:12px 14px;max-width:900px">
<b>Carica l'elenco raccolto</b>
<p class="small muted" style="margin:2px 0 8px">Il file prodotto da «Raccogli catalogo» (.json). Vanno bene anche un CSV con intestazione (colonne <code>ark</code> o <code>link</code>, <code>titolo</code>, <code>localita</code>…) o un testo con un link per riga. I registri già noti si aggiornano, non si duplicano.</p>
<div class="row wrap" style="gap:8px;align-items:center"><input type="file" id="i-file" multiple accept=".json,.csv,.txt"><button class="btn btn-f btn-s" id="i-vai">Importa</button></div>
<div class="small muted" style="margin:10px 0 2px">Oppure incolla qui link o codici:</div>
<textarea id="i-testo" rows="5" style="width:100%" placeholder="https://antenati.cultura.gov.it/ark:/12657/an_ua18543&#10;an_ua18544 Morti 1812"></textarea>
<div class="row" style="gap:8px;margin-top:6px"><button class="btn btn-o btn-s" id="i-vai2">Importa il testo</button><span class="small" id="i-esito"></span></div></div>
<div class="card flat" style="padding:12px 14px;max-width:900px">
<b>Il server può leggere il portale?</b>
<p class="small muted" style="margin:2px 0 8px">Prova un solo collegamento dal server. Se un giorno risponde, l'elenco potrà essere raccolto senza il browser.</p>
<div class="row wrap" style="gap:8px;align-items:center"><button class="btn btn-o btn-s" id="p-vai">Prova il collegamento</button><span class="small" id="p-esito"></span></div></div>
<div class="card flat" style="padding:12px 14px;max-width:900px">
<b>Rianalizza il catalogo</b>
<p class="small muted" style="margin:2px 0 8px">Ricalcola tipo e anni dal testo già salvato (senza tornare sul portale). Serve quando cambiano le regole di riconoscimento.</p>
<div class="row wrap" style="gap:8px;align-items:center"><button class="btn btn-o btn-s" id="n-vai">Rianalizza</button><span class="small" id="n-esito"></span></div></div>
</div>

<div id="s-scarico" class="an-s" style="display:none">
<div class="card flat" style="padding:8px 12px"><div class="row wrap small" style="gap:8px;align-items:center">
<span>Gli zip scaricati e caricati arrivano nella cartella del lotto. Il preferito «Scarica registri» li salva nei Download del computer: caricali da
<a href="/goocr/claude/upload/">Caricamento</a>.</span><span class="grow"></span><span class="muted" id="sc-info"></span></div></div>
<div class="card flat" id="t-sca"></div></div>

<div id="s-storico" class="an-s" style="display:none"><div class="card flat" id="t-sto"></div></div>
</div>
<style>.seg button.on{background:var(--p);color:var(--onp)}#t-cat td.wr{min-width:260px}#t-cat a.ap{text-decoration:none}</style>
"""

JS = r"""
(function(){
function el(i){return document.getElementById(i)}
function esc(s){return ELP.esc(s)}
var INIZ=%INIZIALE%,PORTALE='%PORTALE%',tabCat=null,tabSto=null,tabSca=null,tabRac=null,caricati={},limite=2000,pollR=null;
/* ---- schede ---- */
function scheda(k){document.querySelectorAll('.an-s').forEach(function(d){d.style.display=d.id==='s-'+k?'':'none'});
 document.querySelectorAll('#an-schede button').forEach(function(b){b.classList.toggle('on',b.dataset.s===k)});
 try{history.replaceState(null,'','#'+k)}catch(e){}
 if(k==='catalogo'&&!caricati.cat)catalogo();if(k==='verifica'&&!caricati.ver)verifica();if(k==='storico'&&!caricati.sto)storico();if(k==='scarico'&&!caricati.sca)scarico();
 if(k==='raccolta')raccolta();else if(pollR){clearTimeout(pollR);pollR=null}}
document.getElementById('an-schede').onclick=function(e){var b=e.target.closest('button');if(b)scheda(b.dataset.s)};
/* ---- preferiti: copia il codice ---- */
document.querySelectorAll('[data-copia]').forEach(function(b){b.onclick=function(){var a=el(b.dataset.copia),codice=decodeURIComponent(a.getAttribute('href').replace(/^javascript:/,''));
 var fine=function(){b.textContent='Copiato';setTimeout(function(){b.textContent='Copia il codice'},1800)};
 var testo='javascript:'+codice.replace(/\n\s*/g,'\n');
 if(navigator.clipboard&&window.isSecureContext)navigator.clipboard.writeText(testo).then(fine,function(){prompt('Copia con Ctrl+C:',testo)});
 else{var t=document.createElement('textarea');t.value=testo;document.body.appendChild(t);t.select();try{document.execCommand('copy');fine()}catch(x){prompt('Copia con Ctrl+C:',testo)}t.remove()}}});
/* ---- catalogo ---- */
function colonneCat(){return ELP.tre([
 {k:'localita',n:'Località',cls:'b'},{k:'titolo',n:'Titolo',cls:'wr'},{k:'segnatura',n:'Segnatura'},{k:'fondo',n:'Fondo',cls:'wr'},{k:'conservato',n:'Conservato da'},
 {k:'tipo',n:'Tipo'},{k:'anni',n:'Anni',tipo:'num'},
 {k:'stato',n:'Stato',cls:'cella-a-capo'},{k:'pagine',n:'Pagine',cls:'num'},{k:'importato',n:'Importato',cls:'cella-a-capo'},
 {k:'link',n:'Portale',html:function(r){return '<a class="ap" target="_blank" rel="noopener" href="'+esc(r.link)+'" title="Apri il registro sul portale">↗</a>'}},
 {k:'manifest',n:'Link di scarico',html:function(r){return r.manifest?'<a class="ap" target="_blank" rel="noopener" href="'+esc(r.manifest)+'" title="'+esc(r.manifest)+'">⬇ manifest</a>':'<span class="muted">da ricavare</span>'}}],
 {localita:'in',titolo:'in',segnatura:'in',fondo:'in',conservato:'in',tipo:'par',anni:'par'})}
function filtri(){var p=new URLSearchParams();[['localita','f-loc'],['tipo','f-tipo'],['anno_da','f-da'],['anno_a','f-a'],['stato','f-stato'],['q','f-q']].forEach(function(x){var v=el(x[1]).value.trim();if(v)p.set(x[0],v)});return p}
function selezione(){var r=tabCat?tabCat.scelte():[];el('f-sel').textContent=r.length?r.length+' righe scelte.':'Nessuna riga scelta.';el('f-link').disabled=el('f-coda').disabled=el('f-man').disabled=el('f-scarica').disabled=el('f-aggiungi').disabled=!r.length;return r}
function catalogo(){var p=filtri();p.set('limite',limite);el('f-info').textContent='carico…';
 fetch('/goocr/claude/antenati/catalogo.json?'+p,{credentials:'same-origin'}).then(function(r){return r.json()}).then(function(d){caricati.cat=1;
  var s=d.sommario,cont={};d.righe.forEach(function(r){cont[r.tipo]=(cont[r.tipo]||0)+1});   // per tipo: le righe mostrate, non l'intero catalogo
  var t=Object.keys(cont).sort(function(a,b){return cont[b]-cont[a]}).map(function(k){return k+' '+cont[k]}).join(' · ');
  el('an-somm').textContent=s.totale?s.totale.toLocaleString('it-IT')+' registri · '+s.localita.toLocaleString('it-IT')+' località'+(s.ultimo?' · ultimo import '+s.ultimo:''):'catalogo vuoto';
  el('an-somm').title=(s.archivi||[]).map(function(x){return x.archivio+': '+x.registri.toLocaleString('it-IT')+' registri, letti il '+x.letto}).join('\n');
  el('an-arch').textContent='Archivi nel catalogo: '+(s.archivi||[]).map(function(x){return x.archivio.replace('Archivio di Stato di ','')+' '+x.registri.toLocaleString('it-IT')+' ('+x.letto+')'}).join(' · ');
  var sel=el('f-tipo');if(sel.options.length<2)d.tipi.forEach(function(x){var o=document.createElement('option');o.value=o.textContent=x;sel.appendChild(o)});
  el('t-cat').innerHTML='';
  if(!d.righe.length){el('t-cat').innerHTML='<div class="small muted" style="padding:14px">'+(s.totale?'Nessun registro con questi filtri.':'Il catalogo è vuoto. Raccogli l\'elenco con il preferito «Raccogli catalogo» e caricalo nella scheda «Importa elenco».')+'</div>';el('f-info').textContent='';el('f-tutti').style.display='none';return}
  tabCat=new ElTab(el('t-cat'),{cols:colonneCat(),gruppi:ELP.G,scelta:true,fisse:0,ordina:'localita',conta:null,cambio:selezione});tabCat.dati(d.righe);selezione();
  el('f-info').textContent=d.righe.length.toLocaleString('it-IT')+' righe'+(d.altre?' (ce ne sono altre: restringi i filtri)':'')+(t?' · '+t:'');el('f-tutti').style.display=d.altre?'':'none'})}
el('f-vai').onclick=function(){limite=2000;catalogo()};
['f-loc','f-da','f-a','f-q'].forEach(function(i){el(i).onkeydown=function(e){if(e.key==='Enter'){limite=2000;catalogo()}}});
el('f-tutti').onclick=function(){if(confirm('Caricare tutte le righe? Con un catalogo grande può volerci molto.')){limite=0;catalogo()}};
el('f-csv').onclick=function(){location.href='/goocr/claude/antenati/catalogo.csv?'+filtri()};
var ricavando=false;
/* link di scarico: apre la pagina di ogni registro sul portale DAL SERVER (5 per chiamata, con pausa) e li salva; fine(esito) a lavoro finito */
function ricavaLink(righe,info,fine){var da=righe.filter(function(r){return !r.manifest}),i=0,fatti=0;
 if(!da.length){fine({fatti:0,motivo:''});return}
 (function passo(){if(i>=da.length){fine({fatti:fatti,motivo:''});return}
  var blocco=da.slice(i,i+5);i+=5;info('Ricavo i link… '+Math.min(i,da.length)+' di '+da.length);
  fetch('/goocr/claude/antenati/manifest.json',{method:'POST',credentials:'same-origin',headers:{'Content-Type':'application/json','X-CSRFToken':ELP.csrf()},body:JSON.stringify({arks:blocco.map(function(r){return r.ark})})})
  .then(function(r){return r.json()}).then(function(j){blocco.forEach(function(r){if(j.manifest&&j.manifest[r.ark]){r.manifest=j.manifest[r.ark];fatti++}});
   if(j.motivo&&/mi fermo/.test(j.motivo)){fine({fatti:fatti,motivo:j.motivo});return}
   passo()}).catch(function(e){fine({fatti:fatti,motivo:'errore: '+e.message})})})()}
el('f-man').onclick=function(){if(ricavando)return;var righe=selezione().filter(function(r){return !r.manifest});
 if(!righe.length){el('f-man-i').textContent='Le righe scelte hanno già il link.';return}
 if(righe.length>50&&!confirm('Aprire '+righe.length+' pagine del portale, una alla volta con pausa (circa '+Math.round(righe.length*2.4/60)+' minuti)? Lascia questa pagina aperta.'))return;
 ricavando=true;el('f-man').disabled=true;
 ricavaLink(righe,function(t){el('f-man-i').textContent=t},function(e){ricavando=false;el('f-man').disabled=false;el('f-man-i').textContent=(e.motivo?e.motivo+' · ':'Fatto: ')+e.fatti+' link ricavati.';if(tabCat)tabCat.disegna()})};
/* coda per lo scarico: le righe scelte restano nel browser (localStorage) e la finestra «ricevi» le consegna al preferito sul sito Antenati */
var CODA='elp_coda_scarico';
function codaOra(){var c=[];try{c=JSON.parse(localStorage.getItem(CODA)||'[]')}catch(e){}
 var l={};c.forEach(function(x){l[x.localita||'?']=(l[x.localita||'?']||0)+1});var k=Object.keys(l);
 el('f-coda-ora').textContent=c.length?'In coda adesso: '+c.length+' registri ('+k.slice(0,3).map(function(x){return x+' '+l[x]}).join(', ')+(k.length>3?'…':'')+'). «Metti in coda» li sostituisce, «Aggiungi alla coda» li tiene.':'La coda è vuota.'}
codaOra();window.addEventListener('storage',codaOra);
/* istruzioni: la stessa voce del quaderno che legge l'agente (api/istruzioni), scritta in un posto solo */
el('an-come').addEventListener('toggle',function(){if(!this.open||this.dataset.ok)return;var d=this;
 fetch('/goocr/claude/api/istruzioni?argomento=scarico_antenati',{credentials:'same-origin'}).then(function(r){return r.json()}).then(function(j){
  if(j.errore){el('an-come-t').textContent=j.errore;return}d.dataset.ok=1;var t=el('an-come-t'),i=j.istruzioni||{};t.textContent='';t.className='';
  function lista(tit,a,tag){if(!a||!a.length)return;var h=document.createElement('b');h.textContent=tit;t.appendChild(h);var o=document.createElement(tag);o.style.cssText='margin:2px 0 8px 18px;line-height:1.5';
   a.forEach(function(x){var li=document.createElement('li');li.textContent=x;o.appendChild(li)});t.appendChild(o)}
  lista('Passi',i.passi_persona||i.passi,'ol');lista('Da sapere',i.trappole_persona||i.trappole,'ul')})});
/* aggiungi=true: in fondo alla coda che c'è, senza doppioni (conta il codice Antenati). Ritorna {coda, nuovi, gia} o null se il browser non salva */
window.elpMettiInCoda=function(scelti,aggiungi){var c=[];if(aggiungi){try{c=JSON.parse(localStorage.getItem(CODA)||'[]')}catch(e){}if(!Array.isArray(c))c=[]}
 var ci={};c.forEach(function(x){ci[x.ark]=1});var n=0;scelti.forEach(function(x){if(!ci[x.ark]){ci[x.ark]=1;c.push(x);n++}});
 try{localStorage.setItem(CODA,JSON.stringify(c))}catch(e){return null}codaOra();return {coda:c,nuovi:n,gia:scelti.length-n}};
el('f-scarica').onclick=function(){metti(false)};el('f-aggiungi').onclick=function(){metti(true)};
function metti(aggiungi){var r=selezione();if(!r.length)return;
 var es=elpMettiInCoda(r.map(function(x){return {ark:x.ark,tit:x.titolo,seg:x.segnatura,fondo:x.fondo,conservato:x.conservato,localita:x.localita}}),aggiungi);
 if(!es){el('f-man-i').textContent='Il browser non permette di salvare la coda: usa «Prepara la coda di scarico».';return}
 var coda=es.coda;el('f-man-i').innerHTML=(aggiungi?'Aggiunti '+es.nuovi+(es.gia?' ('+es.gia+' c\'erano già)':'')+': ':'')+'<b>'+coda.length+' registri in coda</b> (circa 1,3 MB a pagina: un indice ha 5-15 pagine, un registro anche 200; il numero vero lo dà «Conta pagine» nel preferito). Ora apri <a href="https://antenati.cultura.gov.it/" target="_blank" rel="noopener">Antenati</a>, clicca il preferito «Scarica registri» e premi «Collega elParet».'};
el('f-link').onclick=function(){var t=selezione().map(function(r){return r.link}).join('\n');
 if(navigator.clipboard&&window.isSecureContext)navigator.clipboard.writeText(t).then(function(){el('f-info').textContent='Link copiati.'});else prompt('Copia con Ctrl+C:',t)};
el('f-coda').onclick=function(){var r=selezione();if(!r.length)return;
 var coda={da:'elParet',quando:new Date().toISOString(),coda:r.map(function(x){return {ark:x.ark,tit:x.titolo,seg:x.segnatura,fondo:x.fondo,manifest:x.manifest||''}})};
 var a=document.createElement('a');a.href=URL.createObjectURL(new Blob([JSON.stringify(coda,null,1)],{type:'application/json'}));a.download='coda_scarico_antenati_'+new Date().toISOString().slice(0,10)+'.json';
 document.body.appendChild(a);a.click();a.remove();el('f-info').textContent='File della coda salvato: nel preferito «Scarica registri» premi Importa e scegli questo file.'};
/* ---- importa ---- */
function invia(fd){el('i-esito').textContent='importo…';
 fetch('/goocr/claude/antenati/importa.json',{method:'POST',credentials:'same-origin',headers:{'X-CSRFToken':ELP.csrf()},body:fd}).then(function(r){return r.json().then(function(j){return [r.ok,j]})}).then(function(x){
  if(!x[0]){el('i-esito').innerHTML='<span style="color:#d93025">'+esc(x[1].errore||'errore')+'</span>';return}
  var j=x[1];el('i-esito').innerHTML='<b>'+j.nuovi.toLocaleString('it-IT')+'</b> nuovi, '+j.aggiornati.toLocaleString('it-IT')+' aggiornati'+(j.scartati?', '+j.scartati+' righe scartate':'')+'.';
  caricati={};el('i-file').value='';el('i-testo').value='';ricontaSommario()}).catch(function(e){el('i-esito').textContent='errore: '+e.message})}
el('i-vai').onclick=function(){var f=el('i-file').files;if(!f.length){el('i-esito').textContent='Scegli un file.';return}var fd=new FormData();for(var i=0;i<f.length;i++)fd.append('file',f[i]);invia(fd)};
el('i-vai2').onclick=function(){var t=el('i-testo').value.trim();if(!t){el('i-esito').textContent='Il testo è vuoto.';return}var fd=new FormData();fd.append('testo',t);invia(fd)};
function ricontaSommario(){fetch('/goocr/claude/antenati/catalogo.json?limite=1',{credentials:'same-origin'}).then(function(r){return r.json()}).then(function(d){var s=d.sommario;
 el('an-somm').textContent=s.totale?s.totale.toLocaleString('it-IT')+' registri · '+s.localita.toLocaleString('it-IT')+' località'+(s.ultimo?' · ultimo import '+s.ultimo:''):'catalogo vuoto'})}
el('n-vai').onclick=function(){el('n-esito').textContent='lavoro…';
 fetch('/goocr/claude/antenati/rianalizza.json',{method:'POST',credentials:'same-origin',headers:{'X-CSRFToken':ELP.csrf()}}).then(function(r){return r.json()}).then(function(j){el('n-esito').textContent=j.cambiate.toLocaleString('it-IT')+' righe cambiate.';caricati.cat=0;ricontaSommario()})};
el('p-vai').onclick=function(){el('p-esito').textContent='provo…';
 fetch('/goocr/claude/antenati/prova.json',{method:'POST',credentials:'same-origin',headers:{'X-CSRFToken':ELP.csrf()}}).then(function(r){return r.json()}).then(function(j){
  el('p-esito').innerHTML='<b>'+(j.codice==null?'nessuna risposta':'risposta '+j.codice)+'</b> · '+esc(j.messaggio)+(j.quando?' ('+esc(j.quando)+')':'')})};
/* ---- raccolta dal portale ---- */
var ultimaR=null;
function secs(n){return n>=3600?Math.floor(n/3600)+' h '+Math.round(n%3600/60)+' min':n>=60?Math.round(n/60)+' min':n+' s'}
function raccolta(){fetch('/goocr/claude/antenati/raccolta/stato.json',{credentials:'same-origin'}).then(function(r){return r.json()}).then(function(d){
 var a=d.attiva;ultimaR=a;var box=el('r-stato'),inCorso=a&&a.stato==='in_corso';
 el('r-ferma').disabled=!inCorso;el('r-avvia').disabled=!!inCorso;
 el('r-riprendi').style.display=a&&(a.stato==='fermata'||a.stato==='errore'||a.stato==='interrotta')?'':'none';
 if(!a){box.style.display='none'}else{box.style.display='';
  var pct=a.unita?Math.round(100*(a.idx+(a.pagine_unita?Math.min(1,(a.pagina-1)/a.pagine_unita):0))/a.unita):0;if(a.stato==='finita')pct=100;
  var nomi={in_corso:'in corso',fermata:'fermata',finita:'finita',errore:'errore',interrotta:'interrotta (nessun battito da '+secs(a.ferma_da)+')'};
  box.innerHTML='<div class="row wrap" style="gap:14px;align-items:center"><b>Raccolta del '+esc(a.creata)+' · '+esc(nomi[a.stato]||a.stato)+'</b><span class="small muted">'+esc(a.utente)+'</span></div>'
   +'<div class="prog" style="margin:6px 0"><div style="width:'+pct+'%"></div></div>'
   +'<div class="small">Unità <b>'+Math.min(a.idx+1,a.unita)+' di '+a.unita+'</b>'+(a.corrente?' · adesso: <b>'+esc(a.corrente)+'</b>':'')+(a.pagine_unita?' · pagina '+a.pagina+' di '+a.pagine_unita+' ('+a.tot_unita.toLocaleString('it-IT')+' registri)':'')+'</div>'
   +'<div class="small" style="margin-top:2px"><b>'+a.visti.toLocaleString('it-IT')+'</b> registri letti · <b>'+a.nuovi.toLocaleString('it-IT')+'</b> nuovi · '+a.aggiornati.toLocaleString('it-IT')+' già noti · '+a.richieste.toLocaleString('it-IT')+' richieste · pausa '+a.pausa+' s</div>'
   +(a.stato==='errore'||a.stato==='interrotta'?'<div class="small" style="color:#d93025;margin-top:2px">'+esc(a.messaggio)+'</div>':'<div class="small muted" style="margin-top:2px">'+esc(a.messaggio)+'</div>')}
 el('t-rac').innerHTML='';
 if(d.storia.length>1||(d.storia.length===1&&!inCorso)){tabRac=new ElTab(el('t-rac'),{cols:ELP.tre([{k:'creata',n:'Avviata'},{k:'utente',n:'Chi'},{k:'unita',n:'Unità',cls:'num'},{k:'pausa',n:'Pausa s',cls:'num'},
  {k:'stato',n:'Stato'},{k:'visti',n:'Letti',cls:'num'},{k:'nuovi',n:'Nuovi',cls:'num'},{k:'richieste',n:'Richieste',cls:'num'},{k:'messaggio',n:'Ultimo messaggio',cls:'wr muted'}],
  {creata:'in',utente:'in',unita:'in',pausa:'par'}),gruppi:ELP.G,fisse:0,ordina:'creata',dir:-1});tabRac.dati(d.storia.map(function(x){return Object.assign({id:String(x.pk)},x)}))}
 if(pollR){clearTimeout(pollR);pollR=null}
 if(el('s-raccolta').style.display!=='none')pollR=setTimeout(raccolta,inCorso?4000:15000);
 if(inCorso&&caricati.cat)caricati.cat=0})}
el('r-miei').onclick=function(){fetch('/goocr/claude/antenati/comuni.json',{credentials:'same-origin'}).then(function(r){return r.json()}).then(function(d){el('r-com').value=d.comuni.join('\n');stimaR()})};
function stimaR(){var n=el('r-com').value.split('\n').filter(function(x){return x.trim()}).length,da=+el('r-da').value,a=+el('r-a').value||da,p=parseFloat(el('r-pausa').value)||1.5,y=da?Math.max(0,a-da+1):0;
 var t=[],na=el('r-arch').value.split('\n').filter(function(x){return x.trim()}).length;if(na)t.push(na+' archivi');if(n)t.push(n+' comuni');if(y)t.push(y+' anni');
 if(el('r-tutto').checked){var h=Math.ceil(19751*(p+1.2)/3600);el('r-stima').textContent='Tutto il portale: 19.751 richieste da cento registri, circa '+h+' ore con pausa '+p+' s. Puoi fermarla e riprenderla.';return}
 el('r-stima').textContent=t.length?'Unità: '+t.join(' + ')+'. Ogni richiesta dura circa '+(p+1).toFixed(1)+' s; un anno ha in media 150-200 pagine, un comune di solito poche.':''}
['r-com','r-da','r-a','r-pausa'].forEach(function(i){el(i).oninput=stimaR});el('r-tutto').onchange=stimaR;el('r-arch').oninput=stimaR;
el('r-lomb').onclick=function(){el('r-arch').value=['Bergamo','Brescia','Como','Cremona','Mantova','Milano','Sondrio'].map(function(c){return 'Archivio di Stato di '+c}).join('\n');stimaR()};
function postR(u,o){return fetch('/goocr/claude/antenati/raccolta/'+u,{method:'POST',credentials:'same-origin',headers:{'Content-Type':'application/json','X-CSRFToken':ELP.csrf()},body:JSON.stringify(o||{})}).then(function(r){return r.json().then(function(j){return [r.ok,j]})})}
el('r-avvia').onclick=function(){var da=el('r-da').value.trim(),a=el('r-a').value.trim();
 if(da&&!a)el('r-a').value=a=da;
 var tutto=el('r-tutto').checked,anni=da?(+a-+da+1):0;if(tutto&&!confirm('Leggere l\'intero portale (circa 1,97 milioni di registri) richiede molte ore di richieste, una alla volta e con pausa. Avviare?'))return;
 if(!tutto&&anni>5&&!confirm('Percorrere '+anni+' anni può richiedere molte ore di richieste al portale (una alla volta, con pausa). Avviare?'))return;
 el('r-msg').textContent='avvio…';
 postR('avvia.json',{archivi:el('r-arch').value,comuni:el('r-com').value,anno_da:da,anno_a:a,pausa:el('r-pausa').value,tutto:tutto}).then(function(x){if(!x[0]){el('r-msg').innerHTML='<span style="color:#d93025">'+esc(x[1].errore||'errore')+'</span>';return}el('r-msg').textContent='';raccolta()})};
el('r-ferma').onclick=function(){postR('ferma.json').then(function(){el('r-msg').textContent='Mi fermo alla fine del passo in corso (qualche secondo).';raccolta()})};
el('r-riprendi').onclick=function(){if(!ultimaR)return;postR('riprendi.json',{pk:ultimaR.pk}).then(function(x){if(!x[0]){el('r-msg').innerHTML='<span style="color:#d93025">'+esc(x[1].errore||'errore')+'</span>';return}el('r-msg').textContent='';raccolta()})};
/* ---- scarico e storico ---- */
function scarico(){fetch('/goocr/claude/antenati/scarico.json',{credentials:'same-origin'}).then(function(r){return r.json()}).then(function(d){caricati.sca=1;
 el('sc-info').textContent=d.in_corso?'scarico dal server in corso':'';el('t-sca').innerHTML='';
 if(!d.righe.length){el('t-sca').innerHTML='<div class="small muted" style="padding:14px">La cartella del lotto è vuota: nessuno zip scaricato o caricato.</div>';return}
 tabSca=new ElTab(el('t-sca'),{cols:ELP.trePos([{k:'file',n:'File',cls:'b'},{k:'origine',n:'Origine'},{k:'mb',n:'MB',cls:'num'},{k:'esito',n:'Esito',cls:'wr'}],1,1),gruppi:ELP.G,fisse:0,ordina:'file'});tabSca.dati(d.righe)})}
function storico(){fetch('/goocr/claude/antenati/storico.json',{credentials:'same-origin'}).then(function(r){return r.json()}).then(function(d){caricati.sto=1;el('t-sto').innerHTML='';
 if(!d.righe.length){el('t-sto').innerHTML='<div class="small muted" style="padding:14px">Nessun import ancora.</div>';return}
 tabSto=new ElTab(el('t-sto'),{cols:ELP.tre([{k:'quando',n:'Quando'},{k:'utente',n:'Chi'},{k:'origine',n:'Origine'},{k:'nome',n:'File',cls:'wr'},{k:'ricevuti',n:'Ricevuti',cls:'num'},{k:'nuovi',n:'Nuovi',cls:'num'},{k:'aggiornati',n:'Aggiornati',cls:'num'},{k:'scartati',n:'Scartati',cls:'num'}],
  {quando:'in',utente:'in',origine:'par',nome:'par'}),gruppi:ELP.G,fisse:0,ordina:'quando',dir:-1});tabSto.dati(d.righe)})}
%VERIFICA_JS%
var h=(location.hash||'').slice(1);scheda(['installa','raccolta','catalogo','verifica','importa','scarico','storico'].indexOf(h)>=0?h:INIZ);
if(INIZ==='installa'||h!=='catalogo')ricontaSommario();
})();
"""
