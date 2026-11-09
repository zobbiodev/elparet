"""goocr: addestramento da tutte le pagine lette da Claude, su più registri.

/goocr/claude/addestra/
  - raccoglie ogni pagina con almeno N righe nella trascrizione "Claude", in tutti i documenti;
  - tiene da parte 1 pagina ogni K per la prova (non usata nell'addestramento);
  - crea una collezione virtuale di eScriptorium e avvia l'addestramento da un modello di partenza;
  - sezione "prova": trascrive le pagine tenute da parte con un modello e misura l'errore
    rispetto alla trascrizione Claude.
"""
import html
import time
from collections import defaultdict

from django.contrib.auth.decorators import login_required
from django.core.cache import cache
from django.db.models import Count, Q
from django.http import HttpResponse
from django.shortcuts import redirect
from django.template import RequestContext, Template

from .views import STILE, TRASCRIZIONE


def _documenti(user):
    from core.models import Document
    return Document.objects.for_user(user)


def _chiave(user):
    return f'goocr:prove:{user.pk}'


def _pagine_claude(user, righe_min, escludi_non_utili=True):
    from core.models import DocumentPart
    from .categorie import NON_UTILI
    qs = (DocumentPart.objects.filter(document__in=_documenti(user))
          .annotate(nc=Count('lines__transcriptions', filter=Q(lines__transcriptions__transcription__name=TRASCRIZIONE)
                             & ~Q(lines__transcriptions__content='')))
          .filter(nc__gte=righe_min).select_related('document', 'typology').order_by('document__name', 'order'))
    if escludi_non_utili:
        qs = qs.exclude(typology__name__in=NON_UTILI)
    return list(qs)


def _lev(a, b):
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1]


def _confronto(part_pks):
    """Errore di ogni modello rispetto a Claude, in totale e per categoria di registro.
    Restituisce ([(errore_totale, nome, {categoria: errore})], righe, categorie)."""
    from core.models import LineTranscription
    from .categorie import categoria_campagna
    rif, cat = {}, {}
    for lt in LineTranscription.objects.filter(line__document_part__in=part_pks, transcription__name=TRASCRIZIONE
                                               ).select_related('line__document_part__document'):
        if lt.content.strip():
            rif[lt.line_id] = lt.content
            cat[lt.line_id] = categoria_campagna(lt.line.document_part.document)
    per_nome = defaultdict(dict)
    for lt in LineTranscription.objects.filter(line__document_part__in=part_pks,
                                               transcription__name__startswith='kraken:').select_related('transcription'):
        per_nome[lt.transcription.name][lt.line_id] = lt.content
    categorie = sorted(set(cat.values()))
    ris = []
    for nome, hyp in per_nome.items():
        coperte = [k for k in rif if hyp.get(k)]
        if len(coperte) < len(rif) * 0.8:
            continue                       # modello non ancora eseguito su tutte le pagine di prova
        err, car = defaultdict(int), defaultdict(int)
        for k, v in rif.items():
            e = _lev(hyp.get(k, ''), v)
            err[cat[k]] += e; car[cat[k]] += len(v)
        per_cat = {c: 100 * err[c] / max(1, car[c]) for c in categorie}
        ris.append((100 * sum(err.values()) / max(1, sum(car.values())), nome, per_cat))
    return sorted(ris, key=lambda r: r[0]), len(rif), categorie


@login_required
def addestra(request):
    from core.models import (LineTranscription, OcrModel, Transcription, VirtualCollection,
                             VirtualCollectionItem)
    from core.tasks import transcribe
    msg = ''
    prove = cache.get(_chiave(request.user)) or []
    modelli = list(OcrModel.objects.filter(job=OcrModel.MODEL_JOB_RECOGNIZE).for_user_read(request.user)
                   .exclude(file='').order_by('-pk'))
    p = request.POST
    try:
        if p.get('azione') == 'addestra':
            from api.serializers import CollectionRecognizeSerializer
            pagine = _pagine_claude(request.user, int(p.get('righe_min', 5)), bool(p.get('escludi')))
            ogni = max(0, int(p.get('ogni', 10)))
            prec = prove[0] if prove else None
            if prec:
                # banco di prova fisso: le pagine di prova precedenti restano di prova, e si aggiungono
                # pagine nuove (lette da Claude dopo l'ultimo addestramento, mai viste da nessun modello)
                vecchie = set(prec['parti'])
                viste = vecchie | set(prec.get('usate', []))
                nuove = [pg for pg in pagine if pg.pk not in viste]
                prova = [pg for pg in pagine if pg.pk in vecchie] + \
                        [pg for i, pg in enumerate(nuove) if ogni and i % ogni == ogni // 2]
            else:
                prova = [pg for i, pg in enumerate(pagine) if ogni and i % ogni == ogni // 2]
            usate = [pg for pg in pagine if pg not in prova]
            if len(usate) < 5:
                raise ValueError('troppo poche pagine lette da Claude')
            nome = p['nome'].strip()
            coll = VirtualCollection.objects.create(name=f'goocr {nome}', owner=request.user)
            trascr = {}
            for pg in usate:
                d = pg.document_id
                if d not in trascr:
                    trascr[d] = Transcription.objects.get(document_id=d, name=TRASCRIZIONE, archived=False)
                VirtualCollectionItem.objects.create(collection=coll, document_part=pg, transcription_layer=trascr[d])
            dati = {'model_name': nome}
            if p.get('base'):
                dati['model'] = int(p['base'])
            s = CollectionRecognizeSerializer(data=dati, context={'request': request, 'collection': coll})
            s.is_valid(raise_exception=True)
            s.process()
            s.model.train_from_collection(collection_pk=coll.pk, task_group_pk=s.task_group.pk, user=request.user)
            prove.insert(0, {'nome': nome, 'creata': time.strftime('%d/%m %H:%M'), 'parti': [pg.pk for pg in prova],
                             'usate': [pg.pk for pg in usate] + (prec.get('usate', []) if prec else []),
                             'etichette': [f'{pg.document.name} p.{pg.order + 1}' for pg in prova]})
            cache.set(_chiave(request.user), prove[:10], timeout=None)
            msg = (f'<p class="ok">Addestramento di <b>{html.escape(nome)}</b> avviato su {len(usate)} pagine '
                   f'({len(prova)} tenute da parte per la prova). Lo segui dal pannello in basso a destra.</p>')
        elif p.get('azione') == 'trascrivi_prova':
            prova = prove[int(p['prova'])]
            m = OcrModel.objects.get(pk=int(p['modello']))
            from core.models import DocumentPart
            n = 0
            for pg in DocumentPart.objects.filter(pk__in=prova['parti']).select_related('document'):
                t, _ = Transcription.objects.get_or_create(document=pg.document, name=f'kraken:{m.name}', archived=False)
                transcribe.si(instance_pks=[pg.pk], model_pk=m.pk, user_pk=request.user.pk,
                              transcription_pk=t.pk).apply_async()
                n += 1
            msg = f'<p class="ok">Trascrizione delle {n} pagine di prova con {html.escape(m.name)} avviata.</p>'
    except Exception as e:
        msg = f'<p class="err">Errore: {type(e).__name__}: {html.escape(str(e))}</p>'

    pagine = _pagine_claude(request.user, 5)
    per_doc = defaultdict(int)
    for pg in pagine:
        per_doc[pg.document.name] += 1
    righe_doc = ''.join(f'<tr><td>{html.escape(k.replace("Sale_con_Marasino_", ""))}</td><td>{v}</td></tr>'
                        for k, v in sorted(per_doc.items()))
    opt_m = ''.join(f'<option value="{m.pk}">{html.escape(m.name)}</option>' for m in modelli)
    import re
    ultimo = next((m.name for m in modelli if re.search(r'-v\d+$', m.name)), 'Modello-v1')
    nuovo = re.sub(r'(\d+)$', lambda g: str(int(g.group(1)) + 1), ultimo)

    sez_prove = ''
    for i, pr in enumerate(prove):
        ris, nrighe, cats = _confronto(pr['parti'])
        intest = '<tr><th>Trascrizione</th><th>Totale</th>' + ''.join(f'<th>{html.escape(c)}</th>' for c in cats) + '</tr>'
        tab = intest + (''.join(f'<tr><td>{html.escape(n)}</td><td><b>{e:.1f}%</b></td>' +
                                ''.join(f'<td>{pc.get(c, 0):.1f}%</td>' for c in cats) + '</tr>' for e, n, pc in ris) or
                        '<tr><td colspan=9>nessun modello ancora eseguito su queste pagine</td></tr>')
        sez_prove += (f'<div class="box"><b>Prova di {html.escape(pr["nome"])}</b> ({pr["creata"]}): '
                      f'{len(pr["parti"])} pagine, {nrighe} righe Claude<br><small>'
                      + ', '.join(html.escape(e.replace('Sale_con_Marasino_', '')) for e in pr['etichette'])
                      + '</small><table>' + tab + '</table><small>errore sui caratteri rispetto a Claude</small>'
                      '<form method="post">{% csrf_token %}<input type="hidden" name="azione" value="trascrivi_prova">'
                      f'<input type="hidden" name="prova" value="{i}">Trascrivi queste pagine con '
                      f'<select name="modello">{opt_m}</select> <button>Avvia</button></form></div>')

    t = Template('<!doctype html><meta charset=utf-8><title>Addestramento da Claude</title>' + STILE +
                 '<h1>Addestramento da tutte le pagine lette da Claude</h1>' + msg +
                 f'<p>Pagine con trascrizione Claude (almeno 5 righe): <b>{len(pagine)}</b> in {len(per_doc)} registri.</p>'
                 '<details><summary>dettaglio per registro</summary><table>' + righe_doc + '</table></details>'
                 '<form method="post" class="box">{% csrf_token %}<input type="hidden" name="azione" value="addestra"><table>'
                 f'<tr><td>Nuovo modello</td><td><input name="nome" value="{html.escape(nuovo)}"></td></tr>'
                 f'<tr><td>Modello di partenza</td><td><select name="base">{opt_m}</select></td></tr>'
                 '<tr><td>Prova</td><td>tieni da parte 1 pagina ogni <input name="ogni" value="10" size="3"> (0 = nessuna)</td></tr>'
                 '<tr><td>Righe minime per pagina</td><td><input name="righe_min" value="5" size="3"></td></tr>'
                 '<tr><td>Pagine non utili</td><td><label><input type="checkbox" name="escludi" value="1" checked> escludi copertine, frontespizi e pagine vuote</label></td></tr>'
                 '</table><button>Avvia addestramento</button></form>'
                 '<h2 style="font-size:16px">Prove</h2>' + sez_prove +
                 '<p><a href="../campagna/">campagne</a> | <a href="../">scambio</a> | <a href="/">eScriptorium</a></p>')
    return HttpResponse(t.render(RequestContext(request)))
