"""elParet: statistiche sull'archivio indicizzato (cognomi, nomi, comuni, decenni, mesi, longevità, mortalità
infantile, professioni, i cognomi dell'albero di famiglia, qualità dei dati). Calcolate su richiesta, tenute in
cache 30 minuti per utente e comune."""
import re
from collections import Counter, defaultdict

from django.contrib.auth.decorators import login_required
from django.core.cache import cache
from django.http import JsonResponse

from .archivio import _eventi
from .ui import guscio

PRINCIPALI = ('Neonato', 'Defunto', 'Coniuge', 'Sposo', 'Sposa')
MESI = ['gennaio', 'febbraio', 'marzo', 'aprile', 'maggio', 'giugno', 'luglio', 'agosto', 'settembre', 'ottobre', 'novembre', 'dicembre']
# cognomi degli antenati (dal GEDCOM, come nel logo) -> generazione più vicina
FAMIGLIA = {'Zobbio': 'Genitori', 'Camplani': 'Genitori', 'Bertoli': 'Nonni', 'Borghesi': 'Nonni',
            'Rivadossi': 'Bisnonni', 'Montini': 'Bisnonni', 'Minelli': 'Bisnonni', 'Serioli': 'Bisnonni',
            'Maratti': 'Trisnonni', 'Riboldi': 'Trisnonni', 'Bugatti': 'Trisnonni', 'Ottelli': 'Trisnonni', 'Mino': 'Trisnonni',
            'Ghidini': 'Quadrisavoli', 'Pasotti': 'Quadrisavoli', 'Turelli': 'Quadrisavoli', 'Spagnoli': 'Quadrisavoli',
            'Salghetti': 'Quadrisavoli', 'Ardesi': 'Quadrisavoli'}
_UNITA = {'anni': 1, 'anno': 1, 'a': 1, 'mesi': 1 / 12, 'mese': 1 / 12, 'm': 1 / 12, 'settimane': 7 / 365, 'settimana': 7 / 365,
          'giorni': 1 / 365, 'giorno': 1 / 365, 'g': 1 / 365, 'gg': 1 / 365, 'ore': 1 / 8760, 'ora': 1 / 8760}
_RX_TOK = re.compile(r'\d+(?:[.,]\d+)?|[a-zà-ù]+', re.I)


def anni_eta(testo):
    """'anni 85' -> 85; 'mesi 3' -> 0.25; 'anni 2 mesi 6' -> 2.5; '2 anni' -> 2; numero da solo = anni.
    None se non si legge o oltre 115 anni."""
    if not testo:
        return None
    tok = _RX_TOK.findall(testo.lower())
    tot, trovato, usato = 0.0, False, set()
    for i, t in enumerate(tok):
        if not t[0].isdigit():
            continue
        un = None
        if i > 0 and tok[i - 1] in _UNITA and i - 1 not in usato:        # «anni 85» (forma degli atti)
            un = tok[i - 1]
            usato.add(i - 1)
        elif i + 1 < len(tok) and tok[i + 1] in _UNITA:                  # «85 anni»
            un = tok[i + 1]
            usato.add(i + 1)
        tot += float(t.replace(',', '.')) * _UNITA.get(un or 'anni', 1)
        trovato = True
    return round(tot, 2) if trovato and tot <= 115 else None


def _cognome(c):
    c = (c or '').strip(' .,;:?-')
    return c[:1].upper() + c[1:].lower() if len(c) > 1 else ''


def _nome(n):
    n = (n or '').strip().split(' ')[0].strip(' .,;:?-')
    return n[:1].upper() + n[1:].lower() if len(n) > 1 else ''


def calcola(user, comune='', origine=''):
    from .models import CognomeEscluso
    escluse = set(CognomeEscluso.objects.values_list('cognome', flat=True))
    ev = _eventi(user)
    if comune:
        ev = ev.filter(fonte__comune=comune)
    if origine in ('Indice', 'Atto'):
        ev = ev.filter(origine=origine)
    eventi = list(ev.values('pk', 'tipo', 'origine', 'anno', 'data', 'fonte__comune', 'fonte__documento_id', 'fonte__parte_id',
                            'corretto_a_mano', 'avvisi', 'data_testo'))
    from .models import Relazione
    rel = list(Relazione.objects.filter(evento__in=ev).values_list(
        'evento_id', 'ruolo', 'persona__cognome', 'persona__nomi', 'persona__sesso', 'persona__eta', 'persona__professione'))
    E = {e['pk']: e for e in eventi}

    # --- per tipo
    pt = defaultdict(lambda: {'n': 0, 'indice': 0, 'atto': 0, 'anni': []})
    for e in eventi:
        t = pt[e['tipo']]
        t['n'] += 1
        t['indice' if e['origine'] == 'Indice' else 'atto'] += 1
        if e['anno']:
            t['anni'].append(e['anno'])
    tipi = [{'id': k, 'tipo': k, 'eventi': v['n'], 'indice': v['indice'], 'atto': v['atto'],
             'primo': min(v['anni']) if v['anni'] else '', 'ultimo': max(v['anni']) if v['anni'] else ''} for k, v in pt.items()]

    # --- persone
    cg = defaultdict(lambda: {'n': 0, 'princ': 0, 'comuni': Counter(), 'anni': []})
    nomi = {'M': Counter(), 'F': Counter()}
    prof = Counter()
    longevi, eta_morte, eta_sposi = [], defaultdict(list), {'M': [], 'F': []}
    persone = 0
    for eid, ruolo, cog, nom, sesso, eta, pro in rel:
        e = E.get(eid)
        if not e:
            continue
        persone += 1
        c = _cognome(cog)
        if c and c not in escluse:
            x = cg[c]
            x['n'] += 1
            if ruolo in PRINCIPALI:
                x['princ'] += 1
            if e['fonte__comune']:
                x['comuni'][e['fonte__comune']] += 1
            if e['anno']:
                x['anni'].append(e['anno'])
        n = _nome(nom)
        if n and sesso in nomi and ruolo in ('Neonato', 'Defunto', 'Coniuge', 'Sposo', 'Sposa', 'Padre', 'Madre'):
            nomi[sesso][n] += 1
        if pro and pro.strip() and len(pro.strip()) > 2:
            prof[pro.strip().lower()] += 1
        a = anni_eta(eta)
        if a is not None:
            if ruolo == 'Defunto':
                eta_morte[(e['anno'] // 10 * 10) if e['anno'] else None].append(a)
                longevi.append((a, c, (nom or '').strip(), e['anno'] or '', e['fonte__comune'] or '', eid))
            elif ruolo in ('Coniuge', 'Sposo', 'Sposa') and e['tipo'] == 'Matrimonio' and 14 <= a <= 90:
                s = sesso or ('M' if ruolo == 'Sposo' else 'F' if ruolo == 'Sposa' else '')
                if s in eta_sposi:
                    eta_sposi[s].append(a)

    def anni_txt(v):
        return f'{min(v)}–{max(v)}' if v else ''

    cognomi = sorted(({'id': k, 'cognome': k, 'occorrenze': v['n'], 'principale': v['princ'], 'comuni': len(v['comuni']),
                       'comune': v['comuni'].most_common(1)[0][0] if v['comuni'] else '', 'anni': anni_txt(v['anni']),
                       'albero': FAMIGLIA.get(k, '')} for k, v in cg.items()), key=lambda r: -r['occorrenze'])
    famiglia = [{'id': k, 'cognome': k, 'generazione': g, 'occorrenze': cg[k]['n'] if k in cg else 0,
                 'comune': cg[k]['comuni'].most_common(1)[0][0] if k in cg and cg[k]['comuni'] else '',
                 'anni': anni_txt(cg[k]['anni']) if k in cg else '',
                 'posizione': next((i + 1 for i, r in enumerate(cognomi) if r['cognome'] == k), '')} for k, g in FAMIGLIA.items()]

    # --- comuni
    pc = defaultdict(lambda: {'Nascita': 0, 'Morte': 0, 'Matrimonio': 0, 'tot': 0, 'anni': [], 'cg': Counter()})
    for e in eventi:
        x = pc[e['fonte__comune'] or '(non indicato)']
        x['tot'] += 1
        if e['tipo'] in x:
            x[e['tipo']] += 1
        if e['anno']:
            x['anni'].append(e['anno'])
    for eid, ruolo, cog, *_ in rel:
        e = E.get(eid)
        if e and ruolo in PRINCIPALI and _cognome(cog):
            pc[e['fonte__comune'] or '(non indicato)']['cg'][_cognome(cog)] += 1
    comuni = [{'id': k, 'comune': k, 'eventi': v['tot'], 'nascite': v['Nascita'], 'morti': v['Morte'], 'matrimoni': v['Matrimonio'],
               'cognomi': len(v['cg']), 'top': ', '.join(c for c, _ in v['cg'].most_common(3)), 'anni': anni_txt(v['anni'])}
              for k, v in pc.items()]

    # --- decenni, anni, mesi
    dec = defaultdict(Counter)
    per_anno = defaultdict(Counter)
    mesi = defaultdict(Counter)
    for e in eventi:
        if e['anno']:
            dec[e['anno'] // 10 * 10][e['tipo']] += 1
            per_anno[e['anno']][e['tipo']] += 1
        if e['data'] and e['tipo'] in ('Nascita', 'Morte', 'Matrimonio'):
            mesi[e['data'].month][e['tipo']] += 1
    decenni = [{'id': d, 'decennio': f'{d}–{d + 9}', 'nascite': c['Nascita'], 'morti': c['Morte'], 'matrimoni': c['Matrimonio'],
                'saldo': c['Nascita'] - c['Morte'],
                'eta': round(sum(eta_morte[d]) / len(eta_morte[d]), 1) if eta_morte.get(d) else ''} for d, c in sorted(dec.items())]
    morti_anno = [(a, c['Morte']) for a, c in per_anno.items() if c['Morte']]
    media = sum(n for _, n in morti_anno) / len(morti_anno) if morti_anno else 0
    anni_neri = sorted(({'id': a, 'anno': a, 'morti': n, 'nascite': per_anno[a]['Nascita'],
                         'rapporto': round(n / media, 2) if media else ''} for a, n in morti_anno), key=lambda r: -r['morti'])[:15]
    tot_mesi = {t: sum(mesi[m][t] for m in mesi) or 1 for t in ('Nascita', 'Morte', 'Matrimonio')}
    mesi_r = [{'id': m, 'n': m, 'mese': MESI[m - 1], 'nascite': mesi[m]['Nascita'], 'morti': mesi[m]['Morte'], 'matrimoni': mesi[m]['Matrimonio'],
               'pn': round(100 * mesi[m]['Nascita'] / tot_mesi['Nascita'], 1), 'pm': round(100 * mesi[m]['Morte'] / tot_mesi['Morte'], 1),
               'pmat': round(100 * mesi[m]['Matrimonio'] / tot_mesi['Matrimonio'], 1)} for m in range(1, 13)]

    # --- longevità e mortalità infantile
    longevi.sort(key=lambda x: -x[0])
    lon = [{'id': eid, 'n': i + 1, 'cognome': c, 'nome': n, 'eta': a, 'anno': y, 'comune': co}
           for i, (a, c, n, y, co, eid) in enumerate(longevi[:30])]
    infantile = []
    for d in sorted(k for k in eta_morte if k is not None):
        v = eta_morte[d]
        u1 = sum(1 for a in v if a < 1)
        u5 = sum(1 for a in v if a < 5)
        o80 = sum(1 for a in v if a >= 80)
        infantile.append({'id': d, 'decennio': f'{d}–{d + 9}', 'morti': len(v), 'u1': u1, 'p1': round(100 * u1 / len(v), 1),
                          'u5': u5, 'p5': round(100 * u5 / len(v), 1), 'o80': o80, 'p80': round(100 * o80 / len(v), 1),
                          'media': round(sum(v) / len(v), 1),
                          'media5': round(sum(a for a in v if a >= 5) / max(1, len(v) - u5), 1)})

    # --- riepilogo
    tutte_eta = [a for v in eta_morte.values() for a in v]
    anni_tutti = [e['anno'] for e in eventi if e['anno']]
    con_data = sum(1 for e in eventi if e['data'])
    riep = [
        ('Eventi indicizzati', len(eventi), ''),
        ('Persone citate (tutti i ruoli)', persone, ''),
        ('Cognomi diversi', len(cg), ''),
        ('Cognome più diffuso', cognomi[0]['cognome'] if cognomi else '', f'{cognomi[0]["occorrenze"]} volte' if cognomi else ''),
        ('Nome maschile più diffuso', nomi['M'].most_common(1)[0][0] if nomi['M'] else '', f'{nomi["M"].most_common(1)[0][1]} volte' if nomi['M'] else ''),
        ('Nome femminile più diffuso', nomi['F'].most_common(1)[0][0] if nomi['F'] else '', f'{nomi["F"].most_common(1)[0][1]} volte' if nomi['F'] else ''),
        ('Comuni', len(pc), ''),
        ('Registri', len({e['fonte__documento_id'] for e in eventi}), ''),
        ('Pagine con almeno un evento', len({e['fonte__parte_id'] for e in eventi}), ''),
        ('Anni coperti', anni_txt(anni_tutti), f'{max(anni_tutti) - min(anni_tutti) + 1} anni' if anni_tutti else ''),
        ('Persona più anziana', f'{longevi[0][1]} {longevi[0][2]}'.strip() if longevi else '',
         f'{longevi[0][0]:g} anni · morte nel {longevi[0][3]}' + (f' a {longevi[0][4]}' if longevi[0][4] else '') if longevi else ''),
        ('Età media alla morte', round(sum(tutte_eta) / len(tutte_eta), 1) if tutte_eta else '', f'su {len(tutte_eta)} morti con età letta'),
        ('Morti sotto i 5 anni', f'{round(100 * sum(1 for a in tutte_eta if a < 5) / len(tutte_eta), 1)}%' if tutte_eta else '', 'dei morti con età letta'),
        ('Età media degli sposi', round(sum(eta_sposi['M']) / len(eta_sposi['M']), 1) if eta_sposi['M'] else '', f'su {len(eta_sposi["M"])} matrimoni'),
        ('Età media delle spose', round(sum(eta_sposi['F']) / len(eta_sposi['F']), 1) if eta_sposi['F'] else '', f'su {len(eta_sposi["F"])} matrimoni'),
        ('Anno con più morti', anni_neri[0]['anno'] if anni_neri else '', f'{anni_neri[0]["morti"]} morti, {anni_neri[0]["rapporto"]} volte la media' if anni_neri else ''),
        ('Eventi con data completa', f'{round(100 * con_data / len(eventi), 1)}%' if eventi else '', f'{con_data} su {len(eventi)}'),
        ('Corretti a mano', sum(1 for e in eventi if e['corretto_a_mano']), ''),
        ('Con note', sum(1 for e in eventi if e['avvisi']), ''),
    ]
    riepilogo = [{'id': i, 'voce': a, 'valore': b, 'dettaglio': c} for i, (a, b, c) in enumerate(riep)]
    return {
        'riepilogo': riepilogo, 'tipi': tipi, 'cognomi': cognomi[:200], 'famiglia': famiglia, 'comuni': comuni,
        'nomi_m': [{'id': k, 'nome': k, 'n': v} for k, v in nomi['M'].most_common(40)],
        'nomi_f': [{'id': k, 'nome': k, 'n': v} for k, v in nomi['F'].most_common(40)],
        'professioni': [{'id': k, 'professione': k, 'n': v} for k, v in prof.most_common(40)],
        'decenni': decenni, 'anni_neri': anni_neri, 'mesi': mesi_r, 'longevi': lon, 'infantile': infantile,
        'elenco_comuni': sorted(set(_eventi(user).values_list('fonte__comune', flat=True)) - {''}),
    }


def _virgole(x):
    """Decimali all'italiana: 32.9 -> '32,9' (anche dentro i testi tipo '80.4%')."""
    if isinstance(x, float):
        return f'{x:g}'.replace('.', ',')
    if isinstance(x, str):
        return re.sub(r'(?<=\d)\.(?=\d)', ',', x)
    if isinstance(x, list):
        return [_virgole(v) for v in x]
    if isinstance(x, dict):
        return {k: (v if k in ('id', 'cognome', 'nome', 'comune', 'professione', 'voce') else _virgole(v)) for k, v in x.items()}
    return x


@login_required
def statistiche_dati(request):
    comune, origine = request.GET.get('comune', ''), request.GET.get('origine', '')
    chiave = f'elparet:statistiche:{request.user.pk}:{comune}:{origine}'
    d = None if request.GET.get('ricalcola') else cache.get(chiave)
    if d is None:
        d = _virgole(calcola(request.user, comune, origine))
        cache.set(chiave, d, 30 * 60)
    return JsonResponse(d)


SEZIONI = [
    ('riepilogo', 'Riepilogo', 'L\'archivio in numeri. Con «indici e atti» lo stesso evento può contare due volte (voce d\'indice + atto): per i conti precisi scegli una sola fonte.'),
    ('famiglia', 'I cognomi del tuo albero', 'Gli antenati del logo: quante volte compare ogni cognome e dove. Posizione = classifica tra tutti i cognomi.'),
    ('cognomi', 'Cognomi più diffusi', 'Occorrenze = persone con quel cognome in qualsiasi ruolo; principale = neonato, defunto o sposo/a.'),
    ('longevi', 'Le persone più anziane', 'Dall\'età scritta nell\'atto di morte (indicativa: spesso arrotondata). Clic = l\'evento.'),
    ('tipi', 'Eventi per tipo', ''),
    ('comuni', 'Comuni', ''),
    ('decenni', 'Per decennio', 'Saldo = nascite meno morti; età = età media alla morte.'),
    ('anni_neri', 'Anni con più morti', 'Rapporto = morti dell\'anno diviso la media annua: sopra 1,5 di solito c\'è un\'epidemia o una carestia.'),
    ('mesi', 'Stagioni', 'In che mese si nasceva, si moriva e ci si sposava (% sul totale di ogni tipo).'),
    ('infantile', 'Mortalità per età', 'Solo morti con età letta. Media dai 5 anni = speranza di vita per chi superava l\'infanzia.'),
    ('nomi_m', 'Nomi maschili', 'Primo nome; neonati, defunti, sposi e genitori.'),
    ('nomi_f', 'Nomi femminili', ''),
    ('professioni', 'Professioni', 'Come scritte negli atti.'),
]

COLONNE = r"""{
riepilogo:[{k:'voce',n:'Voce',cls:'b'},{k:'valore',n:'Valore'},{k:'dettaglio',n:'Dettaglio',cls:'muted'}],
famiglia:[{k:'cognome',n:'Cognome',cls:'b'},{k:'generazione',n:'Dal livello'},{k:'occorrenze',n:'Occorrenze',cls:'num',html:barra('famiglia','occorrenze')},{k:'posizione',n:'Posizione',cls:'num'},{k:'comune',n:'Comune principale'},{k:'anni',n:'Anni'}],
cognomi:[{k:'cognome',n:'Cognome',cls:'b'},{k:'occorrenze',n:'Occorrenze',cls:'num',html:barra('cognomi','occorrenze')},{k:'principale',n:'Principale',cls:'num'},{k:'comuni',n:'Comuni',cls:'num'},{k:'comune',n:'Comune principale'},{k:'anni',n:'Anni'},{k:'albero',n:'Nel tuo albero'}],
longevi:[{k:'n',n:'N.',cls:'num'},{k:'cognome',n:'Cognome',cls:'b'},{k:'nome',n:'Nome'},{k:'eta',n:'Età (anni)',cls:'num'},{k:'anno',n:'Morte (anno)',cls:'num'},{k:'comune',n:'Comune'}],
comuni:[{k:'comune',n:'Comune',cls:'b'},{k:'eventi',n:'Eventi',cls:'num',html:barra('comuni','eventi')},{k:'nascite',n:'Nascite',cls:'num'},{k:'morti',n:'Morti',cls:'num'},{k:'matrimoni',n:'Matrimoni',cls:'num'},{k:'cognomi',n:'Cognomi',cls:'num'},{k:'top',n:'Cognomi più frequenti'},{k:'anni',n:'Anni'}],
tipi:[{k:'tipo',n:'Tipo',cls:'b'},{k:'eventi',n:'Eventi',cls:'num',html:barra('tipi','eventi')},{k:'indice',n:'Da indice',cls:'num'},{k:'atto',n:'Da atto',cls:'num'},{k:'primo',n:'Primo anno',cls:'num'},{k:'ultimo',n:'Ultimo anno',cls:'num'}],
decenni:[{k:'decennio',n:'Decennio',cls:'b'},{k:'nascite',n:'Nascite',cls:'num',html:barra('decenni','nascite')},{k:'morti',n:'Morti',cls:'num',html:barra('decenni','morti')},{k:'matrimoni',n:'Matrimoni',cls:'num'},{k:'saldo',n:'Saldo',cls:'num'},{k:'eta',n:'Età media alla morte (anni)',cls:'num'}],
anni_neri:[{k:'anno',n:'Anno',cls:'b'},{k:'morti',n:'Morti',cls:'num',html:barra('anni_neri','morti')},{k:'nascite',n:'Nascite',cls:'num'},{k:'rapporto',n:'Rapporto sulla media',cls:'num'}],
infantile:[{k:'decennio',n:'Decennio',cls:'b'},{k:'morti',n:'Morti con età',cls:'num'},{k:'u1',n:'< 1 anno',cls:'num'},{k:'p1',n:'< 1 anno (%)',cls:'num',html:barra('infantile','p1')},{k:'u5',n:'< 5 anni',cls:'num'},{k:'p5',n:'< 5 anni (%)',cls:'num'},{k:'o80',n:'≥ 80 anni',cls:'num'},{k:'p80',n:'≥ 80 anni (%)',cls:'num'},{k:'media',n:'Età media (anni)',cls:'num'},{k:'media5',n:'Età media dai 5 anni (anni)',cls:'num'}],
mesi:[{k:'n',n:'N.',cls:'num'},{k:'mese',n:'Mese',cls:'b'},{k:'pn',n:'Nascite (%)',cls:'num',html:barra('mesi','pn')},{k:'pm',n:'Morti (%)',cls:'num',html:barra('mesi','pm')},{k:'pmat',n:'Matrimoni (%)',cls:'num',html:barra('mesi','pmat')}],
nomi_m:[{k:'nome',n:'Nome',cls:'b'},{k:'n',n:'Occorrenze',cls:'num',html:barra('nomi_m','n')}],
nomi_f:[{k:'nome',n:'Nome',cls:'b'},{k:'n',n:'Occorrenze',cls:'num',html:barra('nomi_f','n')}],
professioni:[{k:'professione',n:'Professione',cls:'b'},{k:'n',n:'Occorrenze',cls:'num',html:barra('professioni','n')}]
}"""

ORDINE = {'riepilogo': ('id', 1), 'famiglia': ('occorrenze', -1), 'cognomi': ('occorrenze', -1), 'longevi': ('n', 1), 'comuni': ('eventi', -1),
          'tipi': ('eventi', -1), 'decenni': ('decennio', 1), 'anni_neri': ('morti', -1), 'infantile': ('decennio', 1), 'mesi': ('n', 1),
          'nomi_m': ('n', -1), 'nomi_f': ('n', -1), 'professioni': ('n', -1)}


@login_required
def statistiche(request):
    import json
    sez = ''.join(
        f'<div class="card flat st" id="s-{k}"><div class="row wrap"><h2>{t}</h2><span class="small muted">{d}</span>'
        f'<span class="grow"></span><span class="small" id="c-{k}"></span></div><div id="t-{k}" class="st-t"></div></div>'
        for k, t, d in SEZIONI)
    indice = ''.join(f'<a class="btn btn-o btn-s" href="#s-{k}">{t}</a>' for k, t, _ in SEZIONI)
    corpo = (
        '<style>.st-g{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,560px),1fr));gap:var(--g)}'
        '.st-t{max-height:420px;overflow:auto}.st{min-width:0;scroll-margin-top:calc(var(--barh) + 8px)}'
        '.bar{display:flex;align-items:center;gap:6px;justify-content:flex-end}.bar i{display:inline-block;height:8px;border-radius:2px;background:var(--p);opacity:.55;min-width:1px}'
        '#s-cognomi,#s-comuni,#s-infantile,#s-decenni{grid-column:1/-1}</style>'
        '<div class="col"><div class="row wrap"><h1>Statistiche</h1><span class="muted small" id="tot"></span><span class="grow"></span>'
        '<label class="small">Comune <select id="comune"><option value="">tutti</option></select></label>'
        '<label class="small">Fonte <select id="origine"><option value="">indici e atti</option><option value="Atto">solo atti</option><option value="Indice">solo indici</option></select></label>'
        '<button class="btn btn-o btn-s" id="ricalcola"><span class="ms">refresh</span>Ricalcola</button></div>'
        f'<div class="row wrap small">{indice}</div><div class="st-g">{sez}</div></div>')
    js = r"""
var D=null,TAB={},ORD=%ORD%;
function barra(sez,k){return function(r){var nu=function(v){return +String(v).replace(',','.')||0},mx=Math.max.apply(null,D[sez].map(function(x){return nu(x[k])}))||1;
 return '<span class="bar">'+ELP.esc(String(r[k]))+'<i style="width:'+Math.round(60*nu(r[k])/mx)+'px"></i></span>'}}
var COLS=%COLS%;
var NIN={longevi:3,mesi:2};   /* quante colonne iniziali sono la chiave della riga (INPUT); le altre sono conteggi (OUTPUT) */
function carica(ric){var c=document.getElementById('comune').value;document.getElementById('tot').textContent='calcolo in corso…';
 fetch('/statistiche/dati.json?comune='+encodeURIComponent(c)+'&origine='+document.getElementById('origine').value+(ric?'&ricalcola=1':''),{credentials:'same-origin'}).then(function(r){return r.json()}).then(function(d){D=d;
  var sel=document.getElementById('comune');if(sel.options.length<2)d.elenco_comuni.forEach(function(x){var o=document.createElement('option');o.textContent=x;sel.appendChild(o)});
  document.getElementById('tot').textContent=(c?c+' · ':'')+'calcolate alle '+new Date().toLocaleTimeString('it-IT');
  Object.keys(COLS).forEach(function(k){if(!TAB[k])TAB[k]=new ElTab(document.getElementById('t-'+k),{cols:ELP.trePos(COLS[k],NIN[k]||1,0),gruppi:ELP.G,fisse:0,ordina:ORD[k][0]||null,dir:ORD[k][1],conta:document.getElementById('c-'+k),
   clic:k==='longevi'?function(r){location.href='/archivio/evento/'+r.id+'/'}:k==='cognomi'||k==='famiglia'?function(r){location.href='/?q='+encodeURIComponent(r.cognome)}:function(){}});
   TAB[k].dati(d[k]||[])})})}
document.getElementById('comune').onchange=document.getElementById('origine').onchange=function(){carica(false)};
document.getElementById('ricalcola').onclick=function(){carica(true)};
carica(false);
""".replace('%COLS%', COLONNE).replace('%ORD%', json.dumps(ORDINE))
    return guscio(request, 'Statistiche', 'statistiche', corpo, js)


# ---------------------------------------------------------------- pulizia dei cognomi (letture sbagliate)
_PAROLE_COMUNI = {'di', 'dio', 'il', 'nome', 'numero', 'del', 'della', 'dei', 'degli', 'nei', 'la', 'le', 'lo', 'un', 'una',
                  'che', 'fu', 'fa', 'detto', 'figlio', 'figlia', 'anni', 'ignoto', 'sconosciuto'}


def motivo_sospetto(c):
    """Perché un cognome sembra una lettura sbagliata; None se sembra un cognome."""
    t = (c or '').strip()
    if len(t) <= 2:
        return 'troppo corto'
    if re.search(r"'", t) and len(t) <= 6:
        return 'articolo attaccato o staccato'
    if re.search(r'[^A-Za-zÀ-ÿ\'\- ]', t):
        return 'simboli o cifre'
    if t.lower() in _PAROLE_COMUNI:
        return 'parola comune'
    return None


@login_required
def pulizia_cognomi_json(request):
    """Cognomi sospetti con il numero di occorrenze e se sono già esclusi."""
    from .models import CognomeEscluso
    if request.method == 'POST':
        import json
        d = json.loads(request.body or b'{}')
        c = _cognome(d.get('cognome'))
        if not c:
            return JsonResponse({'errore': 'cognome vuoto'}, status=400)
        if d.get('escludi'):
            CognomeEscluso.objects.get_or_create(cognome=c, defaults={'motivo': (d.get('motivo') or '')[:200], 'utente': request.user.username})
        else:
            CognomeEscluso.objects.filter(cognome=c).delete()
        return JsonResponse({'ok': True, 'cognome': c, 'escluso': bool(d.get('escludi'))})
    escluse = set(CognomeEscluso.objects.values_list('cognome', flat=True))
    dati = calcola(request.user)
    righe = []
    for x in dati.get('cognomi', []):
        m = motivo_sospetto(x['cognome'])
        if m or x['cognome'] in escluse:
            righe.append({'id': x['cognome'], 'cognome': x['cognome'], 'occorrenze': x['occorrenze'], 'motivo': m or '',
                          'escluso': x['cognome'] in escluse})
    return JsonResponse({'righe': righe})


@login_required
def pulizia_cognomi(request):
    from .ui import guscio
    corpo = (
        '<section class="card" style="max-width:1000px;margin:12px auto;padding:var(--py) var(--px)">'
        '<h2 style="margin:0 0 4px">Cognomi da pulire</h2>'
        '<p class="small muted">Letture sbagliate del testo (articoli, parole comuni, frammenti). «Escludi» le toglie dalle statistiche: '
        'l\'archivio non cambia e si possono riammettere in ogni momento. Controlla la colonna Occorrenze prima di escludere.</p>'
        '<div class="row wrap" style="gap:8px;margin:6px 0"><button class="btn btn-f btn-s" id="pc-escludi">Escludi le righe scelte</button>'
        '<button class="btn btn-o btn-s" id="pc-riammetti">Riammetti le righe scelte</button><span class="small muted" id="pc-info"></span></div>'
        '<div class="card flat" id="pc-tab"></div></section>'
        '<script>(function(){var tab=null,dati=[];'
        'function carica(){fetch("/statistiche/cognomi.json",{credentials:"same-origin"}).then(function(r){return r.json()}).then(function(d){dati=d.righe;'
        'var cols=ELP.tre([{k:"cognome",n:"Cognome",cls:"b"},{k:"occorrenze",n:"Occorrenze",cls:"num"},{k:"motivo",n:"Motivo"},{k:"stato",n:"Stato"}],{cognome:"in",occorrenze:"in",motivo:"par",stato:"out"});'
        'dati.forEach(function(x){x.stato=x.escluso?"escluso":"da pulire"});'
        'document.getElementById("pc-tab").innerHTML="";tab=new ElTab(document.getElementById("pc-tab"),{cols:cols,gruppi:ELP.G,scelta:true,fisse:0,ordina:"occorrenze",dir:-1});tab.dati(dati);'
        'document.getElementById("pc-info").textContent=dati.length+" cognomi sospetti"})}'
        'function invia(escludi){var s=tab?tab.scelte():[];if(!s.length){document.getElementById("pc-info").textContent="Scegli almeno una riga.";return}'
        'var n=0;(function passo(i){if(i>=s.length){document.getElementById("pc-info").textContent=(escludi?"Esclusi ":"Riammessi ")+n+" cognomi.";carica();return}'
        'fetch("/statistiche/cognomi.json",{method:"POST",credentials:"same-origin",headers:{"Content-Type":"application/json","X-CSRFToken":ELP.csrf()},body:JSON.stringify({cognome:s[i].cognome,escludi:escludi,motivo:s[i].motivo})}).then(function(){n++;passo(i+1)})})(0)}'
        'document.getElementById("pc-escludi").onclick=function(){invia(true)};document.getElementById("pc-riammetti").onclick=function(){invia(false)};'
        'carica()})();</script>')
    return guscio(request, 'Cognomi da pulire', 'statistiche', corpo)
