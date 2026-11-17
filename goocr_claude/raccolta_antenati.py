"""elParet: raccolta dell'elenco dei registri direttamente dal portale Antenati.

Come funziona. La ricerca registri del portale (/search-registry/) risponde al server di elParet se questo si dichiara
(User-Agent «elParet, uso personale di ricerca»); robots.txt non vieta nulla (verificato il 17/11/2026) e la paginazione non ha
limiti (pagina 187 di 187 per il solo 1866: 18.650 registri). Parametri usati: localita, anno_inizio e anno_fine, s_size=100, s_page.
La ricerca non elenca nulla senza un criterio, quindi si percorrono «unità»: un comune, un anno (copre tutte le località; un registro
che copre più anni compare più volte e viene riconosciuto dall'ark), un archivio (filtro s_facet_query=conservatore_s:"Archivio di Stato di X")
oppure tutto il portale (localita=*: 1.975.005 registri il 17/11/2026). Lombardia = 7 archivi, circa 235.000 registri (verificato il 17/11/2026).

Buona educazione verso il sito: una richiesta alla volta, pausa tra le richieste (mai sotto 1 secondo, di solito 1,5), stop
al primo rifiuto (403/429) e dopo 5 errori di seguito. Il lavoro va a passi brevi (25 richieste o 45 secondi) e si rimette in coda da
solo: non occupa il worker per ore, sopravvive ai riavvii, si ferma con il pulsante e riprende da dove era. Lo stato è nel
database (RaccoltaAntenati). Un solo passo alla volta, con un blocco in cache."""
import html as _html
import logging
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import timedelta

from django.core.cache import cache
from django.utils import timezone

from .antenati_catalogo import PORTALE, analizza, pulisci_conservato, salva

log = logging.getLogger('goocr')
UA = 'Mozilla/5.0 (elParet, uso personale di ricerca)'
PER_PAGINA = 100
PASSO_RICHIESTE, PASSO_SECONDI = 25, 45
PAUSA_MIN = 1.0
OBSOLETA = 180                  # secondi senza battito: la raccolta risulta interrotta (si può riprendere)
BLOCCO = 'elparet:raccolta:blocco'


class Rifiutato(Exception):
    pass


def url_unita(unita, pagina):
    base = {'localita': lambda v: {'localita': v},
            'anno': lambda v: {'anno_inizio': v, 'anno_fine': v},
            'archivio': lambda v: {'localita': '*', 's_facet_query': f'conservatore_s:"{v}"'},   # filtro «Archivio» del portale
            'tutto': lambda v: {'localita': '*'}}[unita['t']](unita['v'])   # «*» elenca l'intero portale (1.975.005 il 17/11/2026)
    return f'{PORTALE}/search-registry/?' + urllib.parse.urlencode({**base, 's_size': PER_PAGINA, 's_page': pagina})


def scarica(url):
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers={'User-Agent': UA}), timeout=60) as r:
            return r.read().decode('utf-8', 'replace')
    except urllib.error.HTTPError as e:
        if e.code in (403, 429):
            raise Rifiutato(f'il portale ha rifiutato la richiesta ({e.code}): riprova più tardi')
        raise


def _testo(h):
    h = re.sub(r'<script.*?</script>|<style.*?</style>', ' ', h, flags=re.S)
    return re.sub(r'\s+', ' ', _html.unescape(re.sub(r'<[^>]+>', ' ', h)).replace('\xa0', ' ')).strip()


def leggi(h, localita_ricerca=''):
    """HTML di una pagina di risultati -> (registri, totale dichiarato). Ogni risultato è un <li class="search-item">."""
    m = re.search(r'Nuova ricerca\s*([\d.]+)\s+risultati', _testo(h))   # con «*» la pagina è grande: il totale arriva dopo 200 KB
    totale = int(m.group(1).replace('.', '')) if m else 0
    registri = []
    for parte in re.split(r'<li[^>]*class="search-item"', h)[1:]:
        parte = parte.split('</li>')[0]
        a = re.search(r'an_ua\d+', parte)
        if not a:
            continue
        t = _testo(parte)
        m = re.search(r'Registro:\s*(.+?)\s*Segnatura attuale:\s*(\S+)\s*(.+?)\s*Conservato da:?\s*(.*)$', t)
        if m:
            titolo, seg, fondo, cons = m.group(1), m.group(2), m.group(3), pulisci_conservato(m.group(4))
        else:
            titolo, seg, fondo, cons = t[:120], '', '', ''
        pezzi = [x.strip() for x in fondo.split('>') if x.strip()]
        luogo = pezzi[-1] if len(pezzi) > 1 else ''
        registri.append(analizza({'ark': a.group(0), 'titolo': titolo[:300], 'segnatura': seg[:100],
                                  'fondo': ' > '.join(pezzi[:-1]) if luogo else fondo[:300], 'localita': luogo[:150] or localita_ricerca,
                                  'conservato': cons[:200], 'testo': t[:480]}))
    return registri, totale


def crea_unita(comuni, anno_da=None, anno_a=None, tutto=False, archivi=()):
    if tutto:
        return [{'t': 'tutto', 'v': 'tutto il portale'}]
    unita = [{'t': 'archivio', 'v': a} for a in dict.fromkeys(x.strip() for x in archivi if x.strip())]
    unita += [{'t': 'localita', 'v': c} for c in dict.fromkeys(x.strip() for x in comuni if x.strip())]
    if anno_da:
        unita += [{'t': 'anno', 'v': y} for y in range(anno_da, (anno_a or anno_da) + 1)]
    return unita


def avvia(utente, unita, pausa=1.5):
    """Crea la raccolta e mette in coda il primo passo. Una sola raccolta in corso alla volta."""
    from .models import ImportAntenati, RaccoltaAntenati
    if RaccoltaAntenati.objects.filter(stato='in_corso').exclude(aggiornata__lt=timezone.now() - timedelta(seconds=OBSOLETA)).exists():
        raise ValueError('c\'è già una raccolta in corso: fermala o aspetta che finisca')
    if not unita:
        raise ValueError('scrivi almeno un comune o un intervallo di anni')
    imp = ImportAntenati.objects.create(utente=getattr(utente, 'username', '')[:150], origine='portale',
                                        nome=f'{len(unita)} unità: ' + ', '.join(str(u['v']) for u in unita[:4]) + ('…' if len(unita) > 4 else ''))
    r = RaccoltaAntenati.objects.create(utente=imp.utente, unita=unita, pausa=max(PAUSA_MIN, float(pausa)), import_id=imp.pk,
                                        messaggio='avviata')
    accoda(r.pk)
    return r


def accoda(pk):
    from .tasks import raccolta_antenati
    raccolta_antenati.apply_async(args=[pk], queue='low-priority', countdown=1)


def riprendi(r):
    r.stato, r.richiesta_stop, r.errori, r.messaggio, r.fine = 'in_corso', False, 0, 'ripresa', None
    r.save()
    accoda(r.pk)


CAMPI_PASSO = ['stato', 'idx', 'pagina', 'tot_unita', 'richieste', 'visti', 'nuovi', 'aggiornati', 'errori', 'messaggio', 'fine', 'aggiornata']


def _salva(r):
    """Salva lo stato del passo SENZA riscrivere richiesta_stop (il pulsante «Ferma» la imposta da un altro processo: un salvataggio
    completo la cancellerebbe) e senza ricreare la riga se nel frattempo è stata cancellata (update_fields fallisce)."""
    r.aggiornata = timezone.now()
    r.save(update_fields=CAMPI_PASSO)


def passo(pk):
    """Un passo breve. Restituisce True se bisogna rimettere in coda il passo successivo."""
    from .models import ImportAntenati, RaccoltaAntenati
    if not cache.add(BLOCCO, pk, PASSO_SECONDI + 60):
        return False                                   # un altro passo è già in corso
    try:
        r = RaccoltaAntenati.objects.get(pk=pk)
        t0, fatte = time.time(), 0
        while r.stato == 'in_corso' and fatte < PASSO_RICHIESTE and time.time() - t0 < PASSO_SECONDI:
            if RaccoltaAntenati.objects.filter(pk=pk, richiesta_stop=True).exists():
                r.stato, r.messaggio = 'fermata', 'fermata'
                break
            if r.idx >= len(r.unita):
                r.stato, r.fine = 'finita', timezone.now()
                r.messaggio = r.messaggio if r.messaggio.startswith('finita') else 'finita'
                break
            u = r.unita[r.idx]
            try:
                registri, totale = leggi(scarica(url_unita(u, r.pagina)), str(u['v']) if u['t'] == 'localita' else '')
            except Rifiutato as e:
                r.stato, r.messaggio = 'errore', str(e)
                break
            except Exception as e:
                r.errori += 1
                r.messaggio = f'errore {r.errori}: {type(e).__name__}: {e}'[:300]
                if r.errori >= 5:
                    r.stato = 'errore'
                    break
                _salva(r)
                time.sleep(5 * r.errori)
                continue
            r.errori = 0
            if r.pagina == 1:
                r.tot_unita = totale
            n, a = salva(registri, r.import_id)
            r.richieste += 1
            r.visti += len(registri)
            r.nuovi += n
            r.aggiornati += a
            if len(registri) < PER_PAGINA or (r.tot_unita and r.pagina * PER_PAGINA >= r.tot_unita):
                if u['t'] == 'tutto':
                    r.messaggio = f'finita: {r.visti:,} registri letti su {r.tot_unita:,} dichiarati dal portale'.replace(',', '.')
                r.idx, r.pagina, r.tot_unita = r.idx + 1, 1, 0
            else:
                r.pagina += 1
            if r.idx < len(r.unita) or u['t'] != 'tutto':
                r.messaggio = f'{u["t"]} {u["v"]}'
            _salva(r)
            fatte += 1
            time.sleep(r.pausa)
        _salva(r)
        ImportAntenati.objects.filter(pk=r.import_id).update(ricevuti=r.visti, nuovi=r.nuovi, aggiornati=r.aggiornati)
        return r.stato == 'in_corso'
    finally:
        cache.delete(BLOCCO)


def stato_json(r):
    from django.utils import timezone as tz
    if r is None:
        return None
    ferma_da = (tz.now() - r.aggiornata).total_seconds()
    pagine_unita = -(-r.tot_unita // PER_PAGINA) if r.tot_unita else 0
    return {'pk': r.pk, 'stato': 'interrotta' if r.stato == 'in_corso' and ferma_da > OBSOLETA else r.stato, 'unita': len(r.unita),
            'idx': r.idx, 'corrente': (f"{r.unita[r.idx]['t']} {r.unita[r.idx]['v']}" if r.idx < len(r.unita) else ''),
            'pagina': r.pagina, 'pagine_unita': pagine_unita, 'tot_unita': r.tot_unita, 'richieste': r.richieste, 'visti': r.visti,
            'nuovi': r.nuovi, 'aggiornati': r.aggiornati, 'messaggio': r.messaggio, 'pausa': r.pausa, 'ferma_da': int(ferma_da),
            'creata': tz.localtime(r.creata).strftime('%d/%m %H:%M'), 'utente': r.utente}
