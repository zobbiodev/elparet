"""elParet: coerenza della catena di montaggio: segmentazione -> pulizia -> trascrizione -> indice.

Ogni fase scrive quando è stata fatta (StatoPagina). Una fase è valida se è più recente di quella a monte:
- la pulizia vale solo se fatta dopo l'ultima segmentazione, con le opzioni del progetto ancora attuali;
- la trascrizione vale solo se fatta dopo la pulizia e la segmentazione;
- l'indice vale solo se fatto dopo la trascrizione.
Se una fase non è più valida, il controllo periodico (pianifica) la rimette in coda, con le fasi a valle.
Il controllo è una query sul database: non legge la coda."""
import datetime
import logging

from django.utils import timezone

log = logging.getLogger('goocr')
EPOCA = datetime.datetime(2000, 1, 1, tzinfo=datetime.timezone.utc)
LIMITE = 300     # pagine per fase e per giro
METODI = {'pulizia': 'goocr_claude.pulizia', 'trascrizione': 'core.tasks.transcribe', 'indice': 'goocr_claude.indicizza'}


def firma(project_id):
    """Firma delle opzioni di pulizia di un progetto: cambia quando si accende o spegne ritaglio o strisce."""
    if not project_id:
        return '-'
    from .models import OpzioniProgetto
    o = OpzioniProgetto.objects.filter(progetto_id=project_id).first()
    return f'r{int(o.ritagli)}s{int(o.strisce)}' if o else 'r0s0'


def segna(part, **campi):
    """Registra l'istante di una fase per la pagina."""
    from .models import StatoPagina
    StatoPagina.objects.update_or_create(parte=part, defaults=campi)


def da_fare():
    """Pagine da rifare per fase, nell'ordine della catena: {'pulizia': [pk], 'trascrizione': [pk], 'indice': [pk]}."""
    from reporting.models import TaskReport
    from .models import StatoPagina
    in_coda = {f: set(TaskReport.objects.filter(method=m, done_at__isnull=True, document_part__isnull=False)
                      .values_list('document_part_id', flat=True)) for f, m in METODI.items()}
    fare = {'pulizia': [], 'trascrizione': [], 'indice': []}
    firme = {}
    for s in StatoPagina.objects.filter(segmentata_il__isnull=False).select_related('parte__document').iterator():
        pid, seg = s.parte_id, s.segmentata_il
        pid_progetto = s.parte.document.project_id
        if pid_progetto not in firme:
            firme[pid_progetto] = firma(pid_progetto)
        if s.pulita_il is None or s.pulita_il < seg or s.pulita_con != firme[pid_progetto]:
            if pid not in in_coda['pulizia']:
                fare['pulizia'].append(pid)
            continue                                    # a valle: aspetta una pulizia valida
        ultimo_monte = max(seg, s.pulita_il)
        if s.trascritta_il is not None and ultimo_monte > s.trascritta_il:
            if pid not in in_coda['trascrizione']:
                fare['trascrizione'].append(pid)
            continue
        if s.trascritta_il is not None and (s.indicizzata_il is None or s.indicizzata_il < s.trascritta_il):
            if pid not in in_coda['indice']:
                fare['indice'].append(pid)
    return fare


def utente_e_modello():
    from django.contrib.auth import get_user_model
    from .priorita import modello_buono
    utente = get_user_model().objects.filter(is_superuser=True).order_by('pk').first()
    return utente, modello_buono()


def pianifica(limite=LIMITE):
    """Rimette in coda le fasi non più valide, nell'ordine della catena. Restituisce quante ne ha messe."""
    from core.models import DocumentPart, Transcription
    from core.tasks import transcribe
    from .tasks import indicizza_pagina, pulizia_pagina
    from .accodamento import accoda
    fare = da_fare()
    utente, modello = utente_e_modello()
    uid = utente.pk if utente else None
    for pk in fare['pulizia'][:limite]:
        accoda(pulizia_pagina.si(instance_pks=[pk], user_pk=uid), 'low-priority')
    tr = 0
    if modello is not None and uid is not None:
        for pk in fare['trascrizione'][:limite]:
            pg = DocumentPart.objects.select_related('document').get(pk=pk)
            t, _ = Transcription.objects.get_or_create(document=pg.document, name=f'kraken:{modello.name}', archived=False)
            accoda(transcribe.si(instance_pks=[pk], model_pk=modello.pk, user_pk=uid, transcription_pk=t.pk), 'live')
            tr += 1
    for pk in fare['indice'][:limite]:
        accoda(indicizza_pagina.si(instance_pks=[pk], user_pk=uid), 'low-priority')
    n = {'pulizia': min(len(fare['pulizia']), limite), 'trascrizione': tr, 'indice': min(len(fare['indice']), limite)}
    if any(n.values()):
        log.info('goocr: coerenza, rimesse in coda %s', n)
    return n


def inizializza():
    """Prima volta: crea gli istanti da ciò che il registro dei lavori già conosce. Le pagine già fatte restano valide."""
    from core.models import DocumentPart, LineTranscription
    from reporting.models import TaskReport
    from django.db.models import Max
    from .models import StatoPagina
    gia = set(StatoPagina.objects.values_list('parte_id', flat=True))

    def ultimi(metodo, stato=3):
        return dict(TaskReport.objects.filter(method=metodo, workflow_state=stato, document_part__isnull=False)
                    .values('document_part_id').annotate(t=Max('done_at')).values_list('document_part_id', 't'))
    seg = ultimi('core.tasks.segment')
    pul = ultimi('goocr_claude.pulizia')
    tra = ultimi('core.tasks.transcribe')
    ind = ultimi('goocr_claude.indicizza')
    con_testo = set(LineTranscription.objects.exclude(content='').values_list('line__document_part_id', flat=True).distinct())
    creati = 0
    for pk, progetto, stato in DocumentPart.objects.order_by().values_list('pk', 'document__project_id', 'workflow_state'):
        if pk in gia or (pk not in seg and stato < 6):
            continue
        s = seg.get(pk) or EPOCA
        p = pul.get(pk) or s                      # pulizia: assunta fatta con la segmentazione, se non registrata
        t = tra.get(pk)
        if t is None and pk in con_testo:
            t = max(s, p) + datetime.timedelta(seconds=1)
        StatoPagina.objects.create(parte_id=pk, segmentata_il=s, pulita_il=p, pulita_con=firma(progetto),
                                   trascritta_il=t, indicizzata_il=ind.get(pk))
        creati += 1
    return creati
