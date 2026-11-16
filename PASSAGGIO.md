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
