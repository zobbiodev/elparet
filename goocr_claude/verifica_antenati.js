/* ---- Verifica: registri nuovi e pagine mancanti rispetto ai documenti di elParet (antenati_verifica.py) ---- */
var tabPan = null, tabVer = null, datiV = [], comuneV = '';
function verifica() {
  fetch('/goocr/claude/antenati/verifica/panoramica.json', { credentials: 'same-origin' }).then(function (r) { return r.json(); }).then(function (d) {
    caricati.ver = 1; el('v-pan').innerHTML = '';
    tabPan = new ElTab(el('v-pan'), {
      cols: ELP.tre([{ k: 'comune', n: 'Comune', cls: 'b' }, { k: 'documenti', n: 'Documenti in elParet', cls: 'num' }, { k: 'antenati', n: 'Registri su Antenati', cls: 'num' },
        { k: 'catalogo', n: 'Catalogo' }, { k: 'nuovi', n: 'Nuovi', cls: 'num' }, { k: 'mancano', n: 'Con pagine mancanti', cls: 'num' }, { k: 'pagine_mancanti', n: 'Pagine mancanti', cls: 'num' },
        { k: 'piu', n: 'Con pagine in più', cls: 'num' }, { k: 'da_verificare', n: 'Pagine da verificare', cls: 'num' }, { k: 'completi', n: 'Completi', cls: 'num' }, { k: 'solo_elparet', n: 'Solo in elParet', cls: 'num' }],
        { comune: 'in', documenti: 'in', antenati: 'par', catalogo: 'par' }),
      gruppi: ELP.G, fisse: 1, ordina: 'comune', clic: function (r) { apriComune(r.comune); }
    });
    tabPan.dati(d.righe);
  });
}
function apriComune(c) {
  comuneV = c; el('v-det').style.display = ''; el('v-com').textContent = c; el('v-info').textContent = 'confronto…';
  fetch('/goocr/claude/antenati/verifica/dettaglio.json?comune=' + encodeURIComponent(c), { credentials: 'same-origin' }).then(function (r) { return r.json(); }).then(function (d) {
    if (d.errore) { el('v-info').textContent = d.errore; return; }
    datiV = d.righe; var t = Object.keys(d.conteggi).map(function (k) { return k + ' ' + d.conteggi[k]; }).join(' · ');
    el('v-riep').textContent = t; disegnaV(); el('v-det').scrollIntoView({ behavior: 'smooth', block: 'nearest' });
  });
}
function righeV() {
  var st = el('v-stato').value, extra = el('v-extra').checked, nov = el('v-nov').checked;
  return datiV.filter(function (r) {
    if (st && r.stato !== st) return false;
    if (!extra && r.stato === 'nuovo' && /copia2|allegati/.test(r.variante)) return false;   // seconde copie e allegati: di solito non interessano
    if (nov && r.novita !== 'sì') return false;
    return true;
  });
}
function selezioneV() {
  var s = tabVer ? tabVer.scelte().filter(function (r) { return r.ark; }) : [];
  el('v-sel').textContent = s.length ? s.length + ' righe scelte.' : 'Nessuna riga scelta.'; el('v-coda').disabled = el('v-aggiungi').disabled = !s.length; return s;
}
function disegnaV() {
  var r = righeV(); el('v-info').textContent = r.length + ' righe'; el('t-ver').innerHTML = '';
  if (!r.length) { el('t-ver').innerHTML = '<div class="small muted" style="padding:14px">Nessun registro con questi filtri.</div>'; selezioneV(); return; }
  tabVer = new ElTab(el('t-ver'), {
    cols: ELP.tre([{ k: 'anni', n: 'Anni' }, { k: 'tipo', n: 'Tipo' }, { k: 'titolo', n: 'Titolo', cls: 'wr' }, { k: 'segnatura', n: 'Segnatura' }, { k: 'fondo', n: 'Fondo', cls: 'wr' },
      { k: 'variante', n: 'Variante' }, { k: 'documenti', n: 'Documenti in elParet', cls: 'wr' },
      { k: 'stato', n: 'Stato' }, { k: 'pagine_elparet', n: 'Pagine elParet', cls: 'num' }, { k: 'pagine_antenati', n: 'Pagine Antenati', cls: 'num' }, { k: 'mancano', n: 'Mancano', cls: 'num' },
      { k: 'fonte', n: 'Attese da' }, { k: 'comparso', n: 'Comparso il' },
      { k: 'link', n: 'Portale', html: function (x) { return x.link ? '<a target="_blank" rel="noopener" href="' + esc(x.link) + '">↗</a>' : ''; } }],
      { anni: 'in', tipo: 'in', titolo: 'in', segnatura: 'in', fondo: 'in', variante: 'par', documenti: 'par' }),
    gruppi: ELP.G, scelta: true, fisse: 0, ordina: 'anni', cambio: selezioneV
  });
  tabVer.dati(r); selezioneV();
}
['v-stato', 'v-extra', 'v-nov'].forEach(function (i) { el(i).onchange = function () { if (comuneV) disegnaV(); }; });
el('v-scegli').onclick = function () {
  if (!tabVer) return; tabVer.righe.forEach(function (r) { if (r.ark && (r.stato === 'nuovo' || r.stato === 'mancano pagine')) tabVer.scelti[r.id] = 1; }); tabVer.disegna(); selezioneV();
};
el('v-coda').onclick = function () { mettiV(false); };
el('v-aggiungi').onclick = function () { mettiV(true); };
function mettiV(aggiungi) {
  var s = selezioneV(); if (!s.length) return;
  var es = elpMettiInCoda(s.map(function (x) { return { ark: x.ark, tit: x.titolo, seg: x.segnatura, fondo: x.fondo, conservato: x.conservato, localita: comuneV }; }), aggiungi);
  if (!es) { el('v-msg').textContent = 'Il browser non permette di salvare la coda.'; return; }
  el('v-msg').innerHTML = (aggiungi ? 'Aggiunti ' + es.nuovi + (es.gia ? ' (' + es.gia + ' c\'erano già)' : '') + ': ' : '') + '<b>' + es.coda.length + ' registri in coda</b>' + (aggiungi ? '' : ', al posto di quelli di prima') + '. Apri <a href="https://antenati.cultura.gov.it/" target="_blank" rel="noopener">Antenati</a>, clicca il preferito «Scarica registri», premi «Collega elParet» e poi «Scarica tutti» (o «Conta pagine» per sapere solo quante pagine hanno).';
}
el('v-agg').onclick = function () {
  if (!comuneV) return; el('v-msg').textContent = 'avvio…';
  fetch('/goocr/claude/antenati/raccolta/avvia.json', { method: 'POST', credentials: 'same-origin', headers: { 'Content-Type': 'application/json', 'X-CSRFToken': ELP.csrf() }, body: JSON.stringify({ comuni: comuneV.replace(/\s*\(.*$/, ''), pausa: 1.5 }) })
    .then(function (r) { return r.json().then(function (j) { return [r.ok, j]; }); }).then(function (x) {
      el('v-msg').innerHTML = x[0] ? 'Aggiornamento avviato: segui l\'avanzamento in <a href="#raccolta" onclick="location.hash=\'raccolta\';location.reload()">Raccolta dal portale</a>. Poi ripremi il comune qui per rivedere il confronto.' : '<span style="color:#d93025">' + esc(x[1].errore || 'errore') + '</span>';
    });
};
