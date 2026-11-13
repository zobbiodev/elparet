"""elParet: riavvio totale su richiesta dal sito (v13, R3).

Il sito non può riavviare i contenitori (non ha il socket Docker): scrive un file segnale nella cartella
media. Lo script sull'host strumenti/riavvio_totale.sh vede il segnale, lo cancella e riavvia i servizi.
"""
import json
import os

from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.http import JsonResponse
from django.views.decorators.http import require_http_methods

NOME_SEGNALE = 'elparet_riavvio.segnale'


def _segnale():
    return os.path.join(settings.MEDIA_ROOT, NOME_SEGNALE)


@login_required
@require_http_methods(['GET', 'POST'])
def riavvio(request):
    if request.method == 'POST':
        try:
            azione = json.loads(request.body or b'{}').get('azione')
        except ValueError:
            azione = None
        if azione == 'chiedi':
            with open(_segnale(), 'w', encoding='utf-8') as f:
                f.write(request.user.username)
        elif azione == 'annulla' and os.path.exists(_segnale()):
            os.remove(_segnale())
    return JsonResponse({'in_attesa': os.path.exists(_segnale())})
