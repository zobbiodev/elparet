/*
 Finestra di elParet che riceve i registri scaricati dal preferito «Scarica registri» mentre sei sul sito Antenati.
 Perché così: il server dei file del portale (dam-antenati) risponde solo a richieste che arrivano dal sito Antenati stesso (Cloudflare dà 403
 a chiunque altro, anche al tuo browser se la richiesta parte da elParet). Il preferito gira sul sito giusto, scarica le immagini e le manda
 qui con postMessage; questa pagina, che ha la tua sessione di elParet, le carica sul server una alla volta. Si accettano messaggi solo
 dai siti Antenati. Messaggi: «coda» (restituisce i registri messi in coda nel Catalogo), «stato» (pagine già ricevute per un registro),
 «pagina» (una pagina JPEG), «conteggio» (numero di pagine di un registro, per la scheda Verifica).
*/
(function () {
  var ORIGINI = ['https://antenati.cultura.gov.it', 'https://antenati.san.beniculturali.it'];
  var BASE = '/goocr/claude/antenati/registro/', CHIAVE = 'elp_coda_scarico';
  function el(i) { return document.getElementById(i); }
  function csrf() { return ELP.csrf(); }
  var righe = {}, tot = { pagine: 0, byte: 0, registri: 0 };

  function scrivi(testo, errore) {
    var d = document.createElement('div'); if (errore) d.style.color = '#d93025'; d.textContent = testo;
    var l = el('rx-log'); l.appendChild(d); l.scrollTop = l.scrollHeight;
  }
  function stato(t) { el('rx-stato').textContent = t; }
  function riepilogo() { el('rx-tot').textContent = tot.registri + ' registri completi · ' + tot.pagine + ' pagine · ' + (tot.byte / 1048576).toFixed(1) + ' MB ricevuti'; }

  async function serverGet(p) {
    var r = await fetch(BASE + 'stato.json?' + new URLSearchParams(p), { credentials: 'same-origin' });
    if (!r.ok) throw new Error('elParet ha risposto ' + r.status);
    return r.json();
  }
  async function serverInvia(campi, buffer) {
    var fd = new FormData();
    Object.keys(campi).forEach(function (k) { fd.append(k, campi[k]); });
    fd.append('file', new Blob([buffer], { type: 'image/jpeg' }), 'pagina.jpg');
    var r = await fetch(BASE + 'pagina.json', { method: 'POST', credentials: 'same-origin', headers: { 'X-CSRFToken': csrf() }, body: fd });
    var j = {}; try { j = await r.json(); } catch (e) { /* non JSON */ }
    if (!r.ok) throw new Error('elParet ha rifiutato la pagina: ' + (j.errore || r.status));
    return j;
  }

  /* la coda messa dal Catalogo (stesso browser, stessa origine di elParet) */
  function coda() {
    try { return JSON.parse(localStorage.getItem(CHIAVE) || '[]'); } catch (e) { return []; }
  }

  async function gestisci(e) {
    if (ORIGINI.indexOf(e.origin) < 0) return;
    var m = e.data || {};
    if (!m.tipo) return;
    var rispondi = function (r) { r.id = m.id; r.tipo = 'ack'; e.source.postMessage(r, e.origin); };
    try {
      if (m.tipo === 'coda') { var c = coda(); stato('Coda consegnata: ' + c.length + ' registri'); rispondi({ ok: true, coda: c }); return; }
      if (m.tipo === 'stato') { var s = await serverGet({ ark: m.ark, nome: m.nome, tot: m.tot }); rispondi({ ok: true, pronto: s.pronto, presenti: s.presenti || [] }); return; }
      if (m.tipo === 'conteggio') {
        var rc = await fetch(BASE + 'conteggio.json', { method: 'POST', credentials: 'same-origin', headers: { 'Content-Type': 'application/json', 'X-CSRFToken': csrf() }, body: JSON.stringify({ ark: m.ark, tot: m.tot }) });
        if (!rc.ok) throw new Error('elParet ha risposto ' + rc.status);
        tot.conteggi = (tot.conteggi || 0) + 1; stato('Pagine lette: ' + tot.conteggi + ' registri'); rispondi({ ok: true }); return;
      }
      if (m.tipo === 'salta') {       // pagina che il portale non restituisce: elParet la segna e completa il registro senza di lei
        var fd = new FormData();
        ['ark', 'nome', 'tot', 'n'].forEach(function (k) { fd.append(k, m[k]); });
        fd.append('salta', '1');
        var rs = await fetch(BASE + 'pagina.json', { method: 'POST', credentials: 'same-origin', headers: { 'X-CSRFToken': csrf() }, body: fd });
        var js = {}; try { js = await rs.json(); } catch (e) { /* non JSON */ }
        if (!rs.ok) throw new Error('elParet ha rifiutato la segnalazione: ' + (js.errore || rs.status));
        scrivi('↷ ' + m.nome + ': pagina ' + m.n + ' saltata (non disponibile sul portale)');
        if (js.zip) { tot.registri++; scrivi('✓ ' + js.zip + (js.saltate && js.saltate.length ? ' · pagine saltate: ' + js.saltate.join(', ') : '') + ' → comune «' + (js.progetto || '?') + '»'); riepilogo(); }
        rispondi({ ok: true, zip: js.zip || '' }); return;
      }
      if (m.tipo === 'pagina') {
        var r = righe[m.ark] = righe[m.ark] || { nome: m.nome, tot: m.tot, fatte: 0 };
        var j = await serverInvia({ ark: m.ark, nome: m.nome, tot: m.tot, n: m.n, meta: m.meta || '' }, m.buffer);
        r.fatte++; tot.pagine++; tot.byte += m.buffer.byteLength;
        stato(m.nome + ': pagina ' + m.n + ' di ' + m.tot);
        if (j.zip) { tot.registri++; scrivi('✓ ' + j.zip + ' (' + m.tot + ' pagine) → comune «' + (j.progetto || '?') + '» · ' + (j.importazione || '')); }
        riepilogo(); rispondi({ ok: true, zip: j.zip || '' }); return;
      }
    } catch (err) {
      scrivi('✗ ' + (m.nome || m.tipo) + ': ' + err.message, true);
      rispondi({ ok: false, errore: err.message });
    }
  }

  window.addEventListener('message', gestisci);
  /* dice al preferito che siamo pronti (il preferito aspetta questo messaggio dopo aver aperto la finestra) */
  function pronto() {
    if (!window.opener) { stato('Questa finestra va aperta dal preferito «Scarica registri» sul sito Antenati: premi «Collega elParet».'); return; }
    ORIGINI.forEach(function (o) { try { window.opener.postMessage({ tipo: 'pronto' }, o); } catch (e) { /* origine diversa */ } });
    stato('Pronta: torna alla scheda di Antenati e premi «Scarica tutti». Lascia aperta questa finestra.');
  }
  pronto();
  el('rx-coda-n').textContent = coda().length;
  window.setInterval(function () { el('rx-coda-n').textContent = coda().length; }, 5000);
})();
