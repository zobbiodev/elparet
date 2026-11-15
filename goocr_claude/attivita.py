"""elParet: pagina di una singola attività del flowchart, con due schede.

- Consultazione: lavori recenti di quell'attività (stato, durata, errori) e conteggi in coda, in corso, falliti.
- Esecuzione: cosa si può lanciare dall'attività. Per ora il lancio non è collegato: i pulsanti indicano dove andrà.
"""
import html
import json
from datetime import timedelta

from django.contrib.auth.decorators import login_required
from django.http import Http404
from django.utils import timezone

from .ui import guscio

# attività del flowchart -> lavori (method di TaskReport) che la compongono
ATTIVITA = {
    'carico': {'titolo': 'Caricamento', 'metodi': [], 'uso': 'upload'},
    'scarico': {'titolo': 'Scarico zip', 'metodi': [], 'uso': 'upload'},
    'conv': {'titolo': 'Conversione', 'metodi': ['core.tasks.convert'], 'uso': None},
    'camp': {'titolo': 'Campagna Oracolo', 'metodi': [], 'uso': 'campagne'},
    'rete': {'titolo': '1a Rete neurale', 'metodi': ['core.tasks.segment'], 'uso': None},
    'vett': {'titolo': '1b Vettorizzazione', 'metodi': ['core.tasks.segment'], 'uso': None},
    'pul': {'titolo': '2 Pulizia pagina', 'metodi': ['goocr_claude.pulizia'], 'uso': None},
    'tra': {'titolo': '3 Trascrizione', 'metodi': ['core.tasks.transcribe'], 'uso': None},
    'ind': {'titolo': '4 Indicizzazione', 'metodi': ['goocr_claude.indicizza'], 'uso': None},
    'arch': {'titolo': 'Archivio', 'metodi': [], 'uso': ''},
    'orac': {'titolo': 'Oracolo (campagne)', 'metodi': [], 'uso': 'campagne'},
    'corr': {'titolo': 'Correzione a mano', 'metodi': [], 'uso': 'verifica'},
    'addes': {'titolo': 'Addestramento', 'metodi': ['core.tasks.train', 'core.tasks.segtrain',
                                                   'core.tasks.train_from_collection', 'core.tasks.segtrain_from_collection'],
              'uso': 'addestra'},
}

# cosa si può lanciare da ciascuna attività (per ora solo indicazioni: il lancio non è ancora collegato)
ESECUZIONE = {
    'carico': ('Apri la pagina di caricamento.', 'upload'),
    'conv': ('Automatica: parte con il caricamento, non si lancia a mano.', None),
    'rete': ('Lancio per comune o per pagina, con conferma: da collegare.', None),
    'vett': ('Parte con la segmentazione: non si lancia a parte.', None),
    'pul': ('Solo consultazione: parte in automatico dopo la segmentazione.', None),
    'tra': ('Lancio per comune o per pagina, con conferma: da collegare.', None),
    'ind': ('Solo consultazione: parte in automatico dopo la trascrizione.', None),
    'arch': ('Apri l\'archivio.', ''),
    'orac': ('Scegli le pagine incerte e prepara i lotti per Oracolo; le risposte si incollano nella campagna.', 'campagne'),
    'corr': ('Apri la prossima pagina da verificare: da collegare (per ora si verifica dalla pagina del registro).', 'verifica'),
    'addes': ('Apri la pagina di addestramento.', 'addestra'),
}
LINK = {'campagne': '/goocr/claude/campagna/', 'upload': '/goocr/claude/upload/', 'verifica': '/goocr/claude/verifica/', 'addestra': '/goocr/claude/addestra/', '': '/'}
STATI = {0: 'in coda', 1: 'in corso', 2: 'errore', 3: 'fatto', 4: 'annullato'}


def _consultazione(chiave):
    from reporting.models import TaskReport
    cfg = ATTIVITA[chiave]
    if not cfg['metodi']:
        return '<p>Questa attività non produce lavori registrati: la consultazione è sul registro o sull\'archivio.</p>'
    base = TaskReport.objects.filter(method__in=cfg['metodi'])
    da = timezone.now() - timedelta(hours=24)
    conta = {s: base.filter(workflow_state=s).count() for s in (0, 1)}
    falliti = base.filter(workflow_state=2, done_at__gte=da).count()
    fatti = base.filter(workflow_state=3, done_at__gte=da).count()
    riepilogo = (f'<div class="row wrap" style="gap:18px;margin:8px 0 14px">'
                 f'<span><b>{conta[1]}</b> in corso</span><span><b>{conta[0]}</b> in coda</span>'
                 f'<span><b>{fatti}</b> fatti nelle ultime 24 ore</span><span><b>{falliti}</b> falliti nelle ultime 24 ore</span></div>')
    righe = []
    for r in base.select_related('document').order_by('-queued_at')[:500]:
        durata = round((r.done_at - r.started_at).total_seconds()) if r.started_at and r.done_at else None
        msg = (r.messages or '').strip().splitlines()
        righe.append({'id': r.pk, 'documento': r.document.name if r.document_id else '',
                      'stato': STATI.get(r.workflow_state, '?'), 'accodato': f'{r.queued_at:%Y-%m-%d %H:%M}', 'durata': durata if durata is not None else '',
                      'messaggio': msg[-1][:160] if msg else ''})
    dati = json.dumps(righe).replace('</', '<\\/')
    tabella = '<div id="tab"></div>'
    return riepilogo + tabella + f'<script>var RIGHE_ATT={dati};</script>'



def _esecuzione(chiave):
    testo, uso = ESECUZIONE[chiave]
    bottone = ''
    if uso is not None:
        bottone = f'<a class="btn" href="{LINK[uso]}">Apri</a>'
    return (f'<p>{html.escape(testo)}</p>{bottone}'
            '<p style="color:var(--mu);font-size:12px;margin-top:16px">Ogni lancio chiederà conferma prima di partire, con pagine e tempo stimato.</p>')


SCRIPT = """
(function(){function vai(){var h=(location.hash||'#consultazione').slice(1);
document.querySelectorAll('[data-scheda]').forEach(function(b){b.classList.toggle('on',b.dataset.scheda===h)});
document.querySelectorAll('[data-sez]').forEach(function(s){s.style.display=s.dataset.sez===h?'':'none'})}
window.addEventListener('hashchange',vai);vai();})();
if(document.getElementById('tab')){var COLS_ATT=[{k:'documento',n:'Documento'},{k:'stato',n:'Stato'},
 {k:'accodato',n:'Accodato'},{k:'durata',n:'Durata (s)'},{k:'messaggio',n:'Ultimo messaggio'}];
 var tabAtt=new ElTab(document.getElementById('tab'),{cols:COLS_ATT,ordina:'accodato',dir:-1});tabAtt.dati(RIGHE_ATT);}
"""


@login_required
def attivita(request, chiave):
    if chiave not in ATTIVITA:
        raise Http404
    cfg = ATTIVITA[chiave]
    schede = ('<style>.schede-att a{display:inline-block;padding:6px 16px;border-radius:16px;border:1px solid var(--ln);'
              'color:var(--tx);text-decoration:none;background:var(--surf)}.schede-att a.on{background:var(--sel);font-weight:700}</style>'
              '<div class="schede-att" style="display:flex;gap:8px;margin-bottom:12px">'
              '<a data-scheda="consultazione" href="#consultazione">Consultazione</a>'
              '<a data-scheda="esecuzione" href="#esecuzione">Esecuzione</a></div>')
    corpo = (f'<div style="padding:20px 24px"><h1 style="font-weight:500;margin:0 0 10px">{html.escape(cfg["titolo"])}</h1>'
             + schede
             + f'<div data-sez="consultazione">{_consultazione(chiave)}</div>'
             + f'<div data-sez="esecuzione" style="display:none">{_esecuzione(chiave)}</div></div>')
    return guscio(request, cfg['titolo'], '', corpo, SCRIPT)
