"""elParet: apre e chiude le voci del registro unico dei lavori (v13, R3)."""
from django.utils import timezone


def avvia(tipo, comune='', registro='', utente='', dispositivo=''):
    from .models import Lavoro
    return Lavoro.objects.create(tipo=tipo, comune=comune[:200], registro=registro[:300],
                                 utente=utente[:150], dispositivo=dispositivo[:30]).pk


def chiudi(pk, stato='fatto', messaggio=''):
    from .models import Lavoro
    if pk:
        Lavoro.objects.filter(pk=pk).update(stato=stato, fine=timezone.now(), messaggio=messaggio[:2000])
