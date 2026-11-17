/*
 Raccogli catalogo: elenca i registri del portale Antenati e li salva in un file JSON da caricare in elParet
 (scheda Antenati > Importa elenco). Si avvia con il preferito «Raccogli catalogo» trascinato dalla scheda
 «Come si installa». Va cliccato mentre sei su antenati.cultura.gov.it, nel tuo browser e con la tua sessione.
 Non invia nulla a nessuno: i dati escono solo come file che salvi tu.
 Due modi: (1) un comune per riga, (2) «Raccogli questa ricerca»: la ricerca registri aperta in questa scheda, tutte le pagine.
 Pausa tra le richieste; se il sito rifiuta, si ferma e ricorda dove era arrivato.
*/
(() => {
  const DOMINI = ['antenati.cultura.gov.it', 'antenati.san.beniculturali.it'];
  if (!DOMINI.some(d => location.hostname === d || location.hostname.endsWith('.' + d))) {
    alert('Apri prima il portale Antenati (antenati.cultura.gov.it) e poi clicca di nuovo il preferito.');
    return;
  }
  const vecchio = document.getElementById('azc');
  if (vecchio) { vecchio.style.display = 'flex'; return; }
  const $ = id => document.getElementById(id);
  const pausa = ms => new Promise(r => setTimeout(r, ms));
  const esc = s => String(s).replace(/[&<>"]/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;'})[c]);
  const PAUSA_PAGINE = 450;
  const BLOCCO = 20000;           // ogni tanto il file viene salvato da solo, per non tenere tutto in memoria
  const CHIAVE = 'azc-fatti';     // comuni già raccolti (poche voci: sta nel browser)

  const stile = document.createElement('style');
  stile.textContent =
    '#azc{position:fixed;top:6px;right:6px;width:min(560px,calc(100vw - 12px));max-height:calc(100vh - 12px);display:flex;flex-direction:column;background:#fffdf8;color:#24211c;border:1px solid #b9ae98;box-shadow:0 6px 24px rgba(0,0,0,.25);font:12px/1.35 system-ui,sans-serif;z-index:2147483647}' +
    '#azc *{box-sizing:border-box}' +
    '#azc .h{display:flex;gap:4px;align-items:center;padding:4px 8px;background:#2e6fbf;color:#fff}#azc .h b{flex:1}' +
    '#azc button{font:inherit;cursor:pointer;border:1px solid #2e6fbf;background:#2e6fbf;color:#fff;padding:2px 9px;border-radius:3px}' +
    '#azc button.g{background:transparent;color:#2e6fbf}#azc button:disabled{opacity:.5;cursor:default}' +
    '#azc .c{padding:8px;overflow:auto;display:flex;flex-direction:column;gap:6px}' +
    '#azc textarea{width:100%;font:inherit;padding:3px 5px;border:1px solid #b9ae98;border-radius:3px}' +
    '#azc .r{display:flex;gap:6px;align-items:center;flex-wrap:wrap}#azc .m{color:#6c665b;font-size:11px}' +
    '#azc .bar{height:4px;background:#eee6d8}#azc .bar i{display:block;height:100%;width:0;background:#2f6b3a}' +
    '#azc .e{color:#a33}#azc .l{max-height:150px;overflow:auto;border:1px solid #ddd6c8;padding:3px 5px;background:#fff;font-size:11px}';
  document.head.appendChild(stile);

  const box = document.createElement('div');
  box.id = 'azc';
  box.innerHTML =
    '<div class="h"><b>Raccogli catalogo Antenati</b><button id="azc-min">–</button><button id="azc-x">×</button></div>' +
    '<div class="c" id="azc-corpo">' +
    '<div class="m">Un comune per riga (come lo cercheresti su Antenati). Oppure fai una ricerca registri sul portale e premi «Raccogli questa ricerca».</div>' +
    '<textarea id="azc-com" rows="4" placeholder="Sale Marasino&#10;Gardone Val Trompia"></textarea>' +
    '<div class="r"><button id="azc-go">Raccogli i comuni</button><button id="azc-ric">Raccogli questa ricerca</button><button class="g" id="azc-stop" disabled>Ferma</button>' +
    '<label class="m"><input type="checkbox" id="azc-salta" checked> salta i comuni già raccolti</label></div>' +
    '<div class="bar"><i id="azc-bar"></i></div>' +
    '<div id="azc-info" class="m">Pronto.</div>' +
    '<div class="r"><button id="azc-salva" disabled>Salva il file</button><span id="azc-cont" class="m"></span><button class="g" id="azc-reset">Dimentica i comuni fatti</button></div>' +
    '<div class="l" id="azc-log" style="display:none"></div></div>';
  document.body.appendChild(box);

  let reg = {};               // ark -> registro, del blocco in corso
  let totaleRaccolti = 0, parti = 0, ferma = false, attivo = false;
  let fatti = [];
  try { fatti = JSON.parse(localStorage.getItem(CHIAVE) || '[]'); } catch (e) {}
  const salvaFatti = () => { try { localStorage.setItem(CHIAVE, JSON.stringify(fatti)); } catch (e) {} };
  const log = (t, errore) => {
    const l = $('azc-log'); l.style.display = '';
    const d = document.createElement('div'); if (errore) d.className = 'e'; d.textContent = t; l.appendChild(d); l.scrollTop = l.scrollHeight;
  };
  const conta = () => { $('azc-cont').textContent = (Object.keys(reg).length + totaleRaccolti).toLocaleString('it-IT') + ' registri raccolti' + (parti ? ' · ' + parti + ' file salvati' : ''); };

  function scarica(nome, oggetto) {
    const a = document.createElement('a');
    a.href = URL.createObjectURL(new Blob([JSON.stringify(oggetto)], { type: 'application/json' }));
    a.download = nome;
    document.body.appendChild(a); a.click(); a.remove();
  }
  function salvaFile(auto) {
    const lista = Object.values(reg);
    if (!lista.length) return;
    parti++;
    scarica('antenati_catalogo_' + new Date().toISOString().slice(0, 10) + '_' + String(parti).padStart(2, '0') + '.json',
      { fonte: 'antenati', raccolto: new Date().toISOString(), registri: lista });
    totaleRaccolti += lista.length; reg = {};
    $('azc-salva').disabled = true;
    conta();
    if (auto) log('Salvato in automatico un file da ' + lista.length + ' registri.');
  }

  /* un risultato della ricerca registri: stesso testo letto dal preferito «Scarica registri» */
  function leggi(doc, localita) {
    let nuovi = 0;
    doc.querySelectorAll('a[href*="/ark:/12657/an_ua"]').forEach(a => {
      const ark = (a.href.match(/an_ua\d+/) || [])[0];
      if (!ark || reg[ark]) return;
      const testo = (a.closest('li') || a.parentElement.parentElement).innerText.replace(/\s+/g, ' ');
      const m = testo.match(/Registro:\s*(.+?)\s*Segnatura attuale:\s*(\S+)\s*(.+?)\s*Conservato da\s*(.*)$/);
      reg[ark] = {
        ark, titolo: m ? m[1] : testo.slice(0, 120), segnatura: m ? m[2] : '', fondo: m ? m[3] : '',
        conservato: m ? m[4].slice(0, 160) : '', localita: localita || '', testo: testo.slice(0, 480)
      };
      nuovi++;
    });
    return nuovi;
  }

  async function prendi(url) {
    for (let t = 1; t <= 4; t++) {
      let r;
      try { r = await fetch(url, { credentials: 'same-origin' }); } catch (e) { r = null; }
      if (r && r.ok) return r.text();
      if (r && (r.status === 403 || r.status === 429) && t >= 2) throw new Error('il sito ha rifiutato la richiesta (' + r.status + '): aspetta qualche minuto e riprendi');
      await pausa(2500 * t);
    }
    throw new Error('il sito non risponde');
  }

  /* tutte le pagine di una ricerca: parametri base + s_page=1,2,… finché non escono registri nuovi */
  async function ricerca(base, localita, etichetta) {
    let totale = 0, trovati = 0;
    for (let p = 1; p <= 3000 && !ferma; p++) {
      const u = new URL(base, location.origin); u.searchParams.set('s_page', p);
      $('azc-info').textContent = etichetta + ' · pagina ' + p + (totale ? ' (' + trovati + ' di ' + totale + ')' : '');
      const html = await prendi(u.pathname + u.search);
      const doc = new DOMParser().parseFromString(html, 'text/html');
      if (!totale) totale = +((doc.body.innerText.match(/([\d.]+)\s+risultati/) || [])[1] || '0').replace(/\./g, '');
      const n = leggi(doc, localita);
      trovati += n;
      if (totale) $('azc-bar').style.width = Math.min(100, Math.round(100 * trovati / totale)) + '%';
      conta();
      $('azc-salva').disabled = false;
      if (Object.keys(reg).length >= BLOCCO) salvaFile(true);
      if (!n || (totale && trovati >= totale)) break;
      await pausa(PAUSA_PAGINE);
    }
    return trovati;
  }

  async function lavora(fn) {
    if (attivo) return;
    attivo = true; ferma = false;
    ['azc-go', 'azc-ric'].forEach(i => { $(i).disabled = true; }); $('azc-stop').disabled = false;
    try { await fn(); } catch (e) { $('azc-info').innerHTML = '<span class="e">' + esc(e.message) + '</span>'; log(e.message, true); }
    attivo = false;
    ['azc-go', 'azc-ric'].forEach(i => { $(i).disabled = false; }); $('azc-stop').disabled = true;
    if (Object.keys(reg).length) $('azc-salva').disabled = false;
  }

  $('azc-go').onclick = () => lavora(async () => {
    const comuni = $('azc-com').value.split('\n').map(x => x.trim()).filter(Boolean);
    if (!comuni.length) { $('azc-info').textContent = 'Scrivi almeno un comune.'; return; }
    for (let i = 0; i < comuni.length && !ferma; i++) {
      const c = comuni[i];
      if ($('azc-salta').checked && fatti.includes(c)) { log(c + ': già raccolto, salto.'); continue; }
      const n = await ricerca('/search-registry/?localita=' + encodeURIComponent(c), c, c + ' (' + (i + 1) + '/' + comuni.length + ')');
      log(c + ': ' + n + ' registri.');
      if (!ferma) { fatti.push(c); salvaFatti(); }
    }
    $('azc-info').textContent = ferma ? 'Fermato. Puoi salvare il file o riprendere.' : 'Finito. Salva il file e caricalo in elParet.';
    if (!ferma) $('azc-bar').style.width = '100%';
  });
  $('azc-ric').onclick = () => lavora(async () => {
    if (!/search-registry/.test(location.pathname)) { $('azc-info').textContent = 'Apri prima una ricerca registri sul portale (Cerca > Registri), poi premi qui.'; return; }
    const q = new URL(location.href).searchParams.get('localita') || '';
    const n = await ricerca(location.pathname + location.search, q, 'Questa ricerca');
    log('Ricerca: ' + n + ' registri.');
    $('azc-info').textContent = ferma ? 'Fermato.' : 'Finito. Salva il file e caricalo in elParet.';
  });
  $('azc-stop').onclick = () => { ferma = true; $('azc-info').textContent = 'Mi fermo alla fine di questa richiesta…'; };
  $('azc-salva').onclick = () => salvaFile(false);
  $('azc-reset').onclick = () => { fatti = []; salvaFatti(); log('Elenco dei comuni fatti azzerato.'); };
  $('azc-x').onclick = () => { box.style.display = 'none'; };
  $('azc-min').onclick = () => { const c = $('azc-corpo'); c.style.display = c.style.display === 'none' ? 'flex' : 'none'; };
  if (/search-registry/.test(location.pathname)) $('azc-info').textContent = 'Sei su una ricerca registri: puoi premere «Raccogli questa ricerca».';
  conta();
})();
