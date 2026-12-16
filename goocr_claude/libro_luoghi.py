"""elParet: i luoghi in due forme. Breve nelle tabelle dei libri, estesa (comune, provincia, regione, Stato di oggi) nell'appendice
«Luoghi», con il nome che il posto ha nei registri d'epoca. La tabella è nel quaderno, collezione «luoghi»: chiave = forma breve,
dati = {estesa, nota, varianti: [scritture riconosciute], periodi: [{nome, da, a, fonte}]}. Gli anni di un periodo tratto dai registri
dicono dove quel nome è attestato, non quando è nato o finito. I luoghi scritti nell'albero non cambiano: si traducono in lettura."""
import re

from django.contrib.auth.decorators import login_required
from django.views.decorators.http import require_GET

STATI = {'italia', 'italy', 'italie', 'italien', 'itália', 'lombardia', 'lombardy', 'lombardie'}
_TAB = {'varianti': {}, 'voci': {}}


def norma(s):
    """Chiave di confronto: senza maiuscole, sigle di provincia, CAP, parentesi e punteggiatura."""
    s = (s or '').lower().replace('’', "'")
    s = re.sub(r'\b\d{5}\b', ' ', s)
    s = re.sub(r'\((bs|brescia|bg|bergamo|pl|be|so|to)\)?', ' ', s)
    s = re.sub(r"[^\w']+", ' ', s).strip()
    s = re.sub(r'(?<=\w)\s+(italia|italie|italy|lombardia|lombardie)$', '', s)
    s = re.sub(r'(?<=\w)\s+(italia|italie|italy|lombardia|lombardie)$', '', s)
    return re.sub(r'(?<=\w)\s+(bs|brescia)$', '', s).strip()


def carica():
    from .models import VoceQuaderno
    var, voci = {}, {}
    for k, d in VoceQuaderno.objects.filter(collezione='luoghi', archiviata=False).values_list('chiave', 'dati'):
        voci[k] = d
        for v in [k] + list(d.get('varianti') or []):
            var[norma(v)] = k
    _TAB.update(varianti=var, voci=voci)


def _titolo(s):
    """Maiuscole normali per ciò che è scritto tutto maiuscolo o tutto minuscolo."""
    if s != s.upper() and s != s.lower():
        return s
    return re.sub(r'\b(Di|Del|Della|Dei|Delle|Sul|Con|E|D|Sopra|Sotto)\b(?!\')', lambda m: m.group().lower(), re.sub(r"[^\W\d_]+", lambda m: m.group().capitalize(), s))


def breve(p):
    """La forma breve di un luogo dell'albero; '' se c'è solo lo Stato o la regione."""
    if norma(p) in _TAB['varianti']:            # la scritta intera, quando la virgola è al posto sbagliato («San, Sebastiano, Lumezzane»)
        return _TAB['varianti'][norma(p)]
    for pezzo in re.sub(r'\s+', ' ', p or '').split(','):
        n = norma(pezzo)
        if not n or n in STATI:
            continue
        if n in _TAB['varianti']:
            return _TAB['varianti'][n]
        pulito = re.sub(r'\s*\((?:BS|Brescia)\)?\s*-?\s*(italie|lombardie|italia|\s)*$', '', pezzo.strip(), flags=re.I)
        pulito = re.sub(r'(?<=\w)[\s-]+(BS|Brescia|Italia|Italie|Italy|Lombardia)(\s+(BS|Brescia|Italia|Italie|Italy|Lombardia))*$', '', pulito, flags=re.I).strip(' -(')
        return _titolo(pulito)
    return ''


def periodi(d):
    return sorted(d.get('periodi') or [], key=lambda x: (x.get('da') or 0, x.get('a') or 9999))


def voce(b):
    d = _TAB['voci'].get(b) or {}
    return {'estesa': d.get('estesa') or '', 'nota': d.get('nota') or '', 'periodi': periodi(d)}


def nome_in(b, anno):
    """Come si chiamava il luogo in quell'anno: il periodo che lo contiene (il più stretto), altrimenti ''."""
    c = [x for x in periodi(_TAB['voci'].get(b) or {}) if (x.get('da') or 0) <= anno <= (x.get('a') or 9999)]
    return min(c, key=lambda x: (x.get('a') or 9999) - (x.get('da') or 0))['nome'] if c else ''


@login_required
@require_GET
def api_luoghi(request):
    """GET ?nome=<luogo come è scritto>&anno=<facoltativo>: la forma normale (breve, estesa, periodi, nome in quell'anno).
    Senza nome: tutta la tabella. Si corregge con POST api/quaderno, collezione «luoghi», unisci: true, dati {estesa, nota,
    varianti: […], periodi: [{nome, da, a, fonte}]}."""
    from .api import _int, _json
    carica()
    if not request.GET.get('nome'):
        return _json({'totale': len(_TAB['voci']), 'luoghi': [{'breve': k, **voce(k), 'varianti': d.get('varianti') or []} for k, d in sorted(_TAB['voci'].items())]})
    b = breve(request.GET['nome'])
    anno = _int(request.GET.get('anno'))
    return _json({'nome': request.GET['nome'], 'breve': b, 'in_tabella': b in _TAB['voci'], **voce(b), 'anno': anno, 'nome_nell_anno': nome_in(b, anno) if anno else None})
