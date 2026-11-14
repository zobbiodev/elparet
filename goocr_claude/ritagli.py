"""elParet: pulizia automatica dopo la segmentazione.

Quando una pagina viene ritagliata o le si toglie la striscia della pagina accanto, il riquadro buono resta
salvato (Ritaglio). Dopo ogni segmentazione (lotto, editor, «Segmenta» di eScriptorium) il lavoro di celery
chiama pulisci(): se il progetto ha le opzioni accese, toglie le righe fuori dal riquadro salvato e/o la
striscia della pagina accanto riconosciuta in automatico. Le opzioni sono spente di base."""
import logging

from django.utils import timezone

log = logging.getLogger(__name__)
MARGINE = 4      # pixel lasciati tra la striscia e il riquadro


def opzioni(progetto_pk):
    from .models import OpzioniProgetto
    o = OpzioniProgetto.objects.filter(progetto_id=progetto_pk).first()
    return (o.ritagli, o.strisce) if o else (False, False)


def imposta(progetto_pk, **kw):
    from .models import OpzioniProgetto
    o, _ = OpzioniProgetto.objects.get_or_create(progetto_id=progetto_pk)
    for k, v in kw.items():
        if k in ('ritagli', 'strisce'):
            setattr(o, k, bool(v))
        elif k == 'priorita' and v in ('normale', 'alta', 'massima'):
            o.priorita = v
    o.save()
    return o


def salva_riquadro(part, x0, y0, x1, y1, origine='ritaglio'):
    from .models import Ritaglio
    Ritaglio.objects.update_or_create(parte=part, defaults=dict(x0=x0, y0=y0, x1=x1, y1=y1, origine=origine))


def salva_striscia(part, lato, linee):
    """Dal lato e dalle righe della striscia ricava il riquadro buono (tutta l'altezza, fino all'inizio della striscia).
    Se la pagina aveva già un riquadro, lo stringe."""
    from .models import Ritaglio
    xs0, xs1 = [], []
    for l in linee:
        pts = l.mask or l.baseline
        if pts:
            xs = [p[0] for p in pts]
            xs0.append(min(xs))
            xs1.append(max(xs))
    if not xs0:
        return
    x0, y0, x1, y1 = 0.0, 0.0, 1e9, 1e9
    r = Ritaglio.objects.filter(parte=part).first()
    if r:
        x0, y0, x1, y1 = r.x0, r.y0, r.x1, r.y1
    if lato == 'destra':
        x1 = min(x1, min(xs0) - MARGINE)
    elif lato == 'sinistra':
        x0 = max(x0, max(xs1) + MARGINE)
    salva_riquadro(part, x0, y0, x1, y1, 'striscia')


def _centro(pts):
    if not pts:
        return None
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    return (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2


def fuori_riquadro(part, r):
    fuori = lambda c: c is not None and not (r.x0 <= c[0] <= r.x1 and r.y0 <= c[1] <= r.y1)
    return [l.pk for l in part.lines.all().only('pk', 'baseline', 'mask') if fuori(_centro(l.baseline or l.mask))]


def pulisci(part):
    """Applica le opzioni del progetto a una pagina appena segmentata. Restituisce il messaggio (o '')."""
    from .models import Ritaglio
    doc = part.document
    if not doc.project_id:
        return ''
    rit, stri = opzioni(doc.project_id)
    if not (rit or stri):
        return ''
    via, cosa = set(), []
    r = Ritaglio.objects.filter(parte=part).first() if rit else None
    if r:
        n = fuori_riquadro(part, r)
        via.update(n)
        if n:
            cosa.append(f'{len(n)} fuori dal riquadro salvato')
    if stri:
        from .pagine import striscia
        lato, n = striscia(part)
        n = [pk for pk in n if pk not in via]
        if n:
            via.update(n)
            cosa.append(f'{len(n)} della pagina accanto ({lato})')
    if not via:
        return ''
    blocchi = set(part.lines.filter(pk__in=via, block__isnull=False).values_list('block_id', flat=True))
    part.lines.filter(pk__in=via).delete()
    try:                                  # i riquadri rimasti vuoti per questa pulizia
        for b in part.blocks.filter(pk__in=blocchi):
            if not part.lines.filter(block=b).exists():
                b.delete()
    except Exception:
        pass
    if hasattr(part, 'recalculate_ordering'):
        try:
            part.recalculate_ordering()
        except Exception:
            pass
    return 'elParet: tolte ' + ', '.join(cosa) + ' righe'


def registra_fase(part, task_id, msg, inizio):
    """La pulizia come fase: una riga di Lavori per pagina (fatta, con i suoi tempi), solo se il progetto la usa."""
    from reporting.models import TaskReport
    from django.utils import timezone
    rit, stri = opzioni(part.document.project_id) if part.document.project_id else (False, False)
    if not (rit or stri):
        return
    seg = TaskReport.objects.filter(task_id=task_id).first()
    if seg is None or seg.group_id is None:
        return
    fine = timezone.now()
    TaskReport.objects.create(task_id=f'pulizia-{part.pk}-{task_id}', method='goocr_claude.pulizia',
                              workflow_state=TaskReport.WORKFLOW_STATE_DONE, group=seg.group, user=seg.user,
                              document=part.document, document_part=part, queued_at=inizio, started_at=inizio,
                              done_at=fine, messages=msg or 'nessuna riga tolta')


def collega_segnali():
    from celery.signals import task_postrun

    def dopo(task_id=None, task=None, args=None, kwargs=None, state=None, **kw):
        if task is None or not task.name.endswith('.segment') or state not in (None, 'SUCCESS'):
            return
        kwargs = kwargs or {}
        pks = kwargs.get('instance_pks') or [kwargs.get('instance_pk') or (args[0] if args else None)]
        from core.models import DocumentPart
        for pk in [p for p in pks if p]:
            try:
                part = DocumentPart.objects.select_related('document').get(pk=pk)
                inizio = timezone.now()
                from .coerenza import firma, segna
                segna(part, segmentata_il=inizio)
                msg = pulisci(part)
                segna(part, pulita_il=timezone.now(), pulita_con=firma(part.document.project_id))
                if msg:
                    log.info('%s (pagina %s)', msg, pk)
                    try:
                        from reporting.models import TaskReport
                        for t in TaskReport.objects.filter(task_id=task_id):
                            t.append(msg)
                    except Exception:
                        pass
                registra_fase(part, task_id, msg, inizio)
            except Exception:
                log.exception('elParet: pulizia dopo la segmentazione non riuscita (pagina %s)', pk)

    task_postrun.connect(dopo, weak=False, dispatch_uid='elparet_pulizia')
