"""elParet: verifica manuale delle letture (segnaposto, da completare).

Per ora la correzione a mano si fa dalla pagina di ogni registro (Archivio).
Questa pagina prepara la scheda dedicata alla verifica."""
from django.contrib.auth.decorators import login_required

from .ui import guscio


@login_required
def verifica(request):
    corpo = (
        '<div style="padding:24px 28px;max-width:760px">'
        '<h1 style="font-weight:500;margin:0 0 12px">Verifica manuale</h1>'
        '<p>Questa scheda è in preparazione. Per ora le letture si correggono a mano '
        'dalla pagina di ogni registro, aperta da <a href="/">Archivio</a>.</p>'
        '</div>')
    return guscio(request, 'Verifica manuale', 'verifica', corpo)
