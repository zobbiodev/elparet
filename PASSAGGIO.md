# Passaggio di consegne: redesign dell'interfaccia elParet

File per chi continua (altra sessione o altro modello). Aggiornato a ogni tappa. Leggere anche `LAVORI.md`
(checklist tecnica, misure, piano prestazioni) e la memoria in `~/.claude/projects/-home-bruno-progetti-goocr/memory/`.

## Richiesta del proprietario (16/11/2026, ore 05)
- Screenshot dell'applicativo, poi redesign completo dell'interfaccia.
- Menù laterale allineato al flowchart migliore; ogni fase del flowchart (anche spezzettata) ha **un registro
  tabellare** (ElTab) e **una voce numerata** nel menù, sia che richieda intervento umano sia che no.
- Molte pagine di fase hanno ancora un registro di esempio: vanno ripensate per rappresentare, tenere sotto
  controllo e manutenere la fase.
- Le pagine di eScriptorium che "escono a caso" vanno integrate nello stile elParet.
- Fare domande a questionario (AskUserQuestion) ogni volta che conta. Controllare i crediti di sessione; se
  finiscono, fermarsi; salvare qui quanto capito.

## Stato al momento della scrittura
- Fatto stanotte: prestazioni (commit `26eb7286`) e pagina Lavori nuova (`cruscotto.py`, non committata).
- Flowchart attuale: `goocr_claude/flowchart.py` (FLUSSO, LANES, MACRO, EDGES); menù: `ui.py` (SCHEDE, GRUPPI_MENU,
  NUM_MENU); pagine di fase generiche: `attivita.py` (ATTIVITA, ESECUZIONE, `/goocr/claude/attivita/<chiave>/`).
- Analisi del flowchart già scritta in `LAVORI.md` sezione 2 (fasi di troppo: rete+vett, conv, pul; mancanti:
  controllo segmentazione, scelta modello per registro, esporta, manutenzione).

## Decisioni prese (aggiornare man mano)
- Screenshot: nessuno (niente browser in sessione; accesso con token rifiutato). Si lavora dall'HTML, il
  proprietario verifica l'aspetto.
- Flowchart: granularità fine, circa 20 fasi: ogni passo tecnico ha il suo registro (rete, vettorizzazione,
  pulizia, conversione separati).
- Registro di fase: una riga per unità di lavoro di quella fase (es. segmentazione: una riga per segmentazione,
  input a sinistra, output a destra), con filtri obbligatori perché le righe sono tante. Serve a navigare il
  dato e monitorare il processo.
- eScriptorium: guscio elParet su tutte le pagine (middleware), editor incluso, senza toccare il codice
  eScriptorium.
- Elenco delle 20 fasi approvato (16/11 ore 05:20): Caricamento 1 Scarico zip, 2 Caricamento, 3 Conversione,
  4 Classificazione pagina · Elaborazione 5 Rete neurale, 6 Vettorizzazione, 7 Pulizia pagina, 8 Controllo
  segmentazione (nuova, modello da creare), 9 Trascrizione, 10 Indicizzazione · Addestramento 11 Correzione a mano,
  12 Campagna Oracolo, 13 Oracolo, 14 Addestramento, 15 Modelli per registro (nuova) · Consultazione 16 Archivio,
  17 Albero, 18 Interesse, 19 Statistiche, 20 Esporta (nuova) · Controllo non numerato: Lavori, Errori,
  Manutenzione, Prestazioni, Impostazioni. Unità di riga e input→output per fase: vedi la domanda nel log della
  sessione o la tabella in `fase.py` quando esiste.
- Riga della segmentazione: anteprima a sinistra, anteprima con le linee disegnate a destra (immagine generata in
  cache) più i numeri.
- Filtri obbligatori: comune E registro; il registro si carica solo dopo averli scelti (poche decine/centinaia di righe).
- Ordine: prima UNA fase completa come modello (la 9, Trascrizione), verifica del proprietario, poi si replica lo
  schema sulle altre; menù e flowchart a 20 voci dopo la validazione del modello.

## Specifiche per chi continua
`SPECIFICHE.md` (16/11 ore 15:40): A tabella a tre gruppi INPUT·PARAMETRI·OUTPUT con sovra-intestazioni colorate;
B Trascrizione per riga con la striscia come input; C registri delle altre 19 fasi (tabella unità/input/parametri/
output/sorgente); D menù e flowchart a 20 voci da `fase.FASI`; E guscio elParet sulle pagine eScriptorium;
F 502 sporadici (uWSGI a processo unico: master + 2 processi + lazy-apps); G promemoria. Il proprietario ha
approvato lo schema della fase 9 con queste tre richieste (striscia, parametri, colori) dopo lo screenshot.

## Efficienza (16/11 ore 16:30)
Vedi `SPECIFICHE.md` sezione H: trascrizione mai su GPU in eScriptorium 1.0; patch fatta ma attiva solo con scelta
esplicita «gpu» (riga per riga la GPU è più lenta); cache dei modelli attiva; H.3 fatto in forma minima (`trascrizione.py`: una chiamata per pagina, +50 % righe/s);
resta da rimisurare la GPU con la chiamata unica e provare batch > 1 solo su GPU.

## Risposta di Fable (17/11/2026): commit fatto, memoria per figlio già misurata
- Commit `371717e4` con `gpu.ULTIMO`, «tra eseguita su», `storico.righe_al_secondo`.
- Non serve una nuova misura: ogni lavoro di segmentazione scrive già `memoria=… MB` (picco `ru_maxrss` del
  processo) e `storico.memoria_segmentazione(giorni=7)` dice: mediana 1.398 MB, massimo 2.213 MB su 9.097 campioni.
  Memoria disponibile ~6,4 GB: concorrenza 2 su `celery-main` è sicura (peggio +2,2 GB); 3 è al limite, da provare
  solo guardando PSI memoria. Il picco è del processo, non del lavoro: con la cache dei modelli i figli non tornano giù.
- Conferma 24 h in righe/s (dispositivo reale): CPU 3,38 (mediana 3,71), GPU 6,64 (mediana 9,31). GPU ≈ 2×.
- Via libera alla segmentazione in parallelo (LAVORI.md voce C) con `-c2` sul worker che la esegue, dopo aver
  verificato la memoria della GPU libera (la rete ci va in parallelo).

## Rapporto per Fable (17/11/2026): cosa è stato scoperto
1. La misura «GPU» di `confronto_dispositivi` per la trascrizione era falsa: il tag «dispositivo» registrava la scelta
   (cuda, in auto), non l'esecuzione (CPU). Corretto: `gpu.py` (`ULTIMO`) e `fasi_segmentazione.predict_r` scrivono
   «tra eseguita su gpu|cpu»; `storico.py` lo legge. Non ancora committato.
2. La misura in righe/s esiste: `storico.righe_al_secondo(ore)`.
3. Risultato: GPU con chiamata unica circa 2,4–2,5 volte più veloce della CPU (GPU 8,4 righe/s aggregate, 10,1 mediana;
   CPU 3,5 e 4,0). Finestra GPU corta (18 min); la scelta «gpu» è stata approvata dal proprietario il 17/11.
4. Testi GPU e CPU identici su 237 righe reali (batch 1).
5. Batch > 1 cambia i testi (batch 4: 59 su 237; 8: 66; 32: 72): scartato. Il batch 32 era circa 3× più veloce,
   ma non è accettabile per il criterio di identità (H.3).
6. Per la prossima tappa (segmentazione in parallelo): prima misurare la memoria per figlio. Non fatto.
7. Operativo: i worker celery sono stati riavviati il 16/11 sera (codice montato da `goocr_claude/`); il web
   non è stato riavviato. Coda di circa 3.000 lavori al momento del riavvio.

## Trascrizione su GPU e batch (17/11/2026) — deciso
- «tra» impostata su **gpu** (scelta del proprietario, 17/11): la prova sui testi dice che è sicura.
- Confronto su 237 righe reali (modello Sale Marasino Battesimi, 6 pagine, `prova_cpu_gpu.py` in scratchpad):
  GPU batch 1 e CPU batch 1 danno **gli stessi testi** (0 differenze).
- Batch > 1 su GPU: **scartato**. Batch 4: 59 testi su 237 cambiano; batch 8: 66; batch 32: 72. Velocità in più
  (batch 32 circa 3×), ma i testi cambiano: non è accettabile per il criterio di identità (H.3).
  Il batch resta a 1.
- Riferimento per le misure: `storico.righe_al_secondo(ore=…)`; con «gpu» il dato registrato è «tra eseguita su gpu».

## Rimisura GPU della trascrizione (16/11/2026, sera) — conclusa
- Fatto: worker celery riavviati (main, live, gpu, low-priority, intensive-inference); «tra» impostata su **gpu**;
  i lavori registrano «tra eseguita su gpu». Metrica in righe/s: `storico.righe_al_secondo(ore=…)`.
- Primo dato (GPU, circa 20 minuti da ~20:20 UTC): 112 lavori, 5,68 righe/s, mediana 9,96 righe/s per lavoro.
  (Il conteggio «1 h» precedente includeva lavori CPU prima del cambio: non usarlo.)
- **Esito (16/11 ore 22:39 UTC)**: GPU (20:21–20:39, 18 min): 880 lavori, 8,41 righe/s, mediana 10,08. CPU
  (20:39–22:39, 2 h): 2.466 lavori, 3,51 righe/s, mediana 4,04. GPU circa 2,4–2,5 volte più veloce con la
  chiamata unica. Finestra GPU corta: confermare con una seconda finestra GPU di almeno un'ora prima di cambiare
  la scelta predefinita. «tra» è ancora su **auto** (CPU); la scelta «gpu» resta a decisione del proprietario.
- 16/11 ore 20:39 UTC: «tra» riportata su **auto** (CPU) per una finestra di 2 ore, per il confronto. Dato CPU da
  leggere con `storico.righe_al_secondo(ore=2)`; la finestra GPU è di 20 minuti, quindi il confronto va fatto
  con cautela (carico diverso, dimensioni dei registri diverse). Serve una finestra GPU più lunga prima di decidere.
- Prima della modifica i dati «GPU» di `confronto_dispositivi` per la trascrizione erano falsi (vedi sotto).
- Trovato: la misura «GPU» di `confronto_dispositivi` per la trascrizione (23.550 lavori, mediana 8,3 s) è
  **falsa**. Il tag «dispositivo cuda:0 (automatico)» dice cosa è stato scelto; in «auto» la trascrizione resta su
  CPU (la patch `predict_r` agisce solo in «gpu»). Nessun messaggio registrava il dispositivo reale.
- Modificato (non committato, non ancora in esercizio): `gpu.py` (`ULTIMO`, scrive «goocr: tra eseguita su
  gpu|cpu» nel `TaskReport`), `fasi_segmentazione.py` (`predict_r` registra il dispositivo reale), `storico.py`
  (per la trascrizione legge quel dato; senza, «NON REGISTRATO»).
- Per attivarlo: riavviare i worker celery (la coda era di 3.215 lavori in corso: non riavviato). Poi: impostare
  «gpu» per la fase «tra» in Impostazioni, lasciarlo per un tempo misurabile, riportare su «auto»,
  `storico.confronto_dispositivi(ore=…)`. Manca ancora la metrica in righe/s (non estesa in `storico.py`).

## Fase 9 Trascrizione completata (17/11/2026): tre gruppi di colonne e registro per riga — fatto
- `ui.py` ElTab: opzione `gruppi` (sovra-intestazione INPUT · PARAMETRI · OUTPUT colorata, celle tinte, colonne fisse
  che funzionano con due righe di intestazione). Tabelle senza `gruppi`: invariate.
- `fase.py`: fornitori con firma `(user, docs, opz)` e `colonne_parametri`; Trascrizione a due livelli (riga, con la
  striscia `/archivio/riga/<pk>.png` come input, e pagina), limite 5.000 righe con «Tutte», pannello con il confronto
  dei modelli sulla stessa riga. Misure: 5.000 righe 2 s, 144.270 righe 10 s, livello pagina 5,7 s.
- Prova senza browser: `docker compose exec -T web python manage.py shell < strumenti/test_fase.py`.
- **Per le altre 19 fasi**: `SPECIFICHE.md` sezione C, «La ricetta, fase per fase» (7 passi) + tabella delle
  colonne per fase; la fase 9 è il modello da copiare. Verifica visiva del proprietario ancora da fare.

## Deploy senza 502 e accesso dalla rete locale (17/11/2026) — fatto
- uWSGI con master, 2 processi, lazy-apps e chain reload: per il codice Python basta `touch goocr_claude/.ricarica`
  (misurato: zero 502). `docker restart`/`up -d web` restano 50-60 s di 502: solo per compose/.env/settings.
  Dettagli in `SPECIFICHE.md` F.
- Rete locale: la porta 8080 è già inoltrata da Windows (`netsh portproxy` 0.0.0.0:8080 → 127.0.0.1:8080) e aperta
  nel firewall (regola «elParet 8080»). Dai dispositivi in Wi-Fi: `http://<IP-WIFI>:8080/` (IP Wi-Fi del PC
  Windows; l'IP Ethernet <IP-ETHERNET> non è attivo). ATTENZIONE: il portproxy deve puntare all'IP di WSL (<IP-WSL>), non a
  127.0.0.1 (si rimanda a se stesso: ERR_EMPTY_RESPONSE, successo il 17/11). Dopo ogni riavvio di WSL l'IP cambia:
  rilanciare come amministratore `strumenti/rete_windows.ps1`. Provato da Windows: raggiungibile. L'IP Wi-Fi può cambiare
  con il DHCP: fissarlo nel router o usare `http://eos.local:8080/` (mDNS) dai telefoni e tablet.
- Pagina per gli aiutanti: `/goocr/claude/lavora/` (trascrizione nel browser con ONNX): mostra il dispositivo usato
  (WebGPU se c'è, altrimenti processore), casella «solo processore», righe al secondo; corretto il salvataggio
  (`ELP.csrf` non esisteva in quella pagina: ora `csrf()` dal cookie o dal server). Account per persona (scelta del proprietario): `strumenti/aiutanti.py` crea il gruppo «aiutanti» con
  tutti i progetti e registri condivisi, e gli utenti `tablet`, `elsyca`, `bruno`, `iphone13` (password provvisoria =
  nome, da cambiare in `/profile/`). Altri: `NOMI="nome" docker compose exec -T -e NOMI web python manage.py shell
  < strumenti/aiutanti.py`. Decisione: WebGPU con ripiego sul processore.

## Dispositivo reale: regola blindata (Fable, 17/11/2026 sera) — fatto
**Una sola verità**: la riga `goocr: eseguito su gpu|cpu (tensore cuda:0|cpu)` nel `TaskReport`, scritta da `gpu.dopo`
alla fine di OGNI lavoro di inferenza (segmentazione e trascrizione). Viene da un hook globale di torch
(`fasi_segmentazione._aggancia_tensore`, `register_module_forward_pre_hook`): il dispositivo del primo tensore entrato
in una rete durante il lavoro. È fisica, non configurazione: se dice cuda, il calcolo è avvenuto sulla scheda video.
- Prova del 17/11 nel worker live: kraken originale con config cpu → `tensore cpu`; patch elParet con modo «gpu» e
  config cpu → `tensore cuda:0`. Gli hook sul singolo modello NON funzionano (kraken ricostruisce la rete in
  `prepare_for_inference`): per questo l'hook è globale.
- `dispositivo.reale()` legge PRIMA questa riga; le regole vecchie («tra eseguita su», «config=gpu») restano solo per
  i lavori precedenti. Mancando la riga: «non registrato». Test: `strumenti/test_dispositivo.py` (11 casi).
- **Per i modelli che verranno**: non dedurre mai il dispositivo da `KRAKEN_INFERENCE_DEVICE`, da `scegli()`, da
  `modo()`, dal tag «dispositivo cuda:0 (…)» né da `config.accelerator`. Quelle sono intenzioni. Se un dato
  mostrato come GPU/CPU non viene da `dispositivo.reale()`, è un bug. Per verificare a mano:
  `select substring(messages from 'goocr: eseguito su [^\n]*') from reporting_taskreport where task_id='…'`.

## Rete «mirrored» di WSL2 — PREPARATA, non eseguita (17/11/2026)
- `strumenti/rete_mirrored.ps1` (amministratore, quando nessuno lavora: 1-3 minuti di fermo totale): mette
  `networkingMode=mirrored` in `.wslconfig` (copia in `.wslconfig.prima`), toglie l'inoltro 8080, aggiunge la regola
  del firewall Hyper-V per WSL, `wsl --shutdown`, `docker compose up -d`, verifica `localhost:8080` e l'IP del PC.
  Dopo: la rete locale usa l'IP del PC Windows, senza inoltri da rifare a ogni riavvio.
- `strumenti/rete_mirrored_annulla.ps1`: torna indietro (ripristina `.wslconfig`, rifà l'inoltro con `rete_windows.ps1`).
- PROVATA il 17/11 e ANNULLATA: la rete era mirrored (WSL con <IP-WIFI>) ma `localhost:8080` da Windows non ha
  risposto in 3 minuti; non si sa se per lentezza del web a freddo o perché Windows non vede la porta di Docker in
  mirrored. Lo script ora aspetta 10 minuti e distingue i due casi (controllo da dentro WSL). Stato attuale: inoltro
  classico, funzionante. Riprovare solo con calma, o restare così (`rete_windows.ps1` dopo ogni riavvio di WSL).

## Registri delle fasi: stato al 17/11/2026 sera (Sonnet 5.5, ereditato da Fable)
- Fatti e committati: 1 scarico, 2 carico, 3 conv, 4 class, 5 rete, 6 vett, 7 pul, 9 tra, 10 ind, 11 corr, 12 camp,
  13 orac, 14 addes, 17 albero (tutti in `fasi_altre.py` salvo la 9 in `fase.py`).
- 16 Archivio, 18 Interesse, 19 Statistiche: pagine esistenti con le sovra-intestazioni, tramite `ELP.tre(cols,{chiave:gruppo})`
  e `ELP.trePos(cols,nIn,nPar)` in `ui.py` (assegnano `g` e riordinano le colonne; si passa anche `gruppi:ELP.G`).
- La pagina di fase (`fase.py` JS) ora tollera i registri senza pagina né riga (persone, pacchetti, run): niente
  anteprime né collegamenti rotti; il fornitore può dire `ordina` e `dir`.
- Da fare: 8 ctrl, 15 modelli, 20 esporta (richiedono tabelle nuove e migrazioni, vedi SPECIFICHE C), poi D (menù
  e flowchart), E (guscio sulle pagine eScriptorium).

## Menù e flowchart a 20 fasi, registri completi (Sonnet 5.5, 17/11/2026) — fatto
- Tutte le 20 fasi hanno il registro (`fasi_altre.py`, la 9 in `fase.py`); 16-19 sono le pagine esistenti con le
  sovra-intestazioni (`ELP.tre`). Nuove tabelle: `Esportazione` (0012, registrata da CSV/Excel/Word) e `ControlloPagina`
  (0013, fase 8). Le migrazioni si scrivono dal repo (la cartella è in sola lettura nel container): `makemigrations
  --dry-run -v 3`, copiare l'output in `migrations/`, poi `migrate`.
- Menù (`ui.py`) e flowchart (`flowchart.py`) derivano da `fase.FASI`: 20 voci numerate, gruppo Controllo con Lavori,
  Errori e Manutenzione (`fasi_controllo.py`, pagine senza numero). Le pagine operative vecchie (upload, campagna,
  addestra, verifica) restano raggiungibili dai bottoni «Strumenti» in cima al registro di ogni fase e evidenziano la
  voce della fase (`ALIAS_SCHEDA`). La coda `segment` compare tra le code del cruscotto.
- Fase 8: anteprima con le linee (`/anteprima/<pk>.jpg?linee=1`), pulsanti ✓ ↻ ✎ (meccanismo generico `AZIONI` +
  `azione.json`). «↻» segna soltanto: risegmentare cancellerebbe le trascrizioni, serve una tua decisione per accodarlo.
- Fase 15: sola lettura. Da decidere: scelta del modello per registro (`ModelloRegistro`) e uso da parte dell'autopilota.
- Corretto: le date dei registri erano in UTC (1-2 ore indietro): ora `fase._ora()`.
- Errori: «Riprova» solo per le trascrizioni (sicuro: aggiunge una versione). Manutenzione: pulsante «chiudi orfani».
- Da fare: E (guscio elParet sulle pagine eScriptorium), verifica visiva dei registri da parte tua, rifinire le frecce del
  flowchart (si sovrappongono in qualche punto) e i titoli troncati (Classificazio…, Vettorizzazio…).

## Antenati: catalogo di tutti i registri e raccolta dal portale (Sonnet 5.5, 17/11/2026) — fatto
- Pagina `/goocr/claude/antenati/` a 6 schede (`antenati_catalogo.py`): Come si installa · **Raccolta dal portale** · Catalogo ·
  Importa elenco · Scarico · Storico. Modelli: `RegistroAntenati` (ark `an_ua…`, tipo, anni, località, conservato, testo grezzo),
  `ImportAntenati`, `RaccoltaAntenati` (migrazioni 0014-0015).
- **Il server legge il portale** se si dichiara: User-Agent `Mozilla/5.0 (elParet, uso personale di ricerca)` -> 200; curl e UA
  generici -> 403. `robots.txt` non vieta nulla. Ricerca registri: `/search-registry/?localita=X` oppure `anno_inizio=Y&anno_fine=Y`,
  `s_size=100` (cento per pagina), `s_page=N`. Senza criterio non elenca nulla. Nessun limite di paginazione (1866: 18.650 registri,
  pagina 187 di 187). Le sitemap NON elencano i registri.
- La raccolta (`raccolta_antenati.py`, task `goocr_claude.raccolta_antenati` sulla coda `low-priority`) va a passi di 25 richieste / 45 s
  e si rimette in coda da sola; pausa mai sotto 1 s; si ferma al primo 403/429 o dopo 5 errori; si ferma e riprende dal pulsante.
  Provata dal vivo: Lovere, 339 registri in 4 richieste; stop e ripresa verificati; rianalisi su 339 righe. **La raccolta completa non è
  stata avviata**: per anno sono decine di migliaia di registri per anno (ore di richieste); la lancia il proprietario dal pulsante.
- Preferito `raccogli_catalogo_antenati.js` (alternativa nel browser, produce un file JSON per «Importa elenco») provato in jsdom con un
  sito finto, NON sul portale vero. Il preferito di scarico (`scarica_registri_antenati.js`) ora importa anche la coda preparata nel
  Catalogo («Prepara la coda di scarico»). Lo scarico degli zip dal server (`scarica_lista.py`) non è mai stato usato né provato.
- **Per archivio / Lombardia** (decisione del proprietario: l'intero portale, 1.975.005 registri, ~1,1 GB, non serve): filtro
  `s_facet_query=conservatore_s:"Archivio di Stato di X"` con `localita=*`. Verificati il 17/11: Bergamo 97.928, Brescia 9.939,
  Como 10.281, Cremona 53.196, Mantova 32.970, Milano 23.517, Sondrio 7.119 (totale ~235.000, ~130 MB, ~2 ore). Lecco, Lodi, Monza,
  Pavia e Varese danno 0 con quel nome esatto: non pubblicati o nome diverso (il portale propone solo i 5 archivi più grandi nelle
  faccette; i nomi veri si vedono nella colonna «Conservato da» del catalogo). Pulsante «Lombardia» nella scheda Raccolta.
- Corretto (17/11): il passo salvava anche `richiesta_stop` (cancellava il «Ferma» in una gara) e ricreava la riga se cancellata;
  ora `_salva` usa `update_fields`. Verificato con tre stop in momenti diversi.
- **Link diretto di scarico** (campo `manifest`, migrazione 0016): è l'indirizzo IIIF `dam-antenati.cultura.gov.it/antenati/containers/<codice>/manifest`;
  il codice non si ricava dall'ark e NON compare tra i risultati di ricerca, solo nella pagina del singolo registro. Quindi non lo si
  raccoglie in massa (235.000 richieste in più): nel Catalogo, «Ricava i link di scarico» apre la pagina dei registri scelti (5 per
  chiamata, pausa 1,2 s) e lo salva; CSV e coda di scarico lo includono.
- **Attenzione per chi lavora sul catalogo**: dopo ogni modifica ai modelli va riavviato `celery-low-priority` (carica il modello all'avvio:
  col campo nuovo in database e il modello vecchio nel worker ogni passo falliva con «null value in column manifest»). E MAI cancellare
  `RegistroAntenati` per ripulire dopo una prova senza controllare prima `RaccoltaAntenati`: il 17/11 ho cancellato 9.000 righe di una
  raccolta della Lombardia in corso (ripresa dall'inizio dell'archivio).
- **Le immagini non si scaricano né dal server né da una pagina di elParet** (17/11): manifest e immagini stanno su `dam-antenati.cultura.gov.it`,
  dietro Cloudflare, che dà 403 al server (provato con `scarica_lista.py`) e anche al browser Chrome del PC quando la richiesta parte da una pagina
  di elParet (provato con Chrome senza finestra e registro di rete: risposta 403 «Attention Required», nessun header CORS) o da una visita diretta.
  Ipotesi (non verificata): il sito accetta solo richieste che arrivano dal sito Antenati (origine/referer), per questo il preferito funziona.
  Non provare a falsificare origine o client. **Cosa funziona**: il preferito sul sito Antenati scarica e manda le pagine a elParet.
  Giro: Catalogo (o Verifica) -> «Metti in coda per lo scarico» (righe scelte in `localStorage` `elp_coda_scarico`) -> su Antenati, preferito «Scarica registri» ->
  «Collega elParet» (apre `/goocr/claude/antenati/ricevi/`, finestra che riceve con `ricevi_da_antenati.js`, accetta messaggi solo da antenati.cultura.gov.it /
  antenati.san.beniculturali.it) -> «Scarica tutti» (o «Conta pagine»). Il preferito invia ogni pagina con postMessage e aspetta l'ack; la finestra la carica con
  `registro/pagina.json` (sessione dell'utente). **A registro completo non si fa più lo zip**: la cartella di pagine diventa `<registro>_pag1-N/` nel lotto con accanto
  `<...>.json` (archivio, fondo, segnatura, link, **progetto**), e `antenati_import.avvia_se_serve` lancia `lotto_antenati.py --solo-importa --progetto-automatico
  --cancella-zip` in sottofondo (stesso meccanismo di `lotto_avvia`). Il comune (`progetto_per`) è il progetto esistente che corrisponde alla località del catalogo
  («Lumezzane Pieve (oggi Lumezzane)» -> «Lumezzane»), altrimenti viene **creato** con il nome attuale («oggi …») o la località. Il lotto importa il documento con i
  metadati veri, cancella cartella e .json; segmentazione e trascrizione restano all'autopilota (acceso) o a «Recupera». Lavoro periodico
  `goocr_claude.importa_antenati` ogni 2 minuti (beat `elparet-importa-antenati`, apps.py) riprende ciò che fosse rimasto (importazione già in corso, riavvio). Il lotto
  legge ancora gli zip (`elementi`, `apri`, `CartellaZip`). Doppioni: `registro/stato.json` dice «pronto» se il registro è già nel lotto o già un documento di elParet.
  **Provato sul portale vero**: Castro 1866 Cittadinanze (7 pagine, 9,2 MB) importato da solo, comune «Castro» creato, documento 588, Verifica «completo» abbinato per ark.
  Prova sintetica senza zip: pagine -> cartella -> importazione automatica -> comune creato (poi ripulito). Dopo modifiche a `tasks.py`/`apps.py` riavviare celerybeat e celery-low-priority.
  Ripresa: `registro/stato.json`. L'indirizzo di elParet è scritto nel preferito quando viene trascinato dalla scheda Antenati (`__ELPARET__`):
  va ritrascinato se si accede da un altro indirizzo. Il sito Antenati non manda COOP/CSP (verificato), quindi il canale tra finestre dovrebbe
  funzionare. Provato: due finestre simulate (jsdom) con portale e server finti; server con pagine finte. **NON provato sul portale vero.**
  Se i popup sono bloccati, consentirli per Antenati. Resta l'alternativa senza finestra: «Prepara la coda di scarico» (file) + zip nei Download +
  Caricamento. `scarica_lista.py` e «Metti tutti in coda» di Caricamento sono inutilizzabili.
- **Verifica** (scheda «Verifica», `antenati_verifica.py`, `verifica_antenati.js`): per ogni comune di elParet confronta catalogo e documenti: nuovo / completo /
  mancano pagine / più pagine / da verificare / solo in elParet. Abbinamento per comune (forma principale della località del catalogo contro il prefisso del nome del
  documento: distingue «Lumezzane Pieve» da «Lumezzane Sant'Apollonio»), tipo, variante (indice, processetti, allegati, **seconda copia**) e anni; dai nuovi import anche per
  ark (metadato «Link Antenati»). Pagine attese: da Antenati se note (`tot_pagine`: le conta il preferito con «Conta pagine», che le manda alla finestra «Ricevo da Antenati»
  -> `registro/conteggio.json`; si aggiornano anche al completamento di uno scarico), altrimenti dal nome dello zip importato (`_pag1-N`): in quel caso si vedono solo importazioni
  incomplete, non pagine aggiunte dopo da Antenati. Il confronto è sul catalogo salvato, senza richieste al portale: «Aggiorna il catalogo di questo comune» rilancia la raccolta.
  Trappola corretta: `_documenti(user)` unisce le tabelle di condivisione, serve `Count('parts', distinct=True)` (senza, le pagine risultavano ×16).
  Risultato al 17/11 (catalogo Lombardia 234.950 registri): Gardone 18 nuovi, Nave 34 nuovi (12 su 55 importati), Marone 1 (1814 Nati, «con Vello»), Caino/Lumezzane/Polaveno
  solo seconde copie e allegati, Sale con Marasino «1814 Nati, indice» con 10 pagine contro 9 dello zip, Carcina/Sarezzo/Sulzano/Villa a posto.
- **PROVATO sul portale vero il 17/11/2026**: Castro 1866 Cittadinanze, 7 pagine, 9,2 MB (circa 1,3 MB a pagina), arrivate a elParet dal preferito e composte in
  `Castro_1866_Cittadinanze_pag1-7.zip` nel lotto con `.json` dei metadati veri; il lotto lo riconosce. Il primo tentativo aveva fallito perché Django manda COOP
  `same-origin` e su localhost `window.opener` risultava null (corretto solo sulla pagina «ricevi»).
- **Risposte non valide del portale** (17/11, Concesio, 61 registri): il server dei file ogni tanto risponde 200 con corpo vuoto (log: «pagina N del registro … rifiutata: 0 byte») o troncato;
  dopo ~450 MB di fila il portale sembra limitare le richieste. Il preferito ora valida ogni immagine (inizio FF D8, fine FF D9 negli ultimi 32 byte, almeno 100 byte), riprova 4 volte con attese 8/16/24 s,
  **alza la pausa tra le pagine** (+1 s a ogni risposta non valida, fino a 8 s) e dopo **3 registri falliti di fila** ferma la coda e **riprende da solo** (casella «riprendi da solo», attese 5/10/20/30 min,
  al massimo 6 tentativi; i registri completi e le pagine già inviate non si riscaricano). Il server rifiuta e spiega JPEG non validi o troncati (`antenati_scarico.pagina`). Cause reali non confermate:
  se capita ancora guardare il messaggio nella riga del registro e i log del web.
- «Probabilmente in elParet»: confronto per parole del comune, tipo e anni con i documenti; non è un abbinamento certo.
- Da fare: verifica visiva della pagina da parte del proprietario (non ho potuto aprirla autenticata); dopo la prima raccolta grande
  controllare tempi del Catalogo (limite 2.000 righe, filtro «stato» legge fino a 200.000 righe).

## Pagina Lavori: impaginazione (18/11/2026, screenshot del Lavori con dati veri) — fatto
- «Ultimi lavori finiti»: la colonna Esito mostrava l'HTML grezzo: ora è una colonna con `html`.
- «Adesso»: durata sempre su una riga, comune troncato con i puntini (non invadeva il registro). Le tre schede in alto ora sono una griglia (Adesso più larga).
- Barra laterale: «Impostazioni» e «Comprimi» ora alla stessa misura delle voci del menu; sotto 720 px la barra diventa solo icone. Ancora da fare: su telefono (390 px) il contenuto della pagina Lavori è più largo dello schermo (tabelle e intestazione: serve un layout a colonna, non è stato fatto). E la rotellina sulle tabelle: ElTab limita l'altezza di ogni tabella alla finestra, quindi la rotellina scorre prima la tabella e poi la pagina. Decidere se togliere il limite nelle pagine lunghe.
## Grafici macchina e pagine al minuto (18/11/2026) — fatto
- Storico permanente in `MisuraMacchina` (migrazione 0017): un campione ogni 30 s dal worker GPU con CPU, RAM, GPU, memoria GPU, trascritte e segmentate al minuto.
  Non c'è più un limite di 6 ore. `storia.json?intervallo=1h|6h|24h|7g|1m|tutto` fa la media per blocchi (30 s, 5 min, 30 min, 1 h, 1 giorno).
- In Lavori: un riquadro per la macchina e uno per ogni fase automatica (conversione, segmentazione, pulizia, trascrizione, indicizzazione). Legenda a sinistra con colore, nome e ultimo valore. Segmentazione e trascrizione: pagine al minuto divise per dispositivo reale (GPU e CPU) con linee separate, perché non lavorano mai insieme. Asse con data e ora.
- Lo zero della GPU in quel momento era reale: `nvidia-smi` nel worker risponde. Il grafico mostra la linea spezzata quando manca il dato.
## Menu laterale e storico delle modalità GPU/CPU (18/11/2026) — fatto
- Menu: le voci scorrono in `.snav`; Impostazioni e Comprimi restano fissi in fondo (prima si sovrapponevano alle voci scorrendo).
- Storico: ogni campione (30 s) registra in `MisuraMacchina.modi` la modalità impostata per ciascuna fase (auto/gpu/cpu) e il dispositivo che ne risulta.
  Ogni cambio di modalità viene scritto in `CambioModo` (chi, quando, da, a, dispositivo risultante). Lavori mostra gli ultimi 50 cambi.
- Verifica: `POST /goocr/claude/gpu.json` con `{fase, modo}` registra il cambio; test eseguito con la fase tra.
## Sfondo per modalità e torta dei tempi (18/11/2026) — fatto
- Lista dei cambi tolta da Lavori. Segmentazione e trascrizione: sfondo colorato per la modalità impostata in quel momento (GPU viola, CPU arancio, automatico blu), con legenda.
  La modalità viene dal campione (`MisuraMacchina.modi`), mediata per blocco: `mod_rete` e `mod_tra` nei punti dello storico (intervalli fino a 7 giorni).
- Torta «Tempo medio per fase» in fondo: secondi per pagina dalla stima di Prestazioni (rete, vettorizzazione, pulizia, trascrizione, indicizzazione), ordinate per dimensione.
  Calcolata nel cruscotto (worker low-priority), letta dalla cache.
## Trascrizione vuota del modello SaleMarasino 1738-1816 Battesimi (18/11/2026) — diagnosi
- Test con il CLI di Kraken 7.0.1 nel worker live, stessa pagina (`documents/293/IMG_2182.jpg`): il modello id 8 (1738-1816 Battesimi) produce 0 righe di testo;
  il modello v4 produce 197 righe leggibili. Il modello 8 non è utilizzabile.
- Nel database il modello 8 ha `training_epoch = 10` e `training_accuracy = 0.0`: l'addestramento non ha imparato. Il modello 14 (Oracolo) ha accuratezza 0.0 come il 8.
- **Eseguito il 18/11 (su richiesta):** cancellato il modello id 8 e il suo file (cartella `models/905efdee/` rimossa). Nessun messaggio in coda con il modello 8 (verificato su live, default e segment). Lo storico dei lavori è stato conservato: il collegamento al modello è diventato vuoto (SET_NULL).
- **Eseguito il 18/11 (su richiesta):** le 36 pagine del registro senza testo nel layer v4 (trascrizione 591) sono state accodate in `live` con il modello v4 (id 6). Il layer 593 (1738, vuoto) non è stato toccato.
- Il layer 593 non è stato toccato. Non cancellare né rigenerare senza decisione: prima scegliere il modello da usare per il registro.
## Cookie del portale che bloccano lo scarico (18/11/2026) — modificato, da verificare sul portale
- Causa verificata sul messaggio d'errore: l'intestazione della richiesta supera il limite del server del portale (400). Il browser accumula 97 cookie (219 kB) per antenati.cultura.gov.it:
  `AWSALB`/`AWSALBTG` (bilanciatore, rinnovati a ogni richiesta), `PHPSESSID` (una sessione nuova a ogni pagina), `antenati_nav_history` (cresce).
- Modifica: il preferito legge il portale con `credentials: 'omit'` (`portale()` in `scarica_registri_antenati.js`): il browser non salva né invia i cookie del portale.
  Se il portale risponde 403 (Cloudflare, `cf_clearance`), riprova una volta con i cookie. **Non provato sul portale vero.**
- Il banco di prova `prova2.js` dà 3 errori anche con la versione precedente del preferito: il problema è nel banco (mock delle immagini), non nella modifica. Da sistemare.
## Modello ORACOLI_V1 (18/11/2026) — addestramento avviato
- Cancellato il modello 86 «SaleMarasino-Morti-Oracolo2» (accuratezza 0.0, nessun lavoro in corso o in coda che lo usasse). I lavori storici restano (SET_NULL).
- Addestrato ORACOLI_V1 su le pagine lette dall'Oracolo: 173 pagine, 156 per l'addestramento e 17 tenute da parte per la prova (una ogni dieci).
  Avviato con `lancia_addestramento(...)`, da zero (nessun modello di partenza). Lo segue «Lavori in corso».
- **Completato**: ORACOLI_V1 (id 87) con 38 epoche e accuratezza 0.714.
- **Avviato** il recupero di tutti i comuni con ORACOLI_V1 (segmentazione e trascrizione). Segue il registro del lotto e «Lavori in corso».
- Il recupero di Concesio con v5 è stato fermato prima della trascrizione.
- Il recupero di Concesio avviato prima usa ancora SaleMarasino-v5 per la trascrizione: la segmentazione va bene, la trascrizione con v5 non serve più.
## Carico del server e concorrenza (18/11/2026) — fatto
- Stato: memoria disponibile 5,3 GB su 12, pressione bassa. Il carico è 12-13 su 12 processori: la CPU è satura, non la RAM.
  Il lavoro è in gran parte nei thread di PyTorch e Kraken dentro ogni processo.
- Abbassata la coda live da 2 a 1 processo a caldo (comando remoto Celery, senza riavvio): il processo in più è in chiusura.
- Impostazioni > «Concorrenza dei worker»: un campo per coda (live, main, low-priority, gpu) con «Applica». Modulo `concorrenza.py`, endpoint `concorrenza.json`.
  Il valore vale finché il worker resta acceso; al riavvio torna quello di `.env`.
- Da fare se il carico resta alto: limitare i thread (`OMP_NUM_THREADS`, già nel compose) richiede di ricreare i container worker (riavvio di pochi minuti).
- **Grafici processi e thread** (Lavori): ogni campione (30 s) registra processi figli e thread di tutti i worker. Il conteggio lo chiede ogni worker con il comando remoto `elparet_threads` (`concorrenza.py`, registrato in `apps.py`). Migrazione 0020.
  Riavviati tutti i worker per registrare il comando: l'ultimo riavvio ha interrotto le trascrizioni in volo del recupero di tutti i comuni.
## ORACOLI_V1 senza file (19/11/2026) — trascrizioni in errore
- Il modello 87 ORACOLI_V1 risulta addestrato (38 epoche, 0.714) nel database, ma il file `models/b692d24c/oracoli_v1.safetensors` non esiste su disco (cartella vuota).
  Ogni trascrizione con quel modello falliva con «is not a regular file».
- Fermato il recupero di tutti i comuni. Tolte dalle code `live`, `default` e `low-priority` le trascrizioni con il modello 87 (38.603). Backup di tutte le code in `/tmp/code_backup_oracoli.json` (nel worker live).
- **Causa trovata (19/11)**: l'addestramento è arrivato all'epoca 38 (accuratezza di validazione 0.72) e alle 20:52 del 18/11 il worker GPU ha ricevuto lo spegnimento ordinato
  (un mio riavvio di `celery-gpu` per la misura dei processi). Il processo di addestramento è morto prima di salvare il file. Il modello è rimasto nel database con i valori
  dell'ultima validazione, ma senza file. Il registro del task (`train_from_collection`) è rimasto «in corso», senza data di fine.
  **Regola**: non riavviare il worker GPU mentre è in corso un addestramento.
- Il 19/11 su richiesta: svuotate tutte le code (backup completo in `/tmp/code_backup_completo.json` nel worker live) e annullati nel registro 37.770 lavori in attesa.
- DA DECIDERE: riaddestrare ORACOLI_V1 salvando il file, oppure cancellare il modello 87. Non ripartire il recupero con il modello 87 prima.
## Identificazione scrittore (fase 11, 19/11)
- Fase «Identificazione scrittore» (`scrit`) dopo Indicizzazione, nel gruppo Elaborazione: usa l'atto (evento indicizzato) per il raggruppamento.
- Modalità automatico/GPU/CPU già nelle impostazioni. Il calcolo della firma delle righe NON è ancora scritto: la fase è solo il posto nel flusso.
- Prossimo: calcolo della firma per riga (GPU), raggruppamento per scrittura (CPU), conferma dei gruppi con nome.
- Firma appresa (19/11): `scrittori_firma.firma_appresa` usa l'uscita dello strato L_16 del modello di trascrizione, media sulla larghezza, 400 valori.
  Test su 300 righe di Marasino: a soglia 0.90 → 132 gruppi, 119 da una riga. Il raggruppamento non è ancora affidabile.
  Serve un campione etichettato a mano (gruppi confermati) per scegliere la soglia. Il calcolo sulla CPU è lento: 300 righe in un comando.
- Righe con atto: 13.566 `ScrittoreRiga.atto` = id dell'evento indicizzato (atto). Una riga con due eventi (indice) non assegnata.
## Titoli di chi firma (19/11)
- `goocr_claude/titoli.py`: vocabolario dei titoli (arciprete, curato, parroco, economo, delegato, ufficiale, sindaco, segretario, notaio, podestà, sacerdote) e titolo_registro(nome) che dà il titolo dominante del registro con la quota.
- Verificato su 3 registri: Battesimi 1738-1816 → arciprete (87%); Morti 1812 → delegato (64%); Nati 1807 → delegato (78%). Matrimoni allegati non trovato: il nome nel database differisce, da sistemare.
- Titoli nel database (TitoloFirma, TitoloRegistro, migrazione 0023). Seme inserito una volta; l'indicizzazione (indice.indicizza_parte → titoli.registra_pagina) aggiorna occorrenze e aggiunge candidati con confidenza OCR.
- Fase 10 Indicizzazione: tabella «Titoli per registro» e livello «Parole candidate». I candidati sono ancora quasi tutti nomi di persona: serve l'approvazione a mano prima di usarli.
- Nomenclatura: la fase si chiama «Identificazione mano estensore» (estensore = chi redige e firma l'atto, mano = la scrittura). Nei nomi di codice resta «scrittore» (da rinominare a parte).
- Scheda «Titoli della mano estensore»: scartati in fondo, riportabili tra i candidati; striscia della riga letta al passaggio del mouse, con la lettura dell'OCR.
- Titoli come frasi intere (19/11): «ufficiale dello stato civile», «delegato dall'ufficiale dello stato civile». «notificante» tolto dai segnali (indica il dichiarante, non l'ufficiale). Candidati ricostruiti su tutte le 264 pagine con trascrizione.
- 19/11 sera: le 13 parole di base (arcip, delegat…) sono cancellate dal database: non derivavano da nessuna frase. Il seme non viene più reinserito; il titolo proposto per una frase nuova viene da SEME nel codice (titolo_da_radice). Frammenti riapprovati, tre nomi (carlo, simone, l'acqua) tornati candidati.
- Da fare: approvazione dei candidati, lista di nomi più completa, collegamento all'ufficiale.
## Cancellazione delle letture di Oracolo (19/11, notte)
- Cancellate 11.156 trascrizioni «Claude» (importazione non affidabile: su una pagina di prova nessuna lettura coincideva con quella di Kraken). Backup in `/usr/src/app/media/backup_oracolo.json` nel container web (2,2 MB).
- Non cancellata la trascrizione «kraken:SaleMarasino-Battesimi-Claude19c» (modello di Kraken, 535 righe).
- Verifica prima dell'import (views._importa → verifica_lettura.verifica_pagina): per ogni pagina le letture nuove devono coincidere almeno al 50% con le altre trascrizioni della riga; altrimenti nulla viene salvato. Pagine senza altre letture risultano «non verificate».
- Titoli: senza le letture di Oracolo il rilevatore non trova nuove frasi finché non si reimporta.
## Standard delle tabelle (20/11)
- Stile unico per le tabelle a mano (ui.py): il testo va a capo, le intestazioni anche, i nomi di codice restano su una riga. Le tabelle ElTab restano su una riga.
- Da convertire a ElTab (regola: ogni tabella passa da ElTab): circa 33 tabelle a mano in 17 file. Priorità: pagine.py (7), campagna.py (4), addestra.py (4), revisioni.py (3), poi il resto.
## Audit 20/11 (pagine e lato server)
- 43 pagine controllate con Chrome di controllo (127.0.0.1:9555, autorizzato): nessun errore JavaScript, nessuna richiesta fallita. Strumento: audit.ps1 (scratchpad).
- Corretti: riquadro «Macchina e produzione» di Lavori non chiuso (la tabella Per comune finiva lontana dal titolo); clic sui pulsanti dentro una riga ElTab apriva la riga (la priorità in Comuni non si salvava).
- GUASTO PRINCIPALE: priorita.accoda rimetteva in trascrizione ogni 5 minuti 97 pagine segmentate ma senza righe (28.000 trascrizioni/giorno su 769 pagine, più 11.000 indicizzazioni a cascata). Corretto: salta pagine senza righe e pagine già passate dallo stesso modello. Verificato: giro delle 09:58 → 0 pagine.
- Da decidere: 1.861 pagine mai segmentate (stato 0): la loro coda è stata svuotata il 19/11 su richiesta e nessuno le rimette in segmentazione.
- Autopilota: anche la sua fase di trascrizione girava per sempre sulle pagine senza righe, e non tornava mai alla segmentazione. Corretto (35915a4d): ora invia pagine nuove, 40 ogni 10 minuti; restano ~3.781 pagine da trascrivere, poi passa a segmentare le 1.861 pagine.
- Rumore nei log eliminato (48d987cb): attività periodiche nella REPORTING_TASKS_BLACKLIST. Verificato: 0 errori in 5 minuti, 49 attività riuscite. Worker live, main e gpu non riavviati: prendono la modifica al prossimo riavvio.
## Smaltimento coda (20/11 pomeriggio)
- Worker di segmentazione portato a 2 processi (pool_grow, senza riavvio): segmentazioni ~3x, memoria stabile, swap ~3,3 GB. Non salire a 3 (ogni processo fino a 2,2 GB).
- Terzo ciclo: il recupero del lotto rilanciava le pagine «pending» (solo in fila) → migliaia di doppioni. Corretto (7618d8c4) e recupero riavviato.
- Doppioni tolti con backup (media/backup_code_dedup*.json): segment da 19.001 a 6.430; default da 21.329 a 7.987 (doppioni per pagina, stesso modello). Script in media/dedup.py e media/dedup_pagine.py.
- I record dei doppioni restano «in coda»: li chiude l'attività orfani ogni 30 minuti.
## INCIDENTE 20/11 pomeriggio — risegmentazione con perdita di testo
- Il recupero del lotto (lotto_antenati.py, avviato dall'autopilota) considerava «da segmentare» le pagine con ultima segmentazione «annullata» (effetto della cancellazione del 19/11), anche se avevano già righe, e le risegmentava con override=True.
- Danno: 213 pagine risegmentate (208 indici di Marone, 3 Lumezzane, 2 Carcina): righe e trascrizioni automatiche cancellate (Morti-Oracolo, v5, Generale_v3, v4, Battesimi-Oracolo). Nessuna correzione a mano persa; i 612 eventi restano (1 corretto a mano) ma puntano a righe vecchie: si rigenerano dopo la nuova trascrizione.
- Fermato in tempo: 4.710 risegmentazioni di pagine già trascritte tolte dalla coda (backup media/backup_segment_prima_di_solo_nuove.json, record annullati).
- Il mio dedup delle 13:12 teneva il messaggio più vecchio (già annullato): la segmentazione era ferma. Ripulito tenendo solo messaggi con lavoro in attesa/in corso (backup media/backup_code_validi.json).
- Ripristino: 208 pagine rimesse in trascrizione su live con SaleMarasino-Morti-Oracolo.
- Autopilota: fase di segmentazione SOSPESA (e017d7a4). PRIMA di riattivarla: lotto_antenati deve escludere le pagine che hanno righe e non usare override su di esse.
- Nessun backup del database trovato: va previsto un backup periodico (pg_dump).
## Pulizia modelli e trascrizioni (20/11 sera, scelta dell'utente)
- Eliminati 11 modelli: senza file (Autopilota-20261113-2133, ORACOLI_V1), addestramenti mai finiti (Generale_v1, GEnerale_v2, Battesimi-Opus5-da-Oracolo pk 16, Claude19, Claude19b), prove piccole (McCATMuS, SaleMarasino-v1, Claude19c, Battesimi-Opus5). Restano 9 modelli.
- Cancellati i loro livelli (665 livelli, 29.021 righe), il livello tutto vuoto SaleMarasino-1738-1816-Battesimi, 1.649 livelli con meno di 5 righe e 805 righe vuote. Livelli «Manuale» e livelli usati da collezioni esclusi. Nessun backup, per scelta.
## Prossimi passi
1. Screenshot delle pagine attuali (browser headless o tool browser).
2. Questionario al proprietario: flowchart proposto, numerazione, pagine eScriptorium da inglobare.
3. Implementazione fase per fase, commit per fase.

## Fase modello: Trascrizione (9) — fatta il 16/11 ore 05:40, in attesa di verifica del proprietario
- `goocr_claude/fase.py`: catalogo `FASI` (20 voci: numero, chiave, gruppo, titolo, automatica, unità, input,
  output, metodi Celery), pagina generica `pagina(request, chiave)`, `registri_json`, `righe_json`, fornitori
  `FORNITORI[chiave] = funzione(user, doc) -> {'colonne_input', 'colonne_output', 'righe'}`.
- URL: `/goocr/claude/fase/<chiave>/` (+ `registri.json?comune=`, `righe.json?registro=`). Il menù «Trascrizione»
  punta già a `/goocr/claude/fase/tra/` (`ui.py`, SCHEDE). Le altre chiavi rispondono con «registro da costruire».
- Schema della pagina: numero colorato per gruppo + titolo + pill automatica/umana; riga «una riga per … · input →
  output»; riepilogo dalla cache del cruscotto (in corso, in coda, ultima ora, 24 h, errori, ritmo; zero query);
  filtri comune → registro (obbligatori) + «Carica»; legenda INPUT/OUTPUT; ElTab con colonne input (bordo grigio)
  e output (bordo e sfondo colore primario); clic sulla riga → pannello con anteprima grande, tutti i campi,
  link «Pagina elParet» e «Editor eScriptorium». Lo stato dei filtri sta nella query string (ricaricabile).
- Riga della Trascrizione: una per (pagina, trascrizione): input anteprima, n. pagina, righe segmentate, modello,
  origine (modello / a mano / Oracolo / addestramento); output esito (fatto, + «nuovo in coda/in corso», errore,
  in coda, da fare, non segmentata), righe, vuote, confidenza media %, estratto (2 righe), durata, GPU/CPU,
  quando, ultimo messaggio. Misura: 168 righe in 1,0 s per un registro da 27 pagine.
- Per replicare su un'altra fase: scrivere `_righe_<chiave>(user, doc)` con lo stesso contratto e registrarla in
  `FORNITORI`; cambiare l'URL della voce in `ui.py` SCHEDE. Le colonne input/output vengono dal fornitore.
- Da fare dopo la verifica: menù a 20 voci + gruppo Controllo (ui.py GRUPPI_MENU/SCHEDE/NUM_MENU, flowchart.py
  FLUSSO/MENU_FASE/MACRO/EDGES), guscio elParet sulle pagine eScriptorium (middleware in stato.py:
  PannelloMiddleware aggiunge già il pannello; estenderlo a barra+menù), poi i fornitori delle altre fasi.

## Segmentazione in parallelo (17/11/2026) — provata e RIPRISTINATA a 1
- Provata `CELERY_MAIN_CONC=2` (`.env`, non tracciato da git): dopo il riavvio due figli in trascrizione, nessuna
  segmentazione eseguita in quella finestra (vedi sotto). Verificata la memoria a livello di container.
- Esito: **non sicura** con il margine attuale. RSS dei container celery insieme ~7,3 GB (main 2,8, live 2,6, gpu
  0,7, low-priority 0,7, intensive 0,5); memoria disponibile 4,6 GB, RAM libera 122 MB. Due segmentazioni con
  picco 2,2 GB ciascuna superano il margine. Il rapporto precedente contava solo il worker `default`: sbagliato.
- Ripristinato `CELERY_MAIN_CONC=1` e ricreato `celery-main`: 1 figlio attivo, memoria disponibile 5,8 GB.
- Code reali (Redis, 17/11): `default` 11.973 messaggi (7.116 trascrizioni, 4.736 segmentazioni, 115 conversioni),
  `live` 11.595 (trascrizioni). Le 78 segmentazioni e 3.118 trascrizioni «in corso» nel DB sono record vecchi
  (14/11) rimasti attivi dopo i riavvii: non sono lavoro reale.
- Per riprovare: con `CELERY_LIVE_CONC=1` (libera circa 1,3 GB) oppure a coda `live` vuota; poi `CELERY_MAIN_CONC=2`
  e verificare il picco reale delle segmentazioni contemporanee prima di tenerlo.

## Code e record orfani (17/11/2026, verificato su DB e Redis) — da decidere
- Stati di `TaskReport`: 0 in coda, 1 in lavorazione, 2 **errore**, 3 completato, 4 annullato.
  Il rapporto precedente chiamava «in corso» i 78 segmentazioni e 3.118 trascrizioni dello stato 2: sono **errori**
  del 14/11. Trascrizioni: il file del modello `autopilota-20261113-2133.safetensors` non esisteva più («is not a
  regular file»). Segmentazioni: 73 sospese da oltre un'ora, 4 idem, 1 «CUDA out of memory». `chiudi_orfani` non li
  tocca (agisce solo sullo stato 0). Chiuderli come annullati cambierebbe la storia degli errori: decisione del
  proprietario.
- `chiudi_orfani(30)` eseguito: 2 record chiusi (stato 0 senza messaggio in Redis).
- Redis `default`: 11.869 messaggi. Trascrizioni 7.018 (id unici): nel DB 4.309 in coda, **2.704 già annullati
  (stato 4)**, 5 completati. Spostarle tutte in `live` rieseguirebbe lavori annullati: NON fatto. Se si sposta, solo
  le 4.309 in coda, a worker fermi, e le 2.704 annullate vanno tolte da Redis.
- Segmentazioni in `default`: 4.736, tutte in stato 0, dietro le trascrizioni. Non si sbloccano con la concorrenza.
  Opzioni: spostamento selettivo (sopra) oppure coda `segment` dedicata per i messaggi nuovi.
- `CELERY_MAIN_CONC=1` (ripristinato). `CELERY_LIVE_CONC` non toccato.

## Code ripulite (17/11/2026, ore 04:08 locali) — eseguito
- Backup prima della scrittura: `scratchpad/coda_backup_1794884898.json` (base64, ricostruibile con RPUSH nell'ordine salvato).
  Contiene default 11.771 e live 11.168 messaggi al momento del backup. Esiste anche `coda_backup_1794884828.json`, fatto
  dalla prova a secco (stesso contenuto, poco prima).
- `celery-main` fermato con `docker stop -t 600` (chiusura ordinata) e riavviato dopo.
- Eseguito: `default` riscritta con 4.736 segmentazioni in stato 0 e **115 conversioni** (`core.tasks.convert`, senza
  record in stato); 4.309 trascrizioni in stato 0 spostate in `live` (LPUSH, stesso ordine). Scartate in `default`
  2.597 trascrizioni annullate (stato 4). In `live` scartate 3.036 trascrizioni annullate.
- Le 115 conversioni sono state tenute: scartarle avrebbe perso lavoro reale. Quindi `default` ha 4.851 messaggi, non 4.736.
- Verificato: `llen default` 4.851, `llen live` 12.391; nessun messaggio in coda cita il modello 13 (autopilota-20261113-2133);
  le segmentazioni partono (circa 9 s ciascuna sul worker `default`).
- Record di errore del 14/11 (78 segmentazioni, 3.118 trascrizioni, stato 2): lasciati come storia, non toccati.
- Il modello non è stato rigenerato: le pagine saranno riaccodate dall'autopilota con il modello corrente.

## Voce C.3 (da fare): coda dedicata `segment`
- Dedicare una coda `segment` servita da `celery-main` (concorrenza da decidere con la memoria, vedi sopra), e
  instradare le segmentazioni nuove lì (`CELERY_TASK_ROUTES` o `apply_async(queue='segment')` in `goocr_claude/`).
  Così le segmentazioni non finiscono più dietro le trascrizioni in `default`. Le 4.736 già accodate sono ora in testa.

## H: annullati non eseguiti (17/11/2026) — fatto
- `goocr_claude/annullati.py`, installato da `fasi_segmentazione.installa()`: `TaskReport.start()` non riporta a
  «in lavorazione» un record annullato (altrimenti a fine lavoro diventava «completato»); i task `transcribe` e
  `segment` escono subito se il loro record è annullato. Si spegne con `ELPARET_ANNULLATI=0`.
- Verificato con un record di prova annullato, poi rimosso: `start()` lascia lo stato 4; il task non esegue.
- Riavviati `celery-main` e `celery-live` in modo ordinato (`docker stop -t 600`): nessun errore nei log.
- Causa: 5.633 messaggi annullati erano ancora in coda (vedi sopra); l'annullamento cambia il record, non il messaggio.

## C.1: ricambio dei figli (17/11/2026) — fatto
- `docker-compose.yml`, `celery-main`: `--max-tasks-per-child=10` → `3`. Ricreato `celery-main` in modo ordinato;
  verificato `max-tasks-per-child=3` e 2 processi (1 figlio di lavoro più il master).

## C.3: coda dedicata `segment` (17/11/2026) — fatto, verifica in corso
- Kombu su Redis consuma le code con `queue_order_strategy = round_robin` (predefinita): non nell'ordine di `-Q`.
  La premessa precedente («l'ordine di -Q decide») era sbagliata; con più code si alternano.
- `override/settings.py`: `CELERY_TASK_ROUTES['core.tasks.segment'] = {'queue': 'segment'}`. È il file di
  configurazione di elParet montato su eScriptorium; nessun codice di eScriptorium toccato.
- `docker-compose.yml`, `celery-main`: `-Q segment,default`. Nessun altro worker ascolta `segment`.
- Riavviati `goocr-web-1` (per il routing lato chi pubblica) e `celery-main` in modo ordinato.
- Verificato: l'instradamento di `core.tasks.segment` risolve a `segment`; `core.tasks.convert` resta su `default`.
- Le 4.736 segmentazioni già in `default` restano lì: si svuotano alternate alle conversioni (round robin).
- Da verificare: `llen segment` cresce quando l'autopilota accoda; in `default` passano conversioni e segmentazioni
  vecchie insieme. Non ancora osservato: nessuna segmentazione nuova è stata accodata dopo il cambio.
- La concorrenza 2 resta ferma.

## Per Fable: CPU e GPU segnate male, problema ciclico (17/11/2026)
**Sintomo.** Il registro e le statistiche dicono «GPU» per lavori che sono girati su CPU, e viceversa. Succede da
tempo, più di 20 volte; ogni correzione ne ha sistemata una parte.

**Causa.** Il sistema scrive due cose diverse con lo stesso nome:
1. il tag di **scelta** («dispositivo cuda:0 (automatico: scheda video libera)»), scritto all'avvio del lavoro
   da `gpu.py`: dice cosa era *permesso*;
2. il dispositivo **reale**, cioè quello che kraken ha ricevuto (`config=gpu|cpu`) o quello registrato a fine lavoro
   («tra eseguita su gpu|cpu»).
In modalità automatica la trascrizione sceglie `cuda` ma resta su CPU (la patch sul riconoscimento agisce solo se
la fase è su «gpu»). Chi leggeva il tag di scelta riportava «GPU» per lavori CPU. Il problema si ripresentava perché
ogni modulo (`fase.py`, `storico.py`) faceva il suo parser, con regole diverse, e il ripiego sul tag restava.

**Soluzione definitiva (ora).**
- `goocr_claude/dispositivo.py`: `reale(metodo, messaggi)` è l'unico punto che decide GPU, CPU o «non registrato».
  Non usa mai il tag di scelta. Indicizzazione e pulizia: sempre CPU.
- `fase.py` e `storico.py` lo chiamano; non hanno più parser propri né ripiego sul tag.
- `strumenti/test_dispositivo.py`: otto casi, incluso quello che prima dava «GPU» (automatico, senza esecuzione).
  Eseguito: tutti OK.
- Dove il dato manca (lavori prima del 17/11), la colonna dice «non registrato»: non si indovina.

**Da verificare.** Il registro su `/goocr/claude/fase/tra/` deve mostrare GPU o CPU solo per i lavori nuovi, e
«non registrato» per i vecchi. La sintassi del JavaScript non è stata verificata: `node` non è né nel container
né sull'host.

## Registri delle altre fasi (17/11/2026) — in corso
- Fase 10 Indicizzazione (`goocr_claude/fasi_altre.py`, chiave `ind`): fatto. Unità pagina; INPUT registro, pagina,
  righe, tipo di pagina; PARAMETRI regola (tipo del registro), dispositivo, durata; OUTPUT esito, eventi, avvisi,
  corretti a mano, quando. Verificato: 236 pagine in 0,17 s.
- Fase 7 Pulizia (`fasi_altre.py`, chiave `pul`): fatto. Unità pagina; INPUT registro, pagina, linee prima, ritaglio
  salvato; PARAMETRI opzioni del progetto (ritaglio, strisce), dispositivo, durata; OUTPUT esito (pulita / da rifare se
  le opzioni sono cambiate / in coda / errore / da fare), linee dopo, quando. Verificato: 236 pagine in 0,09 s.
  Da fare nel registro: «linee prima» è quelle attuali (non si conserva il numero prima della pulizia).
- Fasi 5 Rete neurale (`rete`) e 6 Vettorizzazione (`vett`): fatte, stesso lavoro di segmentazione letto due volte.
  Tempi e dimensioni dai messaggi (dal 17/11; le pagine più vecchie mostrano celle vuote). Verificato: 236 pagine in 0,3 s.
- Fase 11 Correzione a mano (`corr`): fatta. Unità riga corretta; INPUT registro, pagina, riga, lettura automatica
  con confidenza; PARAMETRI modello, chi; OUTPUT testo corretto, differenza, quando. Hover e striscia dalla riga.
  Verificato su un registro con 4 correzioni (0,03 s).
- Fase 14 Addestramento (`addes`): fatta. Unità run di addestramento (TaskReport train/segtrain); righe, modello di
  partenza, modello prodotto, epoche, precisione, errori, esito. Non legata a un registro né a pagine (conteggi {}).
  Verificato: 93 run in 0,05 s. Il dispositivo non è registrato per l'addestramento.
- Fase 4 Classificazione pagina (`class`): fatta. Unità pagina; INPUT registro, pagina, file originale (anteprima al
  passaggio); OUTPUT tipo assegnato, corretto a mano (tipo nell'editor diverso da quello automatico), esito, aggiornato.
  Verificato: 236 pagine in 0,03 s.
- Fase 3 Conversione (`conv`): fatta. Unità pagina; INPUT registro, pagina, file originale, MB; PARAMETRI passo
  (conversione / compressione / miniatura), dispositivo CPU, durata; OUTPUT esito, quando. Le pagine senza record in
  `TaskReport` mostrano «nessun lavoro registrato»: i record vecchi possono essere stati ripuliti (ritenzione).
- Fase 1 Scarico zip (`scarico`): fatta, senza modello nuovo: legge la cartella dell'utente (`caricamento._righe`).
  Da fare: il modello `Scarico` (link, comune, anno, tipo) scritto in `_avvia_scarica`, come da spec. Il registro
  mostra il nome del pacchetto, che contiene già comune, anno e tipo.
- Fase 2 Caricamento (`carico`): fatta, unità lotto (`Lavoro` tipo lotto). Ci sono lotti rimasti «in corso» dal
  16/11: il registro li mostra come «in corso (da verificare)», non li chiude.
- Fase 13 Oracolo (`orac`): fatta. Unità pagina con lettura «Claude»; righe, lette, vuote, chi, quando. Verificato: 34 pagine.
- Fase 12 Campagna Oracolo (`camp`): fatta sui lavori `Lavoro` tipo campagna, senza i modelli Campagna e Lotto (da
  creare, spec 12). Verificato: 3 campagne.
- Fase 16 Archivio (`arch`): fatta. Unità evento estratto; registro, pagina, riga, tipo di documento; evento, data,
  persone, avvisi, corretto a mano. Verificato: 635 eventi in 0,46 s.
- Fase 18 Interesse (`interesse`): fatta. Unità pagina di interesse; eventi, punti, livello ★, motivo, a mano, nota.
  Verificato: 1 pagina (con dati di interesse nel registro). Pagine senza Interesse non compaiono.
- Fase 19 Statistiche (`stat`): fatta. Unità tipo di evento × anno; eventi per tipo e anno. Verificato: 47 gruppi in 0,32 s.

## Oracolo con Gemini (21/11 notte)
- Campagna a3c0b9ef (12 lotti, Battesimi 1738-1816, Gemini «Hydrogen 4»): allineata solo la prima pagina (100 %), le altre 11 al 37-60 %: righe unite (2,7× più lunghe), testo ripetuto, testo moderno inventato sulle righe illeggibili («World's 50 Best Restaurants», «sport@bresciaog…»). Riprovata con un messaggio di correzione: 76 % allineate ma ancora testo inventato.
- Cancellata la campagna e le sue 1.433 letture; backup in `media/backup_campagna_a3c0b9ef.json` (contiene anche la campagna).
- `filtro_oracolo.py`: filtro riga per riga in `importa_globale` (prima non c'era nessun controllo). Confronto con TUTTE le trascrizioni Kraken della riga (con il solo modello della campagna, Morti, il lotto buono passava al 18 %). Prova sul backup: lotto 1 97 % accettate, lotti 2-12 19-64 %, testo inventato scartato.
- Prompt nuovo («una chiave = una striscia», niente testo moderno, controlli con il codice) e contesto scelto per tipo di registro (parrocchiale / napoleonico): il vecchio contesto napoleonico faceva scrivere «Zeni» come arciprete nel 1747.
- Lotti a pezzi di pagina (`_spezza`, max 60 righe, fogli da 10 righe), una chat nuova per lotto. Campagna di prova cb155f84: 6 lotti (pag. 59 e 180, 43-55 righe ciascuno).
- Prova di addestramento (21/11): modello 88 «SaleMarasino-Battesimi-Gemini-prova1», partito dal 14, addestrato solo con le 213 righe Gemini delle pagine 59 e 180 (3 min, 28 epoche, convalida 57,6 → 64 %). Misura su 10 pagine mai viste (1739-1766), contando gli atti dell'indice di Autore A ritrovati con nome, cognome e padre: base 102, nuovo 76. Peggiora sulle pagine 1739-1744 (altra mano: 10→4, 11→5, 10→3), pari sulle pagine 1761-1766 (stessa mano della pagina 59). Troppi pochi dati e solo due mani: si è adattato alle due pagine. Prossima prova: un pezzo da circa 50 righe per ognuna di circa 20 pagine sparse in tutto il registro.
- Autopilota: era acceso senza modello predefinito e usava il modello più recente, cioè il modello di prova. Fissato il predefinito `SaleMarasino-Morti-Oracolo` (quello che usava prima). Ogni nuovo modello di prova lo farebbe di nuovo: da rendere esplicito nel codice.
- Registro fase 12 «Campagna Oracolo» (`/goocr/claude/fase/camp/`): ora elenca le campagne vere (cache di campagna.py) che toccano il registro scelto; clic sulla riga → pagina della campagna. Prima leggeva i `Lavoro` tipo campagna, senza collegamento.
- Autopilota (21/11): il modello si sceglie solo a mano in Impostazioni → «Autopilota» (tendina, `/goocr/claude/autopilota.json`). Niente più ripiego sull'ultimo modello addestrato né promozione automatica: se un modello dell'autopilota va meglio, lo scrive nello storico. Il worker low-priority (che esegue il passo ogni 10 minuti) prende il codice nuovo solo al prossimo riavvio.
- Interfaccia (21/11): nei registri di fase la zona INPUT ha il colore del gruppo della fase (come il menù laterale); PARAMETRI ora grigio (prima viola, uguale ad Addestramento). Ogni fase ha un sotto-menù nella barra nera in alto (`fase.sottomenu`, chiamato da `ui.guscio`): «Registro» per primo, poi le pagine operative (STRUMENTI) e la pagina diretta delle fasi di Consultazione. Vale anche per le pagine vecchie avvolte (campagne, attività).
- Autopilota: nella tendina c'è anche «Ultimo modello addestrato (latest)» (valore `__latest__`), il comportamento di prima.
- Registri di fase, correzione: il colore del gruppo della fase va su PARAMETRI; INPUT grigio, OUTPUT colore primario.
- Tabelle a ElTab (21/11): convertite tutte le tabelle a mano (campagna, views, tabella, addestra, editor, pagine, fase/pannello, archivio, lotto, vocabolario, caricamento, concorrenza, revisioni, stato/pannello eScriptorium). I moduli di impaginazione (creazione campagna, nuovo addestramento, passi del lotto, pannello GEDCOM, dati estratti in modifica) sono diventati griglie CSS. `ui.tabella` accetta colonne `h: True` (HTML in `k + '_h'`, testo in `k` per ordinare e filtrare). Restano a mano solo il menù utente (ui.py, impaginazione) e la legenda del logo (logo_dati.py: il passaggio del mouse sulle righe accende le zone del disegno). Provate 23 pagine dal server (tutte 200, JSON valido); la parte nel browser non è stata provata. Limite noto: nelle tabelle con campi modificabili (scheda evento) le righe nascoste da un filtro non vengono inviate al salvataggio.
- Browser locale: Playwright + Chromium in `~/.venvs/shot` (cookie di sessione Django dell'utente 1). Controllate 16 pagine: corretto l'errore JS di Impostazioni (la tabella «Fasi: dispositivo e tempi» non si disegnava). Nell'editor di eScriptorium resta un errore in `main.js` (`joinDocumentRoom`), codice di eScriptorium.
- Linguetta selezionata della barra: testo grigio (prima bianco su fondo chiaro).
## Stato 23/11 (sera)
- Campagna per periodo 60e2c917 (10 pagine, 10 zip) importata; modelli per periodo da SaleMarasino-v2 (pk 4): Periodo-Guerini-da-v2 (pk 91), Periodo-Brevoci-da-v2 (pk 92). Accuratezze di addestramento: 53% e 88,6% (dai log, a mano). Gli altri modelli restano a 0: nei log non ci sono più i dati.
- Correzione: l'accuratezza di addestramento ora viene salvata (apps/core/tasks.py, due righe). Nei container è applicata a mano; l'immagine va ricostruita quando serve (la build dura più di 25 minuti).
- Trascrizione Brevoci (76-154) fatta con pk 92; indicizzazione accodata nella coda low-priority, non ancora eseguita.
- Coda live: circa 9.700 lavori vecchi del modello 90 in attesa, non cancellati.
- Editor di pagina: menu di elParet, strumento di ritaglio (riquadro salvato per pagina), striscia al passaggio del mouse.
- Scheda Sfoglia: striscia al passaggio del mouse sulle righe.
- Import campagne: filtro di allineamento disattivato di default (interruttore nella pagina della campagna).
