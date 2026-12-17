/*
 Scarica registri da Antenati, un file ZIP per registro (uso personale di ricerca).
 Si avvia con il segnalibro «Registri Antenati» trascinato dalla scheda Antenati di elParet.
 Apri Antenati in una scheda, cerca il comune, clicca il segnalibro: appare il pannello in alto a destra.
 Pagine vuoto = tutte, oppure es. 12-20. «Scarica tutti» mette in coda i registri visibili non ancora scaricati.
 Gli ZIP finiscono nei Download: caricali nella scheda Caricamento di elParet.
 «Importa» accetta anche il file «coda_scarico_antenati_….json» preparato nel Catalogo di elParet.
 «Collega elParet» (se il preferito è stato trascinato dalla scheda Antenati di elParet): apre la finestra «Ricevo da Antenati» di elParet, ne prende la
 coda messa dal Catalogo e, da quel momento, i registri non finiscono più come zip nei Download ma vanno direttamente a elParet, una pagina alla volta
 (messaggio tra finestre: il server dei file del portale accetta solo richieste che partono da questo sito, quindi è questo preferito a scaricare).
*/
(() => {
  const vecchio = document.getElementById('azd');
  if (vecchio) { vecchio.style.display = 'flex'; return; }
  const $ = id => document.getElementById(id);
  /* letture dal portale SENZA cookie (il portale ne crea a ogni richiesta: dopo uno scarico lungo l'intestazione supera il limite
     del suo server e risponde 400). Se però il portale risponde 403 (Cloudflare), riprova una volta con i cookie. */
  const e_html = r => (r.headers.get('content-type') || '').includes('text/html');
  const portale = async (url, opz) => {
    // le pagine dei registri (/ark:/…) e quelle della ricerca sono HTML per natura: per loro l'HTML non è un blocco
    const html_atteso = /\/ark:\/|\/search-registry\//.test(url);
    const sospetta = r => r.status === 403 || (!html_atteso && e_html(r));
    let r = await fetch(url, Object.assign({ credentials: 'omit' }, opz || {}));
    if (r.status === 429) { frena(r); throw Errore_portale('il portale chiede di rallentare (429): rallento e riprovo'); }
    // 403, oppure 200 con una pagina HTML (verifica o blocco di Cloudflare) invece dei dati: si riprova con i cookie
    if (sospetta(r)) {
      r = await fetch(url, Object.assign({ credentials: 'same-origin' }, opz || {}));
      if (sospetta(r)) throw Errore_portale('il portale risponde con una pagina di verifica o di blocco invece dei dati: aspetta qualche minuto, poi riprova');
    }
    return r;
  };
  function Errore_portale(m) { return new Error(m); }
  /* 429 = il portale chiede di rallentare: si dimezzano i registri insieme e si raddoppia la pausa tra le pagine, al massimo una volta
     al minuto (le richieste già partite possono dare 429 tutte insieme). Vale per questa sessione: i valori scelti nel pannello restano. */
  let frenatoIl = 0;
  function frena(r) {
    if (Date.now() - frenatoIl < 60000) return;
    frenatoIl = Date.now();
    par.conc = Math.max(1, Math.floor(par.conc / 2));
    pausaPag = Math.min(tetto(), Math.max(pausaPag * 2, 1000));
    const dopo = +(r.headers.get('retry-after') || 0);
    if (dopo > 0) pausaPag = Math.min(60000, Math.max(pausaPag, dopo * 1000));
    const i = document.getElementById('azd-info');
    if (i) i.textContent = 'Il portale ha chiesto di rallentare (429): ora ' + par.conc + (par.conc > 1 ? ' registri insieme' : ' registro alla volta') + ', pausa ' + (pausaPag / 1000).toFixed(1).replace('.', ',') + ' s tra le pagine.';
  }
  const pausa = ms => new Promise(r => setTimeout(r, ms));
  const esc = s => String(s).replace(/[&<>"]/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;'})[c]);
  const oggi = () => new Date().toLocaleDateString('it-IT');
  const durata = s => s >= 3600 ? Math.floor(s / 3600) + ' h ' + Math.round(s % 3600 / 60) + ' min' : s >= 60 ? Math.round(s / 60) + ' min' : Math.round(s) + ' s';

  const stile = document.createElement('style');
  stile.textContent =
    '#azd{position:fixed;top:6px;right:6px;width:min(1000px,calc(100vw - 12px));max-height:calc(100vh - 12px);display:flex;flex-direction:column;background:#fffdf8;color:#24211c;border:1px solid #b9ae98;box-shadow:0 6px 24px rgba(0,0,0,.25);font:11.5px/1.25 system-ui,sans-serif;z-index:2147483647}' +
    '#azd *{box-sizing:border-box}' +
    '#azd .h{display:flex;gap:4px;align-items:center;padding:4px 8px;background:#6b3e26;color:#fff}' +
    '#azd .h b{flex:1}' +
    '#azd button{font:inherit;cursor:pointer;border:1px solid #6b3e26;background:#6b3e26;color:#fff;padding:1px 7px;border-radius:3px}' +
    '#azd button.g{background:transparent;color:#6b3e26}' +
    '#azd .h button{background:transparent;border-color:#fff;color:#fff}' +
    '#azd button:disabled{opacity:.5;cursor:default}' +
    '#azd input{font:inherit;padding:1px 4px;border:1px solid #b9ae98;background:#fff;color:#24211c;min-width:0}' +
    '#azd .f{display:flex;gap:4px;padding:3px 8px;align-items:center;flex-wrap:wrap;border-bottom:1px solid #ddd6c8}' +
    '#azd .l{overflow:auto;flex:1}' +
    '#azd table{width:100%;border-collapse:collapse}' +
    '#azd th{position:sticky;top:0;background:#efe7d8;text-align:left;font-weight:600;padding:2px 5px;border-bottom:1px solid #b9ae98}' +
    '#azd td{padding:2px 5px;border-bottom:1px solid #eee6d8;vertical-align:middle;white-space:nowrap}' +
    '#azd td.t{white-space:normal;min-width:220px}' +
    '#azd .m{color:#6c665b;font-size:10.5px}' +
    '#azd .ok td{background:#f3f7f1}' +
    '#azd .pg{width:64px}' +
    '#azd .e{color:#a33}' +
    '#azd .bar{height:3px;background:#eee6d8;margin-top:2px;min-width:90px;display:none}' +
    '#azd .bar i{display:block;height:100%;width:0;background:#2f6b3a}' +
    '#azd .stima{font-weight:600;color:#6b3e26}';
  document.head.appendChild(stile);

  const box = document.createElement('div');
  box.id = 'azd';
  box.innerHTML =
    '<div class="h"><b>Registri Antenati</b><button id="azd-min">–</button><button id="azd-x">×</button></div>' +
    '<div id="azd-corpo" style="display:contents">' +
    '<div class="f"><input id="azd-com" placeholder="Comune" style="flex:1"><button id="azd-go">Cerca</button>' +
    '<input id="azd-flt" placeholder="filtra" style="flex:1"><label><input type="checkbox" id="azd-nasc"> nascondi fatti</label></div>' +
    '<div class="m" style="margin:4px 0">Tieni questa scheda in primo piano, oppure aggiungi antenati.cultura.gov.it alle eccezioni di «Risparmio memoria» (chrome://settings/performance): se Chrome la mette a riposo lo scarico si ferma. Per riprendere: preferito, «Collega elParet», «Scarica tutti».</div>' +
    '<div class="f"><span id="azd-stima" class="stima"></span><span id="azd-info" class="m" style="flex:1"></span>' +
    '<span id="azd-cont" class="m"></span><button class="g" id="azd-exp">Esporta</button><button class="g" id="azd-imp">Importa</button>' +
    '<input type="file" id="azd-file" accept=".json" hidden><label id="azd-solo-l" style="display:none" title="Mostra e scarica solo i registri messi in coda dal Catalogo"><input type="checkbox" id="azd-solo"> solo coda elParet</label><button id="azd-elp" title="Apre elParet e prende la coda del Catalogo: i registri vanno a elParet invece che nei Download">Collega elParet</button><button id="azd-conta" style="display:none" title="Legge solo il numero di pagine dei registri in coda (senza scaricare immagini) e lo manda a elParet, per la scheda Verifica">Conta pagine</button><label title="Quanti registri scaricare insieme (1-4). Ognuno ha la sua pausa tra le pagine: con 2 registri le richieste al portale raddoppiano.">insieme <input type="number" id="azd-conc" min="1" max="8" step="1" style="width:3.2em"></label><label title="Pausa tra una pagina e la successiva dello stesso registro, in secondi (0,5-10). Se il portale va in affanno il preferito la allunga da solo; cambiandola qui si riparte dal valore scritto.">pausa s <input type="number" id="azd-pau" min="0.2" max="10" step="0.1" style="width:3.8em"></label><label title="Se il portale limita le richieste, il preferito aspetta (5, 10, 20, 30 minuti) e riprende da solo"><input type="checkbox" id="azd-auto" checked> riprendi da solo</label><button id="azd-tutti">Scarica tutti</button></div>' +
    '<div class="l"><table id="azd-tab"><thead><tr><th>Registro</th><th>Fondo</th><th>Segnatura</th><th>Pagine</th><th>Stato</th><th></th><th></th></tr></thead><tbody id="azd-corpo-tab"></tbody></table></div></div>';
  document.body.appendChild(box);

  const ELP = '__ELPARET__';       // indirizzo di elParet, scritto dal server quando il preferito è trascinato dalla sua scheda Antenati
  let fin = null, invio = false, seq = 0, attPronto = null;
  // parametri scelti nel pannello (registri insieme, pausa tra le pagine), ricordati nel browser
  const par = { conc: 3, pausa: 1 };      // ritmo provato il 16/12: circa 1.700 pagine l'ora senza errori
  try { Object.assign(par, JSON.parse(localStorage.getItem('azd-param') || '{}')); } catch (e) {}
  const limita = () => { par.conc = Math.min(8, Math.max(1, Math.round(+par.conc || 1))); par.pausa = Math.min(10, Math.max(0.2, +par.pausa || 1.5)); };   // limiti alzati il 17/12/2026 (prima 4 e 0,5 s)
  limita();
  const base = () => par.pausa * 1000;
  const tetto = () => Math.max(8000, base());
  let pausaPag = base(), riprese = 0, timerRipresa = null;     // pausa tra le pagine (cresce se il portale va in affanno); riprese automatiche dopo uno stop
  const att = {};
  window.addEventListener('message', e => {
    if (!ELP || e.origin !== ELP) return;
    const d = e.data || {};
    if (d.tipo === 'pronto' && attPronto) { attPronto(); attPronto = null; return; }
    if (d.tipo === 'ack' && att[d.id]) { att[d.id](d); delete att[d.id]; }
  });
  const chiedi = (msg, trasf, ms) => new Promise((ok, ko) => {
    const id = ++seq;
    att[id] = ok;
    try { fin.postMessage({ ...msg, id }, ELP, trasf || []); } catch (e) { delete att[id]; ko(e); return; }
    setTimeout(() => { if (att[id]) { delete att[id]; ko(new Error('elParet non risponde: la finestra «Ricevo da Antenati» è ancora aperta?')); } }, ms || 120000);
  });
  let fatti = {};
  try { fatti = JSON.parse(localStorage.getItem('azd-fatti') || '{}'); } catch (e) {}
  const salva = () => { try { localStorage.setItem('azd-fatti', JSON.stringify(fatti)); } catch (e) {} };
  const conta = () => { $('azd-cont').textContent = Object.keys(fatti).length + ' fatti'; };
  const titoloOriginale = document.title;
  let registri = [];
  let coda = [];
  let attivi = [];          // registri in scarico in questo momento (uno per lavoratore)
  let lavoratori = 0, fallite = 0;
  let statMs = 0, statPag = 0, statByte = 0;

  const visibile = r => {
    const parole = $('azd-flt').value.toLowerCase().split(/\s+/).filter(Boolean);
    const testo = (r.tit + ' ' + r.fondo + ' ' + r.seg).toLowerCase();
    if (invio && $('azd-solo').checked && !r.daElp) return false;
    return parole.every(p => testo.includes(p)) && !($('azd-nasc').checked && fatti[r.ark]);
  };

  const pagineAttese = r => {
    if (r.tot) return r.tot;
    const cono = r.inp.value.trim().split('-').map(Number);
    if (cono[0]) return Math.max(1, (cono[1] || cono[0]) - cono[0] + 1);
    const noti = registri.filter(x => x.tot).map(x => x.tot);
    return noti.length ? Math.round(noti.reduce((s, v) => s + v, 0) / noti.length) : 200;
  };

  const aggiornaStima = () => {
    let lista = attivi.concat(coda);
    let prefisso = 'In coda: ';
    if (!lista.length && invio) { lista = registri.filter(r => r.daElp && !r.stato); prefisso = 'Da scaricare: '; }   // prima di avviare: cosa peserebbe la coda di elParet
    if (!lista.length) { $('azd-stima').textContent = ''; return; }
    let pagine = 0;
    const ignote = lista.filter(r => !r.tot && !r.inp.value.trim()).length;   // senza conteggio vero le pagine sono solo ipotizzate
    lista.forEach(r => { pagine += attivi.includes(r) ? Math.max(0, pagineAttese(r) - (r.fatte || 0)) : pagineAttese(r); });
    // dimensione: media reale delle pagine già scaricate; prima delle prime 3 una stima di 1,3 MB a pagina (misurato il 17/11: 9,2 MB per 7 pagine)
    const mbPag = statPag >= 3 ? statByte / statPag / 1048576 : 1.3;
    const mb = pagine * mbPag;
    const peso = mb >= 1024 ? (mb / 1024).toFixed(1) + ' GB' : Math.round(mb) + ' MB';
    const lento = pausaPag > base() ? ' · pausa salita a ' + (pausaPag / 1000) + ' s (il portale è lento)' : '';
    const insieme = Math.max(1, Math.min(par.conc, lista.length));
    const sPag = statPag >= 3 ? statMs / statPag / 1000 : 2.5 + pausaPag / 1000;     // secondi per pagina di un registro, pausa compresa
    if (ignote && statPag < 3) {
      $('azd-stima').textContent = prefisso + lista.length + ' · stima grezza: di ' + ignote + (ignote === 1 ? ' registro' : ' registri') + ' non si sanno le pagine (un indice ne ha 5-15, un registro anche 200). Premi «Conta pagine» per il numero vero';
      return;
    }
    $('azd-stima').textContent = prefisso + lista.length + ' · ' + pagine + ' pagine · circa ' + peso + (statPag >= 3 ? '' : ' (stima)') + ' · circa ' + durata(pagine * sPag / insieme) +
      ' · ' + insieme + ' insieme, ' + (statPag >= 3 ? (insieme * 3600 / sPag).toFixed(0) + ' pagine/ora' : 'velocità dopo le prime pagine') + lento;
  };

  const aggiornaRiga = r => {
    const f = fatti[r.ark];
    r.tr.className = f ? 'ok' : '';
    r.btn.textContent = f ? 'Riscarica' : 'Scarica';
    if (!r.stato) {
      r.msg.className = 'e';
      r.msg.textContent = f ? 'fatto ' + f.data + ' · ' + f.pagine + (f.parziale ? ' parziale' : '') : (r.errore || '');   // l'errore resta leggibile
    }
    r.tr.style.display = visibile(r) ? '' : 'none';
  };

  const aggiungi = r => {
    r.tr = document.createElement('tr');
    r.tr.innerHTML =
      '<td class="t">' + esc(r.tit) + '</td>' +
      '<td>' + esc(r.fondo) + '</td>' +
      '<td>' + esc(r.seg) + '</td>' +
      '<td><input class="pg" placeholder="tutte" title="es. 12-20"></td>' +
      '<td><span class="st"></span><div class="bar"><i></i></div></td>' +
      '<td><button>Scarica</button></td>' +
      '<td><a href="/ark:/12657/' + r.ark + '" target="_blank" title="apri la pagina del registro">↗</a></td>';
    $('azd-corpo-tab').appendChild(r.tr);
    r.inp = r.tr.querySelector('input');
    r.btn = r.tr.querySelector('button');
    r.msg = r.tr.querySelector('.st');
    r.barra = r.tr.querySelector('.bar');
    r.fill = r.tr.querySelector('.bar i');
    r.btn.onclick = () => metti(r);
    aggiornaRiga(r);
  };

  const filtra = () => registri.forEach(aggiornaRiga);

  async function cerca() {
    const com = $('azd-com').value.trim();
    if (!com) return;
    try { localStorage.setItem('azd-com', com); } catch (e) {}
    registri = [];
    $('azd-corpo-tab').innerHTML = '';
    $('azd-go').disabled = true;
    let totale = 0;
    for (let p = 1; p <= 150; p++) {
      $('azd-info').textContent = 'Cerco ' + com + ', pagina ' + p + (totale ? ' (' + registri.length + ' di ' + totale + ')' : '');
      const html = await portale('/search-registry/?localita=' + encodeURIComponent(com) + '&s_page=' + p).then(x => x.text());
      const doc = new DOMParser().parseFromString(html, 'text/html');
      if (!totale) totale = +((doc.body.innerText.match(/(\d+) risultati/) || [])[1] || 0);
      let nuovi = 0;
      doc.querySelectorAll('a[href*="/ark:/12657/an_ua"]').forEach(a => {
        const ark = (a.href.match(/an_ua\d+/) || [])[0];
        if (!ark || registri.some(r => r.ark === ark)) return;
        const testo = (a.closest('li') || a.parentElement.parentElement).innerText.replace(/\s+/g, ' ');
        const m = testo.match(/Registro:\s*(.+?)\s*Segnatura attuale:\s*(\S+)\s*(.+?)\s*Conservato da/);
        const r = { ark, tit: m ? m[1] : testo.slice(0, 80), seg: m ? m[2] : '', fondo: m ? m[3] : '', stato: '', tot: 0, fatte: 0 };
        registri.push(r);
        aggiungi(r);
        nuovi++;
      });
      if (!nuovi || (totale && registri.length >= totale)) break;
      await pausa(300);
    }
    $('azd-info').textContent = registri.length + ' registri per ' + com + '. Un ZIP per registro.';
    $('azd-go').disabled = false;
    aggiornaStima();
  }

  const metti = r => {
    if (r.stato) return;
    r.stato = 'coda';
    r.btn.disabled = true;
    r.msg.className = 'st';
    r.msg.textContent = 'in coda';
    coda.push(r);
    aggiornaStima();
    lavora();
  };

  // più registri insieme: ogni lavoratore prende il prossimo registro della coda. Se si abbassa «insieme», chi è in più
  // finisce il suo registro e si ferma; se si alza, partono subito altri lavoratori.
  function lavora() {
    clearTimeout(timerRipresa);
    while (lavoratori < par.conc && coda.length) lavoratore();
  }

  async function lavoratore() {
    lavoratori++;
    try {
      while (coda.length) {
        if (lavoratori > par.conc) break;
        const r = coda.shift();
        attivi.push(r);
        await scarica(r);
        attivi = attivi.filter(x => x !== r);
        aggiornaStima();
        if (r.stato === 'fatto') { fallite = 0; riprese = 0; continue; }
        fallite++;
        if (fallite >= 3) {      // il portale sta limitando le richieste: meglio fermarsi che far fallire tutta la coda in pochi secondi
          const sospesi = coda.splice(0);
          if (!sospesi.length) break;          // un altro lavoratore ha già fermato la coda
          sospesi.forEach(x => { x.stato = ''; x.btn.disabled = false; x.msg.className = 'e'; x.msg.textContent = x.errore = 'sospeso: riprova più tardi'; });
          $('azd-info').textContent = 'Fermato dopo 3 registri falliti di fila: il portale sta limitando le richieste.';
          if ($('azd-auto').checked && riprese < 6) {          // riprende da solo con attese crescenti (5, 10, 20, 30 min): le pagine già inviate non si riscaricano
            const minuti = Math.min(30, 5 * 2 ** riprese++);
            pausaPag = Math.min(tetto(), pausaPag + 1500);
            let resta = minuti * 60;
            clearInterval(timerRipresa);
            timerRipresa = setInterval(() => {
              resta -= 10;
              if (resta > 0) { $('azd-info').textContent = 'Il portale limita le richieste: riprendo da solo tra ' + Math.ceil(resta / 60) + ' min (tentativo ' + riprese + ' di 6). «Scarica tutti» per riprendere subito.'; return; }
              clearInterval(timerRipresa);
              fallite = 0;
              tuttiOra(false);
            }, 10000);
            $('azd-info').textContent = 'Il portale limita le richieste: riprendo da solo tra ' + minuti + ' min (tentativo ' + riprese + ' di 6). «Scarica tutti» per riprendere subito.';
          } else {
            $('azd-info').textContent += ' Riprova tra qualche minuto con «Scarica tutti»: riparte da dove era.';
          }
          break;
        }
        $('azd-info').textContent = 'Registro non riuscito: aspetto un minuto prima del prossimo.';
        await pausa(60000);
      }
    } finally {
      lavoratori--;
      if (!lavoratori) { document.title = titoloOriginale; aggiornaStima(); }
    }
  }

  const CRC = [];
  for (let i = 0; i < 256; i++) {
    let c = i;
    for (let k = 0; k < 8; k++) c = c & 1 ? 0xEDB88320 ^ (c >>> 1) : c >>> 1;
    CRC[i] = c >>> 0;
  }
  const crc32 = b => { let c = -1; for (const x of b) c = CRC[(c ^ x) & 255] ^ (c >>> 8); return ~c >>> 0; };

  function zipDi(file) {
    const locali = [], centrali = [];
    let offset = 0;
    for (const f of file) {
      const nome = new TextEncoder().encode(f.n), crc = crc32(f.d);
      const h = new DataView(new ArrayBuffer(30));
      h.setUint32(0, 0x04034b50, true); h.setUint16(4, 20, true); h.setUint16(6, 2048, true); h.setUint16(12, 33, true);
      h.setUint32(14, crc, true); h.setUint32(18, f.d.length, true); h.setUint32(22, f.d.length, true); h.setUint16(26, nome.length, true);
      locali.push(h, nome, f.d);
      const c = new DataView(new ArrayBuffer(46));
      c.setUint32(0, 0x02014b50, true); c.setUint16(4, 20, true); c.setUint16(6, 20, true); c.setUint16(8, 2048, true); c.setUint16(14, 33, true);
      c.setUint32(16, crc, true); c.setUint32(20, f.d.length, true); c.setUint32(24, f.d.length, true); c.setUint16(28, nome.length, true);
      c.setUint32(42, offset, true);
      centrali.push(c, nome);
      offset += 30 + nome.length + f.d.length;
    }
    const dimCentrale = centrali.reduce((s, x) => s + x.byteLength, 0);
    const fine = new DataView(new ArrayBuffer(22));
    fine.setUint32(0, 0x06054b50, true); fine.setUint16(8, file.length, true); fine.setUint16(10, file.length, true);
    fine.setUint32(12, dimCentrale, true); fine.setUint32(16, offset, true);
    return [...locali, ...centrali, fine];
  }

  function salvaZip(pagine, nome) {
    const a = document.createElement('a');
    a.href = URL.createObjectURL(new Blob(zipDi(pagine), { type: 'application/zip' }));
    a.download = nome;
    document.body.appendChild(a);
    a.click();
    a.remove();
  }

  async function scarica(r) {
    const pagine = [];
    let nome = r.ark, da = 1, a = 0, byte = 0;
    r.errore = '';
    try {
      r.stato = 'in corso';
      r.msg.className = 'st';
      r.msg.textContent = 'leggo le pagine…';
      r.barra.style.display = 'block';
      const link = (await portale('/ark:/12657/' + r.ark).then(x => x.text())).match(/https?:\/\/dam-antenati[^"'\s<]*\/manifest/);
      if (!link) throw new Error('elenco delle pagine non trovato');
      const man = await portale(link[0]).then(x => x.json());
      const tele = man.sequences[0].canvases;
      r.tot = tele.length;
      const meta = k => ((man.metadata || []).find(e => e.label === k) || {}).value || '';
      nome = ((man.label || 'Registro').replace(/\s*\(oggi[^)]*\)/, '').split('>').map(x => x.trim()).slice(-2).join('_') + '_' + meta('Tipologia'))
        .replace(/[^\wÀ-ÿ]+/g, '_').replace(/_+/g, '_').replace(/^_|_$/g, '');
      const voglio = r.inp.value.trim();
      if (voglio) { [da, a] = voglio.split('-').map(Number); a = a || da; } else { da = 1; a = tele.length; }
      da = Math.max(1, da || 1);
      a = Math.min(tele.length, a);
      const ho = {};
      let zipElp = '';
      if (invio) {          // a elParet va sempre il registro intero: lo zip si compone quando ci sono tutte le pagine
        da = 1; a = tele.length;
        r.msg.textContent = 'chiedo a elParet cosa ha già…';
        const st = await chiedi({ tipo: 'stato', ark: r.ark, nome, tot: tele.length }, null, 30000);
        if (!st.ok) throw new Error(st.errore || 'elParet non risponde');
        if (st.pronto) {
          fatti[r.ark] = { data: oggi(), pagine: '1-' + tele.length, file: st.pronto, registro: r.tit, fondo: r.fondo, segnatura: r.seg };
          salva(); conta();
          r.stato = 'fatto';
          r.msg.textContent = 'già in elParet: ' + st.pronto;
          return;
        }
        (st.presenti || []).forEach(k => { ho[k] = 1; });
      }
      let tPrec = Date.now();
      const saltate = [];
      for (let n = da; n <= a; n++) {
        if (invio && ho[n]) { r.fatte = n - da + 1; continue; }
        const svc = tele[n - 1].images[0].resource.service['@id'];
        let img = null;
        for (let t = 1; t <= 4 && !img; t++) {
          try {
            const info = await portale(svc + '/info.json').then(x => x.json());
            const max = (info.profile.find(p => typeof p === 'object') || {}).maxArea || 1e7;
            const w = Math.min(info.width, Math.floor(Math.sqrt(max * info.width / info.height)));
            const resp = await portale(svc + '/full/' + w + ',/0/default.jpg');
            if (!resp.ok) throw new Error('HTTP ' + resp.status);
            const dati = new Uint8Array(await resp.arrayBuffer());
            // il portale ogni tanto risponde 200 con altro che un'immagine (pagina di errore, risposta vuota o troncata): non si invia a elParet, si riprova
            // inizio FF D8 e fine FF D9 (negli ultimi 32 byte): senza la fine il file è troncato
            const fineOk = dati.slice(-32).some((b, i, v) => b === 0xFF && v[i + 1] === 0xD9);
            if (dati.length < 100 || dati[0] !== 0xFF || dati[1] !== 0xD8 || !fineOk) {
              let inizio = '';
              try { inizio = new TextDecoder().decode(dati.slice(0, 80)).replace(/[^\x20-\x7e]+/g, ' ').trim(); } catch (e) { /* binario */ }
              throw new Error('risposta non valida o troncata (' + (resp.headers.get('content-type') || '?') + ', ' + dati.length + ' byte' + (inizio ? ': «' + inizio + '»' : '') + ')');
            }
            img = dati;
          } catch (err) {
            if (/^risposta non valida/.test(err.message)) pausaPag = Math.min(tetto(), pausaPag + 1000);   // il portale è in affanno: si rallenta per il resto della sessione
            if (t === 4) { r.msg.textContent = 'pagina ' + n + ' non disponibile sul portale: la salto e continuo'; break; }
            r.msg.textContent = 'pagina ' + n + ': ' + err.message + ' · riprovo ' + t + '/4 tra ' + (8 * t) + ' s';
            await pausa(8000 * t);
          }
        }
        if (!img) {
          // pagina che il portale non restituisce dopo 4 tentativi: non blocca il registro. Si segnala a elParet, che completa lo zip senza di lei.
          saltate.push(n);
          r.saltate = saltate.slice();
          if (invio) {
            const ack = await chiedi({ tipo: 'salta', ark: r.ark, nome, tot: tele.length, n }, null, 30000);
            if (!ack.ok) throw new Error(ack.errore || 'elParet non risponde');
          }
          r.fatte = n - da + 1;
          r.msg.textContent = 'pagina ' + n + ' saltata (non disponibile sul portale) · continuo';
          continue;
        }
        if (invio) {
          const meta = JSON.stringify(r.meta || { archivio: '', fondo: r.fondo, segnatura: r.seg, comune: r.localita || '', ark: r.ark, link: location.origin + '/ark:/12657/' + r.ark });
          const copia = img.slice().buffer;      // copia: il buffer trasferito non è più utilizzabile qui
          const ack = await chiedi({ tipo: 'pagina', ark: r.ark, nome, tot: tele.length, n, meta, buffer: copia }, [copia]);
          if (!ack.ok) throw new Error(ack.errore || 'elParet ha rifiutato la pagina');
          if (ack.zip) zipElp = ack.zip;
        } else {
          pagine.push({ n: nome + '_pag' + String(n).padStart(3, '0') + '.jpg', d: img });
        }
        byte += img.length;
        r.fatte = n - da + 1;
        const fatte = r.fatte, tot = a - da + 1;
        const restano = Math.round((statPag >= 3 ? statMs / statPag / 1000 : 4) * (tot - fatte));
        r.fill.style.width = (100 * fatte / tot) + '%';
        r.msg.textContent = 'pag ' + n + '/' + a + ' · ' + (byte / 1048576).toFixed(1) + ' MB · restano ' + durata(restano);
        document.title = '[' + fatte + '/' + tot + '] ' + r.tit;
        if (n < a) await pausa(pausaPag);
        const ora = Date.now();
        statMs += ora - tPrec;
        statPag += 1;
        statByte += img.length;
        tPrec = ora;
        aggiornaStima();
      }
      const file = invio ? (zipElp || nome + '_pag1-' + a + '.zip') : nome + '_pag' + da + '-' + a + '.zip';
      if (!invio) salvaZip(pagine, file);
      fatti[r.ark] = { data: oggi(), pagine: da + '-' + a, file, registro: r.tit, fondo: r.fondo, segnatura: r.seg };
      salva(); conta();
      r.stato = 'fatto';
      r.msg.textContent = (invio ? 'in elParet: ' + file : 'fatto: ' + pagine.length + ' pag') + ' · ' + (byte / 1048576).toFixed(1) + ' MB' + (saltate.length ? ' · pagine saltate: ' + saltate.join(', ') : '');
    } catch (err) {
      r.msg.className = 'e';
      if (pagine.length) {
        const fine = da + pagine.length - 1;
        const file = nome + '_pag' + da + '-' + fine + '_parziale.zip';
        salvaZip(pagine, file);
        fatti[r.ark] = { data: oggi(), pagine: da + '-' + fine, parziale: true, file, registro: r.tit, fondo: r.fondo, segnatura: r.seg };
        salva(); conta();
        r.msg.textContent = 'interrotto (' + err.message + '): salvate ' + da + '-' + fine + ', per riprendere scrivi ' + (fine + 1) + '-' + a;
      } else {
        r.msg.textContent = 'non riuscito: ' + err.message + (invio ? ' (le pagine già inviate restano in elParet: riprova per continuare)' : '');
      }
      r.errore = r.msg.textContent;
      r.stato = '';
    } finally {
      r.barra.style.display = 'none';
      r.fill.style.width = '0';
      r.btn.disabled = false;
      aggiornaRiga(r);
    }
  }

  const tuttiOra = conferma => {
    clearInterval(timerRipresa);
    // collegato a elParet: «Scarica tutti» vale solo per la coda di elParet (anche se un registro risulta già «fatto» nei Download)
    const da = registri.filter(r => visibile(r) && !r.stato && (invio && $('azd-solo').checked ? r.daElp : !fatti[r.ark]));
    if (!da.length) { $('azd-info').textContent = 'Nessun registro da scaricare.'; return; }
    if (conferma && !confirm('Mettere in coda ' + da.length + ' registri? ' + par.conc + (par.conc > 1 ? ' insieme' : ' alla volta') + ', con pausa di ' + (pausaPag / 1000) + ' s tra le pagine.')) return;
    fallite = 0;
    da.forEach(metti);
  };
  $('azd-tutti').onclick = () => tuttiOra(true);
  $('azd-conc').value = par.conc;
  $('azd-pau').value = par.pausa;
  const cambiaParametri = () => {
    par.conc = $('azd-conc').value; par.pausa = $('azd-pau').value;
    limita();
    $('azd-conc').value = par.conc; $('azd-pau').value = par.pausa;
    try { localStorage.setItem('azd-param', JSON.stringify(par)); } catch (e) {}
    pausaPag = base();               // si riparte dal valore scelto (l'affanno del portale la riallunga da solo)
    lavora();                        // se «insieme» è salito, partono subito altri registri
    aggiornaStima();
  };
  $('azd-conc').onchange = cambiaParametri;
  $('azd-pau').onchange = cambiaParametri;
  $('azd-elp').style.display = ELP ? '' : 'none';
  $('azd-elp').onclick = async () => {
    $('azd-info').textContent = 'Apro elParet…';
    fin = window.open(ELP + '/goocr/claude/antenati/ricevi/', 'elparet_ricevi');
    if (!fin) { $('azd-info').textContent = 'Il browser ha bloccato la finestra: consenti i popup per Antenati e riprova.'; return; }
    try {
      await new Promise((ok, ko) => {
        const t0 = setTimeout(() => ko(new Error('elParet non risponde: sei collegato a elParet in questo browser?')), 25000);
        attPronto = () => { clearTimeout(t0); ok(); };
      });
      const c = await chiedi({ tipo: 'coda' }, null, 20000);
      invio = true;
      let n = 0;
      registri.forEach(r => { if (r.stato !== 'coda' && r.stato !== 'in corso') r.daElp = false; });      // la coda può essere cambiata dall'ultimo collegamento: vale quella di adesso
      (c.coda || []).forEach(x => {
        if (!x.ark) return;
        const meta = { archivio: x.conservato || '', fondo: x.fondo || '', segnatura: x.seg || '', comune: x.localita || '', ark: x.ark, link: location.origin + '/ark:/12657/' + x.ark };
        let r = registri.find(y => y.ark === x.ark);          // già nei risultati della ricerca: lo si marca e gli si danno i dati veri
        if (r) { r.meta = meta; r.daElp = true; r.btn.textContent = 'Scarica'; return; }
        r = { ark: x.ark, tit: x.tit || x.ark, seg: x.seg || '', fondo: x.fondo || '', localita: x.localita || '', stato: '', tot: 0, fatte: 0, meta, daElp: true };
        registri.push(r); aggiungi(r);
      });
      n = registri.filter(r => r.daElp).length;
      $('azd-solo-l').style.display = '';
      $('azd-conta').style.display = '';
      $('azd-solo').checked = true;                       // mostra solo la coda: i 1500 risultati della ricerca restano nascosti
      filtra();
      $('azd-info').textContent = 'Collegato a elParet: ' + n + ' in coda (mostro solo quelli). «Scarica tutti» o «Scarica» sulla riga: le pagine vanno a elParet, non nei Download.';
      aggiornaStima();
    } catch (err) { $('azd-info').textContent = err.message; }
  };
  $('azd-conta').onclick = async () => {        // numero di pagine dei registri in coda -> elParet (scheda Verifica), senza scaricare immagini
    const lista = registri.filter(r => r.daElp);
    if (!lista.length) { $('azd-info').textContent = 'La coda di elParet è vuota.'; return; }
    $('azd-conta').disabled = true;
    let n = 0, errori = 0;
    for (const r of lista) {
      try {
        const link = (await portale('/ark:/12657/' + r.ark).then(x => x.text())).match(/https?:\/\/dam-antenati[^"'\s<]*\/manifest/);
        if (!link) throw new Error('manifest non trovato');
        const man = await portale(link[0]).then(x => x.json());
        r.tot = man.sequences[0].canvases.length;
        const ack = await chiedi({ tipo: 'conteggio', ark: r.ark, tot: r.tot }, null, 30000);
        if (!ack.ok) throw new Error(ack.errore || 'elParet non risponde');
        n++;
        r.msg.className = 'st';
        r.msg.textContent = r.tot + ' pagine su Antenati';
      } catch (err) { errori++; r.msg.className = 'e'; r.msg.textContent = 'conteggio non riuscito: ' + err.message; }
      $('azd-info').textContent = 'Conto le pagine… ' + (n + errori) + ' di ' + lista.length;
      await pausa(700);
    }
    $('azd-info').textContent = 'Pagine contate: ' + n + (errori ? ', ' + errori + ' non riusciti' : '') + '. In elParet, scheda Verifica, riapri il comune.';
    aggiornaStima();
    $('azd-conta').disabled = false;
  };
  $('azd-x').onclick = () => { box.style.display = 'none'; };
  $('azd-min').onclick = () => { const c = $('azd-corpo'); c.style.display = c.style.display === 'none' ? 'contents' : 'none'; };
  $('azd-go').onclick = cerca;
  $('azd-com').onkeydown = e => { if (e.key === 'Enter') cerca(); };
  $('azd-flt').oninput = filtra;
  $('azd-nasc').onchange = filtra;
  $('azd-solo').onchange = filtra;
  $('azd-exp').onclick = () => {
    const a = document.createElement('a');
    a.href = URL.createObjectURL(new Blob([JSON.stringify(fatti, null, 1)], { type: 'application/json' }));
    a.download = 'antenati_registri_' + new Date().toISOString().slice(0, 10) + '.json';
    document.body.appendChild(a); a.click(); a.remove();
  };
  $('azd-imp').onclick = () => $('azd-file').click();
  $('azd-file').onchange = async e => {
    try {
      const nuovi = JSON.parse(await e.target.files[0].text());
      if (Array.isArray(nuovi.coda)) {   // coda preparata nel catalogo di elParet: aggiunge i registri alla tabella
        let n = 0;
        nuovi.coda.forEach(c => {
          if (!c.ark || registri.some(r => r.ark === c.ark)) return;
          const r = { ark: c.ark, tit: c.tit || c.ark, seg: c.seg || '', fondo: c.fondo || '', stato: '', tot: 0, fatte: 0 };
          registri.push(r); aggiungi(r); n++;
        });
        $('azd-info').textContent = 'Aggiunti ' + n + ' registri dalla coda di elParet: premi «Scarica tutti».';
        aggiornaStima();
        return;
      }
      Object.assign(fatti, nuovi); salva(); conta(); filtra();
      $('azd-info').textContent = 'Importati ' + Object.keys(nuovi).length + ' registri.';
    } catch (err) { $('azd-info').textContent = 'File non valido: ' + err.message; }
  };
  $('azd-com').value = (() => { try { return localStorage.getItem('azd-com') || ''; } catch (e) { return ''; } })();
  conta();
  if ($('azd-com').value) cerca();
})();
