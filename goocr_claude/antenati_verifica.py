"""elParet: verifica del catalogo di Antenati contro i documenti già in elParet: registri nuovi e pagine mancanti.

Per ogni registro del catalogo cerca i documenti di elParet che lo corrispondono e dice:
- «nuovo»: su Antenati c'è, in elParet no;
- «completo» / «mancano N pagine» / «più pagine»: presente, con le pagine confrontate. Le pagine attese vengono da Antenati quando sono note
  (tot_pagine: le conta il preferito sul sito, che è l'unico a poter leggere il manifest; si completano anche a ogni scarico) e altrimenti dal nome
  dello zip da cui il documento è stato importato («…_pag1-27»: pagine che il registro aveva allora). In quel caso si scopre solo un'importazione incompleta;
  per accorgersi di pagine aggiunte dopo da Antenati serve il conteggio dal preferito;
- «solo in elParet»: documento che sembra di Antenati ma non ha un registro corrispondente nel catalogo.

L'abbinamento non ha una chiave sicura (i documenti importati finora non portano l'ark): si fa per comune (parole del nome, anche la forma «oggi …»),
tipo, variante (indice, processetti, allegati) e anni. Dai nuovi import il documento porta anche il link Antenati nei metadati e l'abbinamento
diventa esatto. Tutto dal database: niente richieste al portale."""
import re
from datetime import timedelta

from django.contrib.auth.decorators import login_required
from django.db.models import Count, Q
from django.http import JsonResponse
from django.utils import timezone

from .antenati_catalogo import PORTALE, _VUOTE, _RX_ARK, _senza_parentesi, anni_da_testo, norm, tipo_da_testo

_RX_PAG = re.compile(r'_pag(\d+)-(\d+)')


def _parole(s):
    p = frozenset(x for x in norm(_senza_parentesi(s)).split() if x not in _VUOTE and len(x) > 2 and x != 'e')
    return p or frozenset(norm(_senza_parentesi(s)).split())


def luoghi(s):
    """Le forme in cui un comune può comparire: «Gardone (oggi Gardone Val Trompia)» -> {gardone} e {gardone, trompia}."""
    s = str(s or '')
    forme = [_parole(s)]
    for m in re.findall(r'\(([^)]*)\)', s):
        m = re.sub(r'^\s*(oggi|già|ora)\s+', '', m.strip(), flags=re.I)
        if len(m) > 2 and 'provincia' not in m.lower():
            forme.append(_parole(m))
    return [f for f in forme if f]


def variante(testo):
    """Ciò che distingue registri con lo stesso comune, tipo e anni: indice, processetti, allegati, seconda copia (si combinano)."""
    t = norm(testo)
    v = []
    if re.search(r'\bindic[ei]\b', t):
        v.append('indice')
    if 'processett' in t:
        v.append('processetti')
    if 'allegat' in t:
        v.append('allegati')
    if 'seconda copia' in t:
        v.append('copia2')
    return '+'.join(v)


def _anni(da, a):
    return (da, a or da) if da else None


# ---------------------------------------------------------------- documenti di elParet
def indice_documenti(user):
    """Documenti dell'utente con ciò che serve all'abbinamento: comune, tipo, variante, anni, pagine presenti e attese dal nome dello zip."""
    from core.models import Document, DocumentMetadata
    from .archivio import _documenti
    # distinct: _documenti unisce le tabelle di condivisione e senza distinct ogni pagina verrebbe contata più volte
    docs = list(_documenti(user).annotate(n=Count('parts', distinct=True)).values('pk', 'name', 'project__name', 'n'))
    ark = {}
    for d, v in DocumentMetadata.objects.filter(key__name='Link Antenati', document__in=[x['pk'] for x in docs]).values_list('document_id', 'value'):
        m = _RX_ARK.search(re.sub(r'.*/', '', str(v))) if v else None
        if m:
            ark[d] = m.group(0)
    risultato = []
    for d in docs:
        nome = d['name'] or ''
        da, a = anni_da_testo(nome)
        p = _RX_PAG.search(nome)
        y = re.search(r'\b(1[5-9]\d{2}|20\d{2})\b', nome.replace('_', ' '))
        prefisso = _parole(nome.replace('_', ' ')[:y.start()]) if y and y.start() > 2 else frozenset()   # «Lumezzane Pieve» in «Lumezzane_Pieve_1806_…»
        risultato.append({'id': d['pk'], 'nome': nome, 'comune': d['project__name'] or '', 'luoghi': luoghi(d['project__name'] or ''), 'luogo_nome': prefisso,
                          'tipo': tipo_da_testo(nome), 'variante': variante(nome), 'anni': _anni(da, a), 'parti': d['n'],
                          'attese': int(p.group(2)) - int(p.group(1)) + 1 if p else None, 'ark': ark.get(d['pk'])})
    return risultato


def _luogo_ok(r, d):
    """Il luogo del registro (forma principale, es. «Lumezzane Pieve») è compatibile con quello del documento: l'uno contiene l'altro."""
    principale = r['forme'][0]
    if d['luogo_nome']:
        return principale <= d['luogo_nome'] or d['luogo_nome'] <= principale
    return any(principale <= f or f <= principale for f in d['luoghi'])


def _abbina(r, docs_comune, per_ark):
    """Documenti che corrispondono al registro r (dict con ark, tipo, variante, anni): per ark se c'è, altrimenti per tipo, variante e anni."""
    esatti = per_ark.get(r['ark'])
    if esatti:
        return esatti, 'ark'
    return [d for d in docs_comune if d['tipo'] == r['tipo'] and d['variante'] == r['variante'] and d['anni'] and d['anni'] == r['anni'] and _luogo_ok(r, d)], 'nome'


def _stato(r, trovati):
    """(stato, pagine in elParet, pagine attese, da dove sono attese)."""
    if not trovati:
        return 'nuovo', 0, r['tot'], 'antenati' if r['tot'] else ''
    parti = sum(d['parti'] for d in trovati)
    if r['tot']:
        attese, fonte = r['tot'], 'antenati'
    elif all(d['attese'] for d in trovati):
        attese, fonte = sum(d['attese'] for d in trovati), 'zip'
    else:
        return 'da verificare', parti, None, ''
    if parti == attese:
        return 'completo', parti, attese, fonte
    return ('mancano pagine' if parti < attese else 'più pagine'), parti, attese, fonte


def _righe_catalogo(comune):
    """I registri del catalogo che corrispondono a un comune di elParet (parole del nome, anche nella forma «oggi …»)."""
    from .models import RegistroAntenati
    forme = luoghi(comune)
    if not forme:
        return []
    parola = max(set().union(*forme), key=len)
    qs = RegistroAntenati.objects.filter(localita__icontains=parola).order_by('anno_da', 'tipo', 'ark')
    risultato = []
    for o in qs.iterator(chunk_size=3000):
        if any(f in forme for f in luoghi(o.localita)):
            testo = f'{o.titolo} {o.fondo}'
            risultato.append({'ark': o.ark, 'forme': luoghi(o.localita), 'localita': o.localita, 'titolo': o.titolo, 'segnatura': o.segnatura, 'fondo': o.fondo, 'tipo': o.tipo,
                              'variante': variante(testo), 'anni': _anni(o.anno_da, o.anno_a), 'tot': o.tot_pagine, 'creato': o.creato,
                              'manifest': o.manifest, 'conservato': o.conservato})
    return risultato


def verifica_comune(comune, docs):
    """Righe di confronto per un comune: i registri del catalogo con il loro stato, più i documenti di elParet senza registro."""
    mie = [d for d in docs if d['comune'] == comune]
    per_ark = {}
    for d in mie:
        if d['ark']:
            per_ark.setdefault(d['ark'], []).append(d)
    righe, usati = [], set()
    for r in _righe_catalogo(comune):
        trovati, come = _abbina(r, mie, per_ark)
        usati.update(d['id'] for d in trovati)
        stato, parti, attese, fonte = _stato(r, trovati)
        righe.append({**r, 'trovati': trovati, 'come': come if trovati else '', 'stato': stato, 'parti': parti, 'attese': attese, 'fonte': fonte})
    for d in mie:
        if d['id'] not in usati and d['tipo'] and d['anni']:
            righe.append({'ark': '', 'localita': comune, 'titolo': d['nome'], 'segnatura': '', 'fondo': '', 'tipo': d['tipo'], 'variante': d['variante'],
                          'anni': d['anni'], 'tot': None, 'creato': None, 'manifest': '', 'conservato': '', 'trovati': [d], 'come': '', 'stato': 'solo in elParet',
                          'parti': d['parti'], 'attese': d['attese'], 'fonte': 'zip' if d['attese'] else ''})
    return righe


def _anni_txt(a):
    return '' if not a else (str(a[0]) if a[0] == a[1] else f'{a[0]}-{a[1]}')


def _riga_json(r, giorni_novita):
    attese, parti = r['attese'], r['parti']
    return {'id': r['ark'] or f"d{r['trovati'][0]['id']}", 'ark': r['ark'], 'localita': r['localita'], 'titolo': r['titolo'], 'segnatura': r['segnatura'],
            'fondo': r['fondo'], 'conservato': r['conservato'], 'tipo': r['tipo'] or '(nessuno)', 'variante': r['variante'], 'anni': _anni_txt(r['anni']),
            'documenti': ' · '.join(d['nome'] for d in r['trovati']), 'documento': r['trovati'][0]['id'] if r['trovati'] else '', 'come': r['come'],
            'stato': r['stato'], 'pagine_elparet': parti if r['trovati'] else '', 'pagine_antenati': r['tot'] or '',
            'mancano': (attese - parti) if (attese and r['trovati'] and attese > parti) else '', 'fonte': {'antenati': 'Antenati', 'zip': 'zip importato'}.get(r['fonte'], ''),
            'comparso': timezone.localtime(r['creato']).strftime('%Y-%m-%d') if r['creato'] else '',
            'novita': 'sì' if r['creato'] and r['creato'] >= timezone.now() - timedelta(days=giorni_novita) else '',
            'manifest': r['manifest'], 'link': f'{PORTALE}/ark:/12657/{r["ark"]}' if r['ark'] else ''}


@login_required
def panoramica_json(request):
    """Una riga per comune di elParet: quanti registri ha Antenati, quanti ne ha elParet, nuovi, con pagine mancanti."""
    docs = indice_documenti(request.user)
    comuni = sorted({d['comune'] for d in docs if d['comune']})
    righe = []
    for c in comuni:
        v = verifica_comune(c, docs)
        conta = lambda *s: sum(1 for r in v if r['stato'] in s)
        su_antenati = sum(1 for r in v if r['ark'])
        righe.append({'id': c, 'comune': c, 'documenti': sum(1 for d in docs if d['comune'] == c), 'antenati': su_antenati, 'nuovi': conta('nuovo'),
                      'completi': conta('completo'), 'mancano': conta('mancano pagine'), 'piu': conta('più pagine'), 'da_verificare': conta('da verificare'),
                      'solo_elparet': conta('solo in elParet'), 'pagine_mancanti': sum((r['attese'] - r['parti']) for r in v if r['stato'] == 'mancano pagine'),
                      'catalogo': 'sì' if su_antenati else 'non raccolto'})
    return JsonResponse({'righe': righe})


@login_required
def verifica_json(request):
    comune = request.GET.get('comune') or ''
    stato = request.GET.get('stato') or ''
    try:
        novita = int(request.GET.get('novita') or 30)
    except ValueError:
        novita = 30
    docs = indice_documenti(request.user)
    if not any(d['comune'] == comune for d in docs):
        return JsonResponse({'errore': 'comune non trovato tra i tuoi progetti', 'righe': []}, status=400)
    v = verifica_comune(comune, docs)
    righe = [_riga_json(r, novita) for r in v if not stato or r['stato'] == stato]
    righe.sort(key=lambda x: (x['anni'] or '9999', x['tipo'], x['titolo']))
    conteggi = {}
    for r in v:
        conteggi[r['stato']] = conteggi.get(r['stato'], 0) + 1
    return JsonResponse({'righe': righe, 'conteggi': conteggi, 'comune': comune})


@login_required
def conteggio_json(request):
    """Il preferito (sul sito Antenati) ha letto il manifest di un registro: salva il numero di pagine."""
    import json
    from django.http import Http404
    from .models import RegistroAntenati
    if request.method != 'POST':
        raise Http404
    try:
        d = json.loads(request.body or b'{}')
        ark, tot = str(d.get('ark') or ''), int(d.get('tot'))
    except (ValueError, TypeError):
        return JsonResponse({'errore': 'dati non validi'}, status=400)
    if not _RX_ARK.match(ark) or not 1 <= tot <= 5000:
        return JsonResponse({'errore': 'dati non validi'}, status=400)
    return JsonResponse({'aggiornati': RegistroAntenati.objects.filter(ark=ark).update(tot_pagine=tot)})
