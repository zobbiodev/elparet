/*
 Scarico dei registri di Antenati DAL TUO BROWSER verso elParet (scheda Catalogo > «Scarica nel server»).
 Il server di elParet non può leggere le immagini (il server dei file del portale lo rifiuta con 403), il tuo browser sì: questo codice
 legge manifest e immagini dal portale, come farebbe aprendo il registro, e le manda a elParet una pagina alla volta (POST con la tua
 sessione). Quando un registro è completo, il server compone lo zip nel lotto. Si può fermare e riprendere: le pagine già ricevute non
 si riscaricano. Una pagina alla volta, con pausa. Nessun dato passa da altri server.
*/
(function () {
  var PAUSA = 1500, TENTATIVI = 3, ATTESA = 5000;
  var pausa = function (ms) { return new Promise(function (r) { setTimeout(r, ms); }); };

  function Errore(tipo, messaggio) { var e = new Error(messaggio); e.tipo = tipo; return e; }

  /* richiesta al portale senza credenziali (come fa il preferito dal sito stesso): la distinzione tra i fallimenti serve a spiegare */
  async function portale(url, come) {
    var risp;
    try { risp = await fetch(url, { credentials: 'omit' }); }
    catch (e) { throw Errore('rete', 'il browser non riesce a leggere dal portale: il sito non permette a questa pagina di leggere i file, oppure la rete non risponde'); }
    if (!risp.ok) throw Errore('http' + risp.status, 'il portale ha risposto ' + risp.status + (risp.status === 403 ? ' (accesso rifiutato)' : ''));
    return come === 'json' ? risp.json() : risp.arrayBuffer();
  }

  /* stesso nome del preferito «Scarica registri»: l'importazione del lotto lo riconosce da qui */
  function nomeRegistro(man) {
    var meta = function (k) { var e = (man.metadata || []).find(function (x) { return x.label === k; }); return (e && e.value) || ''; };
    return ((man.label || 'Registro').replace(/\s*\(oggi[^)]*\)/, '').split('>').map(function (x) { return x.trim(); }).slice(-2).join('_') + '_' + meta('Tipologia'))
      .replace(/[^\wÀ-ÿ]+/g, '_').replace(/_+/g, '_').replace(/^_|_$/g, '');
  }

  async function serverGet(base, p) {
    var u = base + 'stato.json?' + new URLSearchParams(p);
    var r = await fetch(u, { credentials: 'same-origin' });
    if (!r.ok) throw Errore('server', 'elParet ha risposto ' + r.status);
    return r.json();
  }

  async function serverInvia(base, csrf, campi, blob) {
    var fd = new FormData();
    Object.keys(campi).forEach(function (k) { fd.append(k, campi[k]); });
    fd.append('file', blob, 'pagina.jpg');
    var r = await fetch(base + 'pagina.json', { method: 'POST', credentials: 'same-origin', headers: { 'X-CSRFToken': csrf }, body: fd });
    var j = {};
    try { j = await r.json(); } catch (e) { /* risposta non JSON */ }
    if (!r.ok) throw Errore('server', 'elParet ha rifiutato la pagina: ' + (j.errore || r.status));
    return j;
  }

  /*
   Un registro. r = {ark, manifest, titolo, fondo, segnatura, conservato, localita}.
   o = {base, csrf, pausa, fermare(), progresso(fatte, tot, byte, n), attesa}.
   Restituisce {zip, pagine, gia, fermato}.
  */
  async function registro(r, o) {
    var base = o.base, attesa = o.attesa == null ? ATTESA : o.attesa, p = o.pausa == null ? PAUSA : o.pausa;
    if (!r.manifest) throw Errore('manifest', 'manca il link di scarico di questo registro');
    var man = await portale(r.manifest, 'json');
    var tele = man.sequences[0].canvases, tot = tele.length, nome = nomeRegistro(man);
    var id = { ark: r.ark, nome: nome, tot: tot };
    var st = await serverGet(base, id);
    if (st.pronto) return { zip: st.pronto, pagine: tot, gia: true };
    var ho = {}; (st.presenti || []).forEach(function (n) { ho[n] = 1; });
    var meta = JSON.stringify({ archivio: r.conservato, fondo: r.fondo, segnatura: r.segnatura, ark: r.ark, comune: r.localita,
      link: 'https://antenati.cultura.gov.it/ark:/12657/' + r.ark });
    var byte = 0, fatte = Object.keys(ho).length, zip = '';
    for (var n = 1; n <= tot; n++) {
      if (ho[n]) continue;
      if (o.fermare && o.fermare()) return { zip: '', pagine: fatte, fermato: true };
      var svc = tele[n - 1].images[0].resource.service['@id'], img = null;
      for (var t = 1; t <= TENTATIVI && !img; t++) {
        try {
          var info = await portale(svc + '/info.json', 'json');
          var max = ((info.profile || []).find(function (x) { return typeof x === 'object'; }) || {}).maxArea || 1e7;
          var w = Math.min(info.width, Math.floor(Math.sqrt(max * info.width / info.height)));
          img = await portale(svc + '/full/' + w + ',/0/default.jpg', 'blob');
        } catch (e) {
          if (t === TENTATIVI || e.tipo === 'http403' || e.tipo === 'rete' && n === 1) throw e;
          await pausa(attesa * t);
        }
      }
      var j = await serverInvia(base, o.csrf, { ark: r.ark, nome: nome, tot: tot, n: n, meta: meta }, new Blob([img], { type: 'image/jpeg' }));
      byte += img.byteLength; fatte++;
      if (j.zip) zip = j.zip;
      if (o.progresso) o.progresso(fatte, tot, byte, n);
      if (n < tot && !zip) await pausa(p);
    }
    return { zip: zip, pagine: tot };
  }

  /*
   Più registri, uno dopo l'altro. o come sopra, più:
   o.inizia(r, i, totale), o.finito(r, esito), o.errore(r, e), o.abbandona(e) per i guai che riguardano tutti (rete, 403).
  */
  async function tutti(righe, o) {
    var esiti = [];
    for (var i = 0; i < righe.length; i++) {
      if (o.fermare && o.fermare()) break;
      var r = righe[i];
      if (o.inizia) o.inizia(r, i, righe.length);
      try {
        var e = await registro(r, o);
        esiti.push({ ark: r.ark, esito: e });
        if (o.finito) o.finito(r, e);
        if (e.fermato) break;
      } catch (err) {
        esiti.push({ ark: r.ark, errore: err.message });
        if (o.errore) o.errore(r, err);
        if ((err.tipo === 'rete' || err.tipo === 'http403' || err.tipo === 'server') && o.abbandona) { o.abbandona(err); break; }
      }
      if (i < righe.length - 1) await pausa(o.pausa == null ? PAUSA : o.pausa);
    }
    return esiti;
  }

  window.ScaricoServer = { registro: registro, tutti: tutti, nomeRegistro: nomeRegistro, PAUSA: PAUSA };
})();
