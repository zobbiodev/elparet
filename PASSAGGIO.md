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

## Segmentazione in parallelo (17/11/2026, ore 03:18 locali) — attiva, da verificare
- `.env` (non tracciato da git, in `.gitignore`): `CELERY_MAIN_CONC=1` → `2`. Ricreato solo `goocr-celery-main-1`
  con `docker compose up -d celery-main`. Il worker `default` esegue segmentazione e trascrizione (le rotte non le
  assegnano a una coda diversa).
- Verifica subito dopo: due processi figli in trascrizione, memoria disponibile 4,8 GB, PSI memoria avg10 ~0,15.
- Da verificare: durante una segmentazione, picco per figlio (`storico.memoria_segmentazione`) e PSI. Per tornare
  indietro: `CELERY_MAIN_CONC=1` in `.env` e `docker compose up -d celery-main`.
