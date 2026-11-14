"""elParet: tempi per fase (secondi per pagina) usati nelle stime di Lavori e Comuni, con le misure a fianco.

Per ogni fase si sceglie il metodo:
  mediana  mediana per pagina delle ultime 24 ore (predefinito, misura reale)
  fisso    un valore scritto a mano, che sostituisce la misura
Le impostazioni stanno in cache (Redis), come la scelta della scheda video. Si cambiano in Impostazioni.
"""
import json

from django.contrib.auth.decorators import login_required
from django.core.cache import cache
from django.http import JsonResponse

CHIAVE = 'goocr:tempo:'
# fase: (nome, chiave in confronto_dispositivi, dispositivo che la misura per le stime)
FASI = [
    ('segm', '1 Segmentazione (totale)', 'segment', None),
    ('rete', '1a Rete neurale', 'rete', None),
    ('vett', '1b Vettorizzazione', 'vettorizzazione', None),
    ('pul', '2 Pulizia pagina', 'pulizia', None),
    ('tras', '3 Trascrizione', 'transcribe', None),
    ('indice', '4 Indicizzazione', 'indicizza', None),
]
NOMI = {f: n for f, n, _, _ in FASI}
# secondi per pagina se non c'è nessuna misura (come prima, per le fasi che stimano la coda)
PREDEFINITO = {'segm': 46, 'rete': 1, 'vett': 5, 'pul': 0.1, 'tras': 185, 'indice': 2}
METODI = ('mediana', 'fisso')


def impostazione(fase):
    try:
        v = cache.get(CHIAVE + fase)
    except Exception:
        v = None
    if not isinstance(v, dict) or v.get('metodo') not in METODI:
        return {'metodo': 'mediana', 'fisso': None}
    return v


def misure():
    """Mediana per pagina delle ultime 24 ore, per fase: {fase: {'CPU': s, 'GPU': s, 'n': {...}}}."""
    from .storico import confronto_dispositivi
    per_metodo = {}
    for metodo, disp, n, t in confronto_dispositivi(ore=24):
        per_metodo.setdefault(metodo, {})[disp] = (n, t)
    out = {}
    for fase, _nome, metodo, _ in FASI:
        d = per_metodo.get(metodo, {})
        out[fase] = {'CPU': d.get('CPU', (0, None))[1], 'GPU': d.get('GPU', (0, None))[1],
                     'n': {k: v[0] for k, v in d.items()}}
    return out


def usato(fase, misura=None):
    """Secondi per pagina che entrano nelle stime della fase."""
    imp = impostazione(fase)
    if imp['metodo'] == 'fisso' and imp.get('fisso'):
        return float(imp['fisso'])
    m = (misura or misure()).get(fase, {})
    valori = [(m['n'].get(d, 0), m[d]) for d in ('CPU', 'GPU') if m.get(d)]
    if valori:
        return max(valori)[1]           # il dispositivo con più lavori misurati
    return PREDEFINITO.get(fase, 1)


def tempi_stima():
    """{'segm', 'tras', 'indice', ...}: il tempo usato per fase, per Lavori e Comuni."""
    m = misure()
    return {f: usato(f, m) for f in PREDEFINITO}


@login_required
def tempi(request):
    from django.http import HttpResponseBadRequest
    if request.method == 'POST':
        try:
            dati = json.loads(request.body or b'{}')
        except ValueError:
            return HttpResponseBadRequest('dati non validi')
        fase, metodo = dati.get('fase'), dati.get('metodo')
        if fase not in NOMI or metodo not in METODI:
            return HttpResponseBadRequest('fase o metodo non validi')
        fisso = None
        if metodo == 'fisso':
            try:
                fisso = max(0.01, float(dati.get('fisso')))
            except (TypeError, ValueError):
                return HttpResponseBadRequest('valore fisso non valido')
        cache.set(CHIAVE + fase, {'metodo': metodo, 'fisso': fisso}, timeout=None)
    m = misure()
    righe = []
    for fase, nome, _metodo, _ in FASI:
        imp = impostazione(fase)
        righe.append({'fase': fase, 'nome': nome, 'metodo': imp['metodo'], 'fisso': imp.get('fisso'),
                      'usato': round(usato(fase, m), 2), 'cpu': m[fase]['CPU'], 'gpu': m[fase]['GPU'],
                      'n': m[fase]['n']})
    return JsonResponse({'fasi': righe})
