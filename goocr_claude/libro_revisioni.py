"""Registro delle revisioni dei libri: ogni stampa, file o PDF prende un numero (REV0001, REV0002… per libro) e lascia in archivio
i dati del libro in quel momento (JSON compresso) e il PDF. Nomi: AAAA.MM.DD_REVXXXX_NOMELIBRO. Si aggiunge soltanto: di una
revisione si può correggere solo la nota, e le note di prima restano in opzioni['note_prima']."""
import gzip
import hashlib
import json
import logging
import os

from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.db import IntegrityError, transaction
from django.http import FileResponse, Http404
from django.utils import timezone
from django.views.decorators.http import require_POST

from .api import _corpo, _errore, _json
from .models import RevisioneLibro

log = logging.getLogger(__name__)
CARTELLA = os.path.join(settings.MEDIA_ROOT, 'libri_revisioni')
USCITE = {'stampa': 'Stampa', 'pdf': 'PDF', 'html': 'File HTML'}


def _percorso(r, est):
    os.makedirs(CARTELLA, mode=0o700, exist_ok=True)       # chiusa a nginx: /media/ si legge senza accesso, qui ci sono famiglie
    return os.path.join(CARTELLA, r.sid.replace('/', '_') + '__' + r.nome + est)


def _scrivi(percorso, dati):
    with open(percorso + '.tmp', 'wb') as f:
        f.write(dati)
    os.replace(percorso + '.tmp', percorso)


def _cambiato(r, prima):
    if prima is None:
        return 'prima revisione'
    if r.impronta == prima.impronta:
        return f'stessi dati della REV{prima.numero:04d}'
    d = [f'{n:+d} {nome}' for nome, n in (('persone', r.persone - prima.persone), ('famiglie', r.famiglie - prima.famiglie),
                                          ('atti', r.atti - prima.atti)) if n]
    return ', '.join(d) or 'dati corretti, stessi totali'


def storia(sid):
    out, prima = [], None
    for r in RevisioneLibro.objects.filter(sid=sid).order_by('numero'):
        out.append({'id': r.pk, 'rev': f'REV{r.numero:04d}', 'nome': r.nome, 'data': f'{timezone.localtime(r.data):%d/%m/%Y %H:%M}',
                    'uscita': USCITE.get(r.uscita, r.uscita), 'nota': r.nota, 'cambiato': _cambiato(r, prima), 'persone': r.persone,
                    'famiglie': r.famiglie, 'atti': r.atti, 'pdf': bool(r.pdf_impronta)})
        prima = r
    return out


@login_required
@require_POST
def nuova(request, sid):
    """{uscita: stampa|pdf|html, nota, opzioni}: registra la revisione e fotografa i dati. Torna nome del file e cronistoria."""
    from .libro import dati_da_stampare
    d = _corpo(request) or {}
    if d.get('uscita') not in USCITE:
        return _errore('uscita: stampa, pdf o html')
    libro = dati_da_stampare(sid)
    if libro is None:
        raise Http404
    testo = json.dumps(libro, ensure_ascii=False, sort_keys=True, default=str).encode('utf-8')
    b, fonti = libro['libro'], libro['fonti']
    campi = dict(sid=sid, cognome=b['cognome'], uscita=d['uscita'], nota=_nota(d.get('nota')),
                 opzioni=d.get('opzioni') if isinstance(d.get('opzioni'), dict) else {}, persone=b['persone'], famiglie=b['tavole'],
                 atti=len({x['ep'] for v in fonti.values() for x in v if x.get('ep')}), impronta=hashlib.sha256(testo).hexdigest(),
                 autore=request.user.get_username())
    for _tentativo in range(5):
        try:
            with transaction.atomic():
                ult = RevisioneLibro.objects.filter(sid=sid).order_by('-numero').first()
                r = RevisioneLibro.objects.create(numero=ult.numero + 1 if ult else 1, **campi)
                _scrivi(_percorso(r, '.json.gz'), gzip.compress(testo, mtime=0))   # se la foto dei dati non si scrive, niente numero
            break
        except IntegrityError:                             # due uscite nello stesso istante: si prende il numero dopo
            continue
    else:
        return _errore('revisione non registrata, riprova', 503)
    s = storia(sid)
    return _json({**s[-1], 'storia': s})


def _nota(x):
    return ' '.join(str(x or '').split())[:300]


@login_required
@require_POST
def nota(request, pk):
    """{nota}: corregge la nota di una revisione. Numero, data, dati e PDF archiviato non cambiano; la nota di prima si conserva."""
    d = _corpo(request)
    if not isinstance(d, dict) or not isinstance(d.get('nota'), str):
        return _errore('manca la nota')
    with transaction.atomic():
        r = RevisioneLibro.objects.select_for_update().filter(pk=pk).first()
        if r is None:
            raise Http404
        nuova_nota = _nota(d['nota'])
        if nuova_nota != r.nota:
            r.opzioni = {**(r.opzioni or {}), 'note_prima': [*(r.opzioni or {}).get('note_prima', []), {
                'nota': r.nota, 'fino_al': f'{timezone.localtime():%d/%m/%Y %H:%M}', 'cambiata_da': request.user.get_username()}]}
            r.nota = nuova_nota
            r.save(update_fields=['nota', 'opzioni'])
    return _json({'id': r.pk, 'nota': r.nota})


# Finestra per correggere la nota: la usano la pagina Revisioni e l'indice delle revisioni nel libro. Torna la nota salvata o null.
NOTA_JS = r"""
function notaRevisione(id,titolo,testo){return new Promise(fine=>{
 const d=document.createElement('dialog');d.className='nrv';let esito=null;
 d.innerHTML='<form method="dialog"><h2></h2><textarea maxlength="300" rows="4" aria-label="Nota della revisione"></textarea><p class="nrv-e" role="alert"></p><div><button type="button" data-x>Annulla</button><button type="submit">Salva</button></div></form>';
 const t=d.querySelector('textarea'),b=d.querySelector('[type=submit]'),er=d.querySelector('.nrv-e');d.querySelector('h2').textContent=titolo;t.value=testo;
 d.querySelector('[data-x]').onclick=()=>d.close();d.addEventListener('close',()=>{d.remove();fine(esito)});
 t.addEventListener('keydown',e=>{if(e.key==='Enter'&&!e.shiftKey){e.preventDefault();b.click()}});
 d.querySelector('form').onsubmit=async e=>{e.preventDefault();b.disabled=true;er.textContent='';
  try{const r=await fetch('/goocr/claude/libro/revisioni/'+id+'/nota',{method:'POST',credentials:'same-origin',headers:{'Content-Type':'application/json','X-CSRFToken':ELP.csrf()},body:JSON.stringify({nota:t.value})});
   if(!r.ok)throw new Error('Nota non salvata ('+r.status+'). Riprova.');esito=(await r.json()).nota;d.close()}
  catch(x){er.textContent=x.message;b.disabled=false}};
 document.body.append(d);d.showModal();t.focus();t.select()})}
"""
NOTA_CSS = """
dialog.nrv{font-family:Roboto,system-ui,sans-serif;border:0;border-radius:28px;padding:24px;width:min(520px,calc(100vw - 32px));box-sizing:border-box;background:#fff;color:#1f1f1f;box-shadow:0 4px 8px 3px rgba(0,0,0,.15),0 1px 3px rgba(0,0,0,.3)}
dialog.nrv::backdrop{background:rgba(0,0,0,.32)}
dialog.nrv h2{margin:0 0 16px;font-size:20px;font-weight:400}
dialog.nrv textarea{width:100%;box-sizing:border-box;font:inherit;font-size:14px;line-height:1.5;padding:12px 14px;border:1px solid #747775;border-radius:8px;resize:vertical;background:#fff;color:inherit}
dialog.nrv textarea:focus{outline:2px solid #0b57d0;outline-offset:-1px}
dialog.nrv .nrv-e{margin:6px 2px 0;min-height:18px;font-size:12px;color:#b3261e}
dialog.nrv form>div{display:flex;justify-content:flex-end;gap:8px;margin-top:8px}
dialog.nrv button{font:inherit;font-size:14px;font-weight:500;height:40px;padding:0 20px;border:0;border-radius:20px;background:transparent;color:#0b57d0;cursor:pointer}
dialog.nrv button:hover{background:#0b57d014}dialog.nrv [type=submit]{background:#0b57d0;color:#fff}dialog.nrv [type=submit]:hover{background:#0a4fc0}dialog.nrv button:disabled{opacity:.5}
"""


def archivia_pdf(pk, dati):
    """Il PDF di una revisione si archivia una volta sola: se c'è già non si sostituisce."""
    r = RevisioneLibro.objects.filter(pk=pk, pdf_impronta='').first()
    if r is None:
        return False
    _scrivi(_percorso(r, '.pdf'), dati)
    return bool(RevisioneLibro.objects.filter(pk=pk, pdf_impronta='').update(pdf_impronta=hashlib.sha256(dati).hexdigest()))


@login_required
def scarica(request, pk):
    r = RevisioneLibro.objects.filter(pk=pk).exclude(pdf_impronta='').first()
    if r is None or not os.path.exists(_percorso(r, '.pdf')):
        raise Http404
    return FileResponse(open(_percorso(r, '.pdf'), 'rb'), content_type='application/pdf', as_attachment=True, filename=r.nome + '.pdf')


def _prima(opzioni):
    v = opzioni.get('note_prima') or []
    return 'Modifica la nota' + (''.join(f"\nFino al {x['fino_al']}: {x['nota'] or '(vuota)'}" for x in reversed(v)))


@login_required
def pagina(request):
    from .contatti_pagine import CSS, _esc
    from .ui import guscio, tabella
    dati = []
    for sid in RevisioneLibro.objects.order_by('sid').values_list('sid', flat=True).distinct():
        for x in storia(sid):
            r = RevisioneLibro.objects.get(pk=x['id'])
            o = r.opzioni or {}
            dati.append({'quando': f'{timezone.localtime(r.data):%Y.%m.%d %H:%M}', 'libro': r.cognome, 'rev': x['rev'], 'uscita': x['uscita'],
                         'nome': r.nome, 'nome_h': (f'<a href="/goocr/claude/libro/revisioni/{r.pk}.pdf">{_esc(r.nome)}</a>' if r.pdf_impronta
                                                    else _esc(r.nome) + ' <span class="small muted">(PDF non archiviato)</span>'),
                         'cambiato': x['cambiato'], 'nota': r.nota,
                         'nota_h': (f'<a href="#" role="button" class="nrv-b" data-nota="{r.pk}" data-titolo="{_esc(r.cognome)} {x["rev"]}: nota" data-testo="{_esc(r.nota)}" '
                                    f'title="{_esc(_prima(o))}"><span>{_esc(r.nota) or "<i>aggiungi una nota</i>"}</span> ✎</a>'), 'persone': r.persone, 'famiglie': r.famiglie, 'atti': r.atti,
                         'opz': ', '.join(t for k, t in (('viventi_nascosti', 'viventi nascosti'), ('luoghi', 'luoghi'), ('atti', 'con gli atti'),
                                                         ('nostra_linea', 'la nostra linea')) if o.get(k)), 'autore': r.autore})
    dati.sort(key=lambda x: x['quando'], reverse=True)
    tab = tabella([{'k': 'quando', 'n': 'Data e ora'}, {'k': 'libro', 'n': 'Libro'}, {'k': 'rev', 'n': 'Rev.'}, {'k': 'nome', 'n': 'File', 'h': True},
                   {'k': 'uscita', 'n': 'Uscita'}, {'k': 'cambiato', 'n': 'Rispetto alla precedente', 'cls': 'wr'}, {'k': 'nota', 'n': 'Nota', 'cls': 'wr', 'h': True},
                   {'k': 'persone', 'n': 'Persone'}, {'k': 'famiglie', 'n': 'Famiglie'}, {'k': 'atti', 'n': 'Atti citati'},
                   {'k': 'opz', 'n': 'Opzioni', 'cls': 'wr'}, {'k': 'autore', 'n': 'Autore'}], dati, fisse=1) if dati else '<p>Ancora nessuna revisione.</p>'
    corpo = (CSS + '<style>' + NOTA_CSS + '.rq a.nrv-b{color:inherit;text-decoration:none}'
             '.rq a.nrv-b:hover{text-decoration:underline}.nrv-b i{color:#5f6368}</style><div class="rq"><div><h1>Revisioni dei libri</h1><p class="small muted">Ogni stampa, file o PDF di un libro prende un numero '
             'progressivo e resta qui con il PDF e i dati di quel momento. Le revisioni non si cancellano e non si modificano, tranne la nota: clicca per correggerla. '
             'Il PDF già archiviato resta com\'era. '
             '<a href="/goocr/claude/libro/">Libri di famiglia</a></p></div>' + tab + '</div>')
    return guscio(request, 'Revisioni dei libri', 'albero', corpo, NOTA_JS + """
document.addEventListener('click',async e=>{const b=e.target.closest('[data-nota]');if(!b)return;e.preventDefault();
 if(await notaRevisione(b.dataset.nota,b.dataset.titolo,b.dataset.testo)!==null)location.reload()});""")
