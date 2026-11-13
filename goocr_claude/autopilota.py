"""elParet: autopilota dell'addestramento (R6). Spento di default.

Regole decise:
- lavora solo in locale: nessuna chiamata all'Oracolo;
- il confronto dei modelli è con i riferimenti: trascrizione Oracolo e correzioni a mano («Manuale - …»);
- un modello nuovo diventa predefinito in automatico solo se fa meno errori del predefinito attuale.

Lo stato sta in un file JSON nella cartella media, così resta anche dopo un riavvio del container.
"""
import json
import os
import time

from django.conf import settings

SOGLIA_PAGINE = 10       # pagine nuove (con riferimenti) prima di un nuovo addestramento
ETICHETTA = 'Autopilota'


def _percorso():
    return os.path.join(settings.MEDIA_ROOT, 'elparet_autopilota.json')


def stato():
    try:
        with open(_percorso(), encoding='utf-8') as f:
            s = json.load(f)
    except (OSError, ValueError):
        s = {}
    s.setdefault('attivo', False)
    s.setdefault('predefinito', None)
    s.setdefault('pagine_addestrate', 0)
    s.setdefault('storico', [])
    return s


def _salva(s):
    tmp = _percorso() + '.part'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(s, f, ensure_ascii=False, indent=1)
    os.replace(tmp, _percorso())


def imposta(attivo):
    s = stato()
    s['attivo'] = bool(attivo)
    s['storico'].insert(0, {'quando': time.strftime('%d/%m %H:%M'),
                            'evento': 'acceso' if attivo else 'spento'})
    s['storico'] = s['storico'][:50]
    _salva(s)
    return s


def decide(ris, predefinito):
    """ris: confronto dei modelli, dal migliore (vedi addestra._confronto). Restituisce (nome da promuovere, motivo)."""
    if not ris:
        return None, 'nessun modello confrontato'
    migliore = ris[0]
    if predefinito is None:
        return migliore[1], f'primo modello di riferimento ({migliore[0]:.2f}% di errore)'
    attuale = next((r for r in ris if r[1] == predefinito), None)
    if attuale is None:
        return None, f'{predefinito} non è ancora stato confrontato su tutte le pagine di prova'
    if migliore[1] == predefinito:
        return None, f'{predefinito} è già il migliore'
    if migliore[0] < attuale[0]:
        return migliore[1], f'{migliore[1]} fa {migliore[0]:.2f}% di errore, {predefinito} {attuale[0]:.2f}%'
    return None, f'nessun modello batte {predefinito} ({attuale[0]:.2f}% di errore)'


def html_interruttore(s, token):
    """Riquadro dell'interruttore, per la pagina Addestramento."""
    import html as h
    on = s['attivo']
    pred = h.escape(s['predefinito'] or 'nessuno')
    return ('<div class="box"><b>Autopilota</b> ' + ('<span class="pill uso">acceso</span>' if on else 'spento') +
            f' · modello predefinito: {pred}. Lavora solo in locale (nessuna chiamata all\'Oracolo); '
            'un modello nuovo diventa predefinito solo se fa meno errori di quello attuale, '
            'confrontando con l\'Oracolo e con le correzioni a mano.'
            f'<form method="post" style="margin-top:6px"><input type="hidden" name="csrfmiddlewaretoken" value="{token}">'
            f'<input type="hidden" name="azione" value="autopilota">'
            f'<input type="hidden" name="acceso" value="{"" if on else "1"}">'
            f'<button>{"Spegni l\'autopilota" if on else "Accendi l\'autopilota"}</button></form></div>')
