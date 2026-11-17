"""elParet: importazione automatica dei registri ricevuti da Antenati.

Quando il preferito ha mandato tutte le pagine di un registro (antenati_scarico.py), la cartella di pagine finisce nel lotto e di qui
l'importazione parte da sola, senza zip e senza passare dalla pagina Lotto: crea il documento nel comune giusto (creando il comune se non
esiste), carica le pagine, scrive i metadati veri e cancella la cartella. Segmentazione e trascrizione restano all'autopilota (o a
«Recupera» nel Lotto). Lo stesso controllo gira ogni 2 minuti come lavoro periodico, per riprendere ciò che fosse rimasto indietro
(riavvio, importazione già in corso quando è arrivato un registro nuovo).

Il comune: si cerca tra i progetti dell'utente quello che corrisponde alla località del catalogo («Lumezzane Pieve (oggi Lumezzane)» ->
«Lumezzane»); se non c'è si crea con il nome attuale del comune («oggi …») o con quello della località."""
import logging
import os
import re
import shlex
import shutil
import subprocess

from django.core.cache import cache

log = logging.getLogger('goocr')


def nome_comune_nuovo(localita):
    """Il nome con cui creare un comune che non esiste: la forma attuale («oggi …») se c'è, altrimenti la località senza parentesi."""
    m = re.search(r'\(\s*oggi\s+([^)]+)\)', str(localita or ''), re.I)
    if m:
        return m.group(1).strip()
    return re.sub(r'\s*\([^)]*\)', '', str(localita or '')).strip()


def progetto_per(user, localita, ripiego=''):
    """Nome del comune (progetto) in cui mettere un registro: uno esistente che corrisponde alla località, altrimenti il nome da creare."""
    from .antenati_verifica import luoghi
    from .lotto import _progetti
    forme = luoghi(localita)
    for p in _progetti(user):
        if any(f in luoghi(p.name) for f in forme):
            return p.name
    return nome_comune_nuovo(localita) or ripiego


def pendenti(cartella):
    from .lotto_antenati import elementi
    try:
        return elementi(cartella)
    except OSError:
        return []


def avvia_se_serve(user):
    """Avvia l'importazione se ci sono registri nel lotto e nessun lotto è in corso. Restituisce una parola per il registro a video."""
    from rest_framework.authtoken.models import Token
    from .lotto import _cartella, _stato_lotto
    cart = _cartella(user)
    if not pendenti(cart):
        return 'niente da importare'
    if _stato_lotto(user)['attivo']:
        return 'importazione già in corso: riprende da sola'
    if not cache.add(f'elparet:importa:avvio:{user.pk}', 1, 30):
        return 'importazione appena avviata'
    script = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'lotto_antenati.py')
    py = shutil.which('python3') or shutil.which('python') or 'python'
    cmd = ' '.join(shlex.quote(a) for a in [py, '-u', script, '--cartella', cart, '--progetto', '', '--progetto-automatico', '--solo-importa', '--cancella-zip'])
    env = dict(os.environ, ELP_TOKEN=Token.objects.get_or_create(user=user)[0].key,
               ELP_BASE=os.environ.get('ELP_BASE', 'http://nginx'), ELP_HOST=os.environ.get('ELP_HOST', 'localhost'))
    # come lotto_avvia: sh avvia lo script in sottofondo, scrive il pid ed esce subito
    subprocess.run(['sh', '-c', f'nohup {cmd} >>lotto.log 2>&1 & echo $! > lotto.pid'], cwd=cart, env=env,
                   stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=30)
    return 'importazione avviata'


def controlla_tutti():
    """Lavoro periodico: per ogni utente con registri in attesa nel lotto, avvia l'importazione se serve."""
    from django.contrib.auth import get_user_model
    esiti = []
    for u in get_user_model().objects.filter(is_active=True):
        try:
            e = avvia_se_serve(u)
            if e == 'importazione avviata':
                esiti.append(f'{u.username}: {e}')
        except Exception as ex:
            log.exception('goocr: importazione automatica non avviata per %s', u.username)
            esiti.append(f'{u.username}: errore {type(ex).__name__}')
    return '; '.join(esiti) or 'nulla da fare'
