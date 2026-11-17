# Specifiche: redesign dell'interfaccia elParet per fasi

Per chi implementa (modello o persona). Ogni sezione è un lavoro indipendente con: scopo, file, regole, criteri di
accettazione. Leggere prima `PASSAGGIO.md` (decisioni prese) e la sezione 0 di `LAVORI.md` (contesto tecnico,
vincoli, comandi). Stile del codice: italiano, commenti che dicono il perché, nessuna modifica al codice di
eScriptorium (`apps/core`, `apps/reporting`…), tutto in `goocr_claude/`.

Regole generali, valide ovunque:
- Il browser non interroga mai il database per i riepiloghi: i numeri vengono dalla cache del cruscotto
  (`cruscotto.py`, calcolato ogni 2 minuti dal worker). Le tabelle di fase si caricano a richiesta.
- Tabelle sempre con `ElTab` (`ui.py`), mai HTML semplice. Una colonna che contiene HTML dichiara `html: fn(r)`.
- Mai caricare in memoria tabelle intere (`TaskReport` 800.000 righe, `LineTranscription` 570.000): `values_list`,
  `iterator(chunk_size=5000)`, aggregati nel database.
- Un commit per sezione completata, messaggio in italiano, verifica con il client di test Django (vedi
  `/tmp/test_fase2.py` come esempio: `Client().force_login(utente)` e `GET` delle URL).
- Dopo una modifica Python al web: `docker restart goocr-web-1` (40 s di indisponibilità: avvisare prima se il
  proprietario sta lavorando). Mai `docker compose ... -f`: `.env` contiene già i due file compose.

---

## A. Tabella a tre gruppi: INPUT · PARAMETRI · OUTPUT   `[x]` fatto il 17/11

**Com'è stato fatto** (riferimento per chi usa ElTab): opzione `gruppi:[{k,n,colore}]` e `g:'in'|'par'|'out'` sulle
colonne; prima riga di `thead` con classe `gr` (un `th` per gruppo contiguo, `colspan`), seconda riga quella normale
con `border-top` del colore del gruppo e `top` sticky pari all'altezza della prima; celle `td.g-<k>` tinte con
`color-mix` all'8 % (le celle fisse `.fz` restano opache, quelle della riga scelta `.sel` restano `--pc`); lo stile per
gruppo è un `<style id="eltab-g-<k>">` creato una volta per pagina. `fissa()` misura `thead tr:last-child` e salta
`tr.gr`. In `fase.py`: `GRUPPI_COLONNE` (colori), i fornitori restituiscono `colonne_parametri`, la legenda sopra la
tabella è diventata i tre nomi colorati accanto a «Una riga per …». Tabelle senza `gruppi`: invariate.

**Scopo.** Ogni registro di fase ha le colonne in tre gruppi con una sovra-intestazione colorata e le colonne
sotto tinte dello stesso colore. In mezzo, PARAMETRI: tutto ciò che va dall'input all'output (modello usato,
costanti, opzioni, formule, esiti intermedi, dispositivo, durata).

**File.** `goocr_claude/ui.py` (ElTab, funzione `ElTab(box,o)` e `this.disegna`), `goocr_claude/fase.py`
(`JS`, funzione `disegna`; CSS in `pagina`).

**Regole.**
1. ElTab accetta un'opzione nuova `gruppi: [{k:'in', n:'INPUT', colore:'#5f6368'}, {k:'par', n:'PARAMETRI',
   colore:'#8e44ad'}, {k:'out', n:'OUTPUT', colore:'var(--p)'}]` e ogni colonna può avere `g:'in'|'par'|'out'`.
   Se `gruppi` è presente, `thead` ha due righe: la prima con un `th` per gruppo (`colspan` = numero di colonne
   del gruppo, contigue), testo del gruppo, sfondo `colore`, testo bianco; la seconda riga è quella attuale.
   Le colonne fisse (`fisse`) e il calcolo delle posizioni sticky (`fissa()`) devono considerare la seconda riga
   (`thead tr:last-child`), non la prima.
2. Le celle `td` delle colonne di un gruppo hanno classe `g-<k>` e sfondo `color-mix(in srgb, <colore> 7%,
   transparent)`; l'intestazione di colonna ha `border-top: 3px solid <colore>`.
3. In `fase.py` i fornitori restituiscono `colonne_input`, `colonne_parametri`, `colonne_output` (la seconda
   nuova; può essere vuota). `disegna` in JS concatena i tre elenchi assegnando `g`. La legenda sopra la tabella
   (oggi «← INPUT | OUTPUT →») diventa a tre segmenti con gli stessi colori, oppure sparisce se la sovra-intestazione
   basta (scelta del proprietario: proporre con la sovra-intestazione e togliere la legenda).
4. Colori: INPUT grigio-blu neutro (`#5f6368`), PARAMETRI viola (`#8e44ad`, lo stesso dell'Addestramento nel
   flowchart), OUTPUT il primario di elParet (`var(--p)`). Dark mode: i colori con `color-mix` al 7-10 % reggono.

**Accettazione.** Pagina `/goocr/claude/fase/tra/` con tre sovra-intestazioni; scorrendo in orizzontale la prima
colonna resta fissa e non copre le altre; filtri e ordinamento di ElTab continuano a funzionare; una tabella senza
`gruppi` (tutte le altre pagine) è identica a prima.

---

## B. Trascrizione (fase 9): l'input è la striscia, non la pagina   `[x]` fatto il 17/11

**Com'è stato fatto**: `LIVELLI['tra'] = [('riga','Riga'),('pagina','Pagina')]` (select «Livello», ricordato in
`localStorage` `elp_fase_liv_tra` e nell'URL `livello=`); `_righe_tra(user, docs, opz)` smista a `_righe_tra_riga(docs,
limite)` o `_righe_tra_pagina(docs)`. Livello riga: `LineTranscription` in `values_list` ordinata (registro, pagina,
riga, modello), `[:limite+1]` per sapere se ci sono altre righe (`altre: true`, pulsante «Tutte» → `limite=0`);
colonna «Corretta a mano» da un `set` delle `line_id` con trascrizione `Manuale - …`; «Baseline px» calcolata dai punti
della baseline. Il fornitore dice `hover:'riga'|'pagina'` e `immagine:'striscia'|'anteprima'`: il JS usa
`/archivio/riga/<riga>.png` o `/anteprima/<parte>.jpg` per la colonna immagine (spenta di default), per il passaggio
del mouse e per il pannello di dettaglio, che a livello riga mostra il testo di tutti i modelli per quella riga.
Misure (Sale Marasino Battesimi, 236 pagine): 5.000 righe in 2,0 s; tutte le 144.270 in 10 s; livello pagina 5,7 s.
Non fatto: «versione del modello» (`OcrModel` non ha un campo versione utile). Colonna «Disp.»: `GPU`/`CPU` è il
dispositivo reale (messaggio «tra eseguita su …», dal 17/11); `GPU?` è il vecchio tag della sola scelta.

**Scopo.** L'unità della trascrizione è la riga: il modello riceve la striscia dell'immagine di una riga e produce
il testo. Il registro deve mostrarlo riga per riga; la vista per pagina resta come riepilogo.

**File.** `goocr_claude/fase.py` (`_righe_tra`, `_conteggi_tra`, `JS`), endpoint striscia già esistente
`/archivio/riga/<line_pk>.png` (`pagine.riga_immagine`, in cache per riga).

**Regole.**
1. Interruttore «Livello: riga | pagina» sopra la tabella (default **riga**), ricordato nel browser
   (`localStorage`), nell'URL come `livello=riga|pagina`.
2. Livello riga: una riga della tabella per (riga eScriptorium, trascrizione). Colonne:
   - INPUT: registro, pagina, n. riga (ordine nella pagina), striscia (colonna con `html`, immagine
     `/archivio/riga/<pk>.png` alta 28 px, visibile solo con la casella «strisce in tabella», spenta di default;
     al passaggio del mouse sulla riga la striscia compare ingrandita accanto al cursore, come oggi l'anteprima
     della pagina), lunghezza della baseline in px (se disponibile da `Line.baseline`).
   - PARAMETRI: modello (nome della trascrizione senza `kraken:`), origine (modello / a mano / Oracolo /
     addestramento), dispositivo GPU/CPU e durata del lavoro della pagina (dal `TaskReport` della pagina: sono
     parametri della pagina, ripetuti sulle righe), versione del modello se presente in `OcrModel.version`.
   - OUTPUT: testo (`LineTranscription.content`, intero, troncato a 120 con titolo completo), confidenza %
     (`avg_confidence`), vuota (sì/no), corretta a mano (esiste una trascrizione `Manuale - …` per la stessa riga),
     quando (`LineTranscription.updated_at` se esiste, altrimenti `done_at` del lavoro).
3. Livello pagina: la tabella attuale (una riga per pagina e modello), con le stesse tre sovra-intestazioni:
   INPUT registro, pagina, righe segmentate; PARAMETRI modello, origine, dispositivo, durata; OUTPUT esito,
   righe, vuote, confidenza media, estratto, quando, messaggio.
4. Limite: a livello riga un registro da 100 pagine × 60 righe × 6 modelli = 36.000 righe. Il fornitore
   accetta `limite` (default 5.000) e restituisce `altre: true` se tronca; la pagina mostra «prime 5.000 righe:
   restringi con i filtri o scegli livello pagina» e un pulsante «Tutte» che richiama con `limite=0`.
   Query: `LineTranscription.filter(line__document_part__document__in=docs).values_list(...)` con `iterator`;
   l'ordine è (registro, pagina, riga, modello).
5. Clic su una riga: pannello con la striscia grande, il testo di tutti i modelli per quella riga (confronto),
   link «Pagina elParet» e «Editor eScriptorium».
6. `_conteggi_tra` resta per pagina (fatte/totali) nell'elenco dei registri.

**Accettazione.** Sale, Morti 1812, livello riga: righe = Σ(righe per pagina × trascrizioni); hover mostra la
striscia; filtro per modello in ElTab isola un modello; livello pagina identico alla tabella attuale ma a tre gruppi.

---

## C. Registri delle altre 19 fasi (stesso schema di B e A)

**La ricetta, fase per fase** (la fase 9 in `fase.py` è il modello da copiare; non serve toccare `pagina`, `JS`,
`righe_json` o `ui.py`: la pagina `/goocr/claude/fase/<chiave>/` esiste già per tutte le 20 chiavi e mostra «registro
da costruire» finché manca il fornitore):

1. **Fornitore** `FORNITORI[chiave] = _righe_<chiave>` con firma `(user, docs, opz)`; `docs` è il queryset dei
   `Document` scelti (uno, un comune, o tutti), `opz = {'livello': str, 'limite': int}` (0 = senza limite).
   Restituisce un dict:
   ```python
   {'colonne_input': [...], 'colonne_parametri': [...], 'colonne_output': [...],   # [{'k','n','cls'?,'tipo'?}]
    'righe': [...],                 # dict per riga: 'id' unico, 'parte' (DocumentPart pk) e 'documento' se c'è una pagina
    'altre': bool,                  # True se troncato a `limite`
    'hover': 'pagina'|'riga',       # cosa mostrare al passaggio del mouse (serve 'parte' o 'riga' nelle righe)
    'immagine': 'anteprima'|'striscia'}
   ```
   Colonne: `cls` come in ElTab (`num`, `b`, `wr` a capo, `muted`), `tipo:'data'` per ordinare date `gg/mm`.
   Ogni riga deve avere tutte le chiavi delle colonne (stringa vuota se manca il dato). Il pannello di dettaglio
   mostra da solo tutti i campi non vuoti e i link «Pagina elParet» / «Editor eScriptorium» se c'è `parte`.
2. **Conteggi** `CONTEGGI[chiave] = _conteggi_<chiave>(docs)` → `{document_id: (fatte, totali)}`, una sola query
   aggregata (`values('document_id').annotate(...)`, `Exists` per il «fatto»), come `_conteggi_tra`. Sono messi in
   cache 60 s da `registri_json`. Per le fasi senza pagina (scarico, addestramento, esporta…) restituire `{}`.
3. **Livelli** (facoltativo): `LIVELLI[chiave] = [('a','A'), ('b','B')]`, il primo è il predefinito; il fornitore
   legge `opz['livello']`.
4. **Limite**: ogni fornitore con righe potenzialmente oltre 10.000 applica `limite` come `_righe_tra_riga`
   (`qs[:limite+1]`, `altre = len > limite`). Mai `list()` di un queryset senza limite né `iterator()`.
5. **Parametri**: tutto ciò che sta tra input e output: modello, opzioni, dispositivo, durata, run. Le funzioni
   comuni sono già in `fase.py`: `_lavori(docs, metodo)` (ultimo `TaskReport` per pagina e modello),
   `_parametri_lavoro(lav)` (durata, dispositivo, quando), `_nome_modello(nome)`, `_dispositivo(messaggi)`.
6. **Verifica** con il client di test (copiare e adattare
   `strumenti/test_fase.py`: `Client().force_login(superuser)`, GET della pagina, di
   `registri.json?comune=` e di `righe.json?comune=&registro=&livello=&limite=`; stampare `secondi` e un esempio di
   riga). Soglia: 5.000 righe sotto 3 s; un registro intero a livello pagina sotto 6 s. Poi `docker restart
   goocr-web-1` (o `docker kill -s HUP` se la voce F è stata applicata) e controllo visivo del proprietario.
7. **Commit** per fase: `elParet: registro della fase <n> <titolo>` con una riga in `PASSAGGIO.md`.

Dove il dato non esiste ancora, si crea il modello indicato (migrazione a mano in `goocr_claude/migrations/`,
numerata dopo l'ultima). Sorgenti:
`TaskReport` (per `method`, `document`, `document_part`, `ocr_model`, stati 0-4, `messages`), `StatoPagina`
(`segmentata_il`, `pulita_il`, `trascritta_il`, `indicizzata_il`), `PaginaAuto`, `Ritaglio`, `Lavoro`
(storico), `RunIndice`, `Evento`/`Fonte`/`Persona`, `Interesse`, `InteresseEvento`, `OcrModel`.

| n | chiave | unità (riga) | INPUT | PARAMETRI | OUTPUT | sorgente / note |
|---|---|---|---|---|---|---|
| 1 | scarico | pacchetto zip | link Antenati, comune, anno, tipo | utente, data richiesta | file zip (nome, MB), pagine, esito, messaggio | `caricamento.py` (`_righe`, log della cartella utente); se manca un modello, creare `Scarico` (link, comune, anno, tipo, file, pagine, esito, inizio, fine) e scriverlo in `_avvia_scarica` |
| 2 | carico | documento importato | zip o cartella, n. file | utente, progetto di destinazione | registro eScriptorium (link), pagine create, durata, esito | `TaskReport method=core.tasks.document_import` + `Lavoro tipo=lotto`; conteggi: pagine create / file nel pacchetto |
| 3 | conv | pagina | file originale: nome, formato, MB (`DocumentPart.original_filename`, `image_file_size`) | opzioni di conversione (fisse: formato di uscita) | immagine (dimensioni px), miniatura (esiste?), durata, esito | `TaskReport method in (convert, lossless_compression, generate_part_thumbnails)` per `document_part` |
| 4 | class | pagina | anteprima (hover), pagina | regole di `categorie.py` (nome del file, posizione nel registro) | tipo di pagina (`PaginaAuto.tipo`), corretto a mano?, aggiornato | `PaginaAuto`; conteggi: pagine classificate / totali |
| 5 | rete | segmentazione | anteprima (hover), pagina, dimensioni immagine | modello di segmentazione (`ocr_model`), dispositivo, `steps`, `override` | n. regioni, n. baseline, tempo rete (s), esito, messaggio | `TaskReport method=core.tasks.segment` + misure di `fasi_segmentazione.py` (`_salva_profilo`: verificare dove scrive, oggi in cache; se non persistite, salvarle in `Lavoro.messaggio` o in un modello `MisuraSegmentazione(part, task_id, rete_s, vett_s, regioni, baseline, linee)`) |
| 6 | vett | segmentazione | baseline (n.) della pagina | parametri di vettorizzazione (fissi in kraken), dispositivo | n. linee (`Line` per pagina), n. poligoni (linee con `mask`), tempo vettorizzazione, esito | come 5; la riga è la stessa segmentazione vista dall'altro lato |
| 7 | pul | pulizia | linee prima (n.), pagina | opzioni del comune (`OpzioniProgetto.ritagli/strisce`), firma opzioni (`StatoPagina.pulita_con`) | linee tolte, linee dopo, strisce/ritagli applicati (`Ritaglio`), quando (`pulita_il`), esito | `TaskReport method=goocr_claude.pulizia`, `StatoPagina`, `Ritaglio` |
| 8 | ctrl | pagina (controllo umano) | anteprima **con le linee disegnate** (nuovo endpoint `/anteprima/<pk>.jpg?linee=1`, in cache; disegna `Line.baseline` sulla miniatura) | linee (n.), modello di segmentazione usato | esito umano (ok / risegmenta / nota), chi, quando | nuovo modello `ControlloPagina(parte OneToOne, esito, nota, utente, aggiornato)`; pulsanti nella riga; «risegmenta» accoda `segment` con `accodamento.accoda(..., 'live')` |
| 9 | tra | riga (o pagina) | vedi B | vedi B | vedi B | **fatto** (A e B applicate il 17/11): è il modello da copiare |
| 10 | ind | pagina | testo della pagina (n. righe, estratto), tipo di pagina | regole: `morti.py` / `battesimi.py` / `tabella.py` (nome), run (`RunIndice`) | eventi estratti (n.), avvisi (n. e primi), eventi corretti a mano, quando (`indicizzata_il`), esito | `TaskReport method=goocr_claude.indicizza`, `Evento` per `fonte.parte`, `RunIndice` per documento |
| 11 | corr | correzione | riga: striscia (hover), lettura automatica (testo e confidenza) | modello della lettura corretta, chi | testo corretto, differenza (diff breve), quando | `LineTranscription` con `transcription.name` che inizia con `Manuale - ` accoppiata alla lettura automatica della stessa riga; `Evento.corretto_a_mano` per gli atti |
| 12 | camp | lotto | pagine scelte (n., quali), criterio (incerte: confidenza < soglia) | soglia, modello di riferimento, dimensione del lotto | pacchetto (file, MB), stato (preparato / inviato / risposto), quando | `campagna.py` (oggi in cache: persistere in un modello `Campagna(cid, creata, criterio, soglia)` e `Lotto(campagna, n, pagine, file, stato)`) |
| 13 | orac | risposta | pacchetto / lotto, pagine | modello Oracolo (nome), chi ha incollato | righe lette (n.), applicate (n.), errori, quando | trascrizione `Claude` per pagina + `Lotto.stato`; conteggi: pagine con lettura Oracolo / totali |
| 14 | addes | run di addestramento | righe di addestramento (n., da quali registri: trascrizione `elParet addestramento`), modello di partenza | epoche, dispositivo, parametri kraken | modello prodotto (`OcrModel`), epoche fatte, precisione migliore, durata, esito | `TaskReport` train/segtrain + `Lavoro tipo=addestramento` + `OcrModel.training_accuracy/epoch` (vedi `stato._addestramenti`) |
| 15 | modelli | registro | registro, pagine di prova (3) | modelli provati (elenco) | precisione per modello sulle 3 pagine, modello scelto, chi, quando | nuovo modello `ModelloRegistro(documento OneToOne, modello FK OcrModel, prove JSON, scelto_il, utente)`; `priorita.modello_buono()` e `coerenza` devono usare il modello scelto se esiste |
| 16 | arch | evento | fonte (registro, pagina, riga) | regole di estrazione, run | evento (tipo, data, persone), avvisi, corretto a mano | pagina Archivio esistente (`pagine.archivio`): aggiungere solo le sovra-intestazioni a tre gruppi |
| 17 | albero | persona GEDCOM | persona GEDCOM (id, nome, date) | regole di confronto (`interesse.py`) | eventi collegati (n.), livello, pagine | `InteresseEvento` + GEDCOM caricato; pagina esistente `genealogia.py`: aggiungere il registro tabellare |
| 18 | interesse | pagina | eventi della pagina, persone dell'albero vicine | punti, soglie | livello ★, motivo, segnata a mano, nota | `Interesse`, pagina esistente `interesse.py` |
| 19 | stat | comune | archivio | periodo | conteggi per tipo e anno | pagina esistente `statistiche.py`; registro = la tabella dei conteggi |
| 20 | esporta | esportazione | selezione (comune/registro/filtro) | formato (CSV, Excel, GEDCOM), colonne | file (nome, MB, righe), quando, chi | nuovo modello `Esportazione(utente, formato, selezione JSON, file, righe, creata)`; i CSV di `tabella.py` e l'Excel di `archivio.excel` registrano una riga |

Ordine consigliato: 10, 7, 5-6, 11, 14, 4, 3, 2, 1, 13, 12, 16-19 (solo sovra-intestazioni), poi le nuove 8, 15, 20.
Per ogni fase: fornitore + conteggi + voce `SCHEDE` in `ui.py` che punta a `/goocr/claude/fase/<chiave>/` + verifica
con il client di test + commit.

---

## D. Menù a 20 voci e flowchart

**File.** `goocr_claude/ui.py` (`SCHEDE`, `GRUPPI_MENU`, `NUM_MENU`, `COLORE_MENU`), `goocr_claude/flowchart.py`
(`FLUSSO`, `MENU_FASE`, `LANES`, `FASE_LANE`, `MACRO`, `EDGES`, `PAGINA_DIRETTA`), `goocr_claude/fase.py`
(`FASI` è la fonte unica: menù e flowchart la importano, non duplicano l'elenco).

**Regole.**
1. `fase.FASI` diventa l'unica definizione: `flowchart.FLUSSO = [f[1] for f in FASI]`, `MACRO` derivato dai
   gruppi, `MENU_FASE` identità. `NUM_MENU` = numero della fase. Le chiavi nuove: `class`, `ctrl`, `modelli`,
   `esporta`; rinominare `upload`→`carico` e `campagne`→`camp` in `SCHEDE` o mappare.
2. Menù: cinque gruppi come oggi (Panoramica 0 Flowchart; Caricamento 1-4 + Comuni non numerata; Elaborazione
   5-10; Addestramento 11-15; Consultazione 16-20) più **Controllo** non numerato: Lavori in corso (cruscotto),
   Errori (nuova pagina: `cruscotto['errori']` in ElTab con «Riprova» via `accodamento.accoda`), Manutenzione
   (nuova: orfani, pulizia report, stato dei mount, backup: solo lettura + pulsanti che accodano task esistenti),
   Prestazioni (`tempi.py`), Impostazioni.
3. Ogni voce numerata apre `/goocr/claude/fase/<chiave>/`; le fasi di Consultazione aprono la loro pagina
   esistente (`PAGINA_DIRETTA`) finché non hanno il registro, poi la pagina esistente ingloba il registro.
4. Flowchart: corsie e frecce aggiornate: `scarico→carico→conv→class→rete→vett→pul→ctrl→tra→ind→arch`;
   `ctrl→rete` tratteggiata (risegmenta); `tra→corr` tratteggiata, `corr→ind` piena (già vera nel codice),
   `tra→camp→orac→addes`, `corr→addes`, `addes→modelli→tra`; `arch→albero`, `arch→interesse`, `arch→stat`,
   `arch→esporta`, `albero→esporta`. Corsie: Antenati, Genealogista, CPU, GPU, Oracolo, Archivio, Discendente
   (come oggi; `class`, `conv` su CPU; `ctrl`, `modelli`, `esporta` su Genealogista).
5. Il numero nel menù e nel flowchart è lo stesso ed è l'unico identificatore visibile all'utente: usarlo anche
   nei titoli delle pagine (`<title>9 Trascrizione`), come già fa `fase.pagina`.

**Accettazione.** Men ù e flowchart mostrano 20 numeri coerenti; ogni voce apre una pagina che risponde 200 (anche se
«registro da costruire»); `/lavori/vecchia/` resta raggiungibile finché il proprietario non la toglie.

---

## E. Guscio elParet sulle pagine eScriptorium

**Scopo.** Le pagine di eScriptorium (editor `/document/<d>/part/<p>/edit/`, `/projects/`, `/documents/`,
`/models/`, import/export, `/profile/`) appaiono dentro barra, menù e stile elParet, senza toccare eScriptorium.

**File.** `goocr_claude/stato.py` (`PannelloMiddleware`: oggi aggiunge il pannello in fondo a ogni HTML),
`goocr_claude/ui.py` (`guscio`, `_laterale`, `_scopa` che limita il CSS a `#elp`), `override/settings.py`
(`MIDDLEWARE`).

**Regole.**
1. Il middleware, per le risposte HTML di eScriptorium (non già elParet: riconoscere `id="elp"` nel corpo),
   inietta dopo `<body>` la barra `appbar` e il menù laterale di `_laterale(scheda)` e avvolge il contenuto
   originale in `<div class="main guscio-main">`; CSS tramite `_scopa` così lo stile eScriptorium (Bootstrap)
   non viene toccato. La `scheda` evidenziata: `/document/*/part/*/edit/` → `tra` (o `ctrl` se si arriva dal
   controllo: parametro `?da=ctrl`), `/projects/`, `/documents/` → `documenti`, `/models/` → `modelli`.
2. L'editor di eScriptorium usa tutta l'altezza: il guscio deve lasciare `height:100vh` al contenuto e il menù
   deve potersi comprimere (già `elp_side` in localStorage).
3. Niente iframe: l'iniezione è sul HTML servito. Le pagine `/admin/` restano fuori.
4. Un parametro `?nudo=1` mostra la pagina eScriptorium senza guscio (per debug).

**Accettazione.** Aprendo l'editor dal pannello di una riga di fase, barra e menù elParet sono presenti, l'editor
funziona (segmentazione e trascrizione modificabili), nessun errore in console; `/login/` resta eScriptorium.

---

## F. Web irraggiungibile per qualche secondo (502 sporadici)   `[x]` fatto il 17/11

**Com'è stato fatto e come si fa un deploy senza 502** (`docker-compose.yml`, servizio `web`): `UWSGI_MASTER=1`,
`UWSGI_PROCESSES=2`, `UWSGI_LAZY_APPS=1`, `UWSGI_TOUCH_CHAIN_RELOAD=/usr/src/app/apps/goocr_claude/.ricarica`.
- **Codice Python modificato** (tutto `goocr_claude/`, montato nel container): `touch goocr_claude/.ricarica` dal
  repo. uWSGI ricarica un processo alla volta («chain reload»), l'altro continua a servire. Misurato: 120 richieste
  ogni 0,5 s durante il reload, 120 risposte 200, tempo massimo 0,85 s. Il reload completo dura ~15 s per processo.
- **`HUP` al master** (`docker kill -s HUP goocr-web-1`): riavvia tutti i figli insieme: 1 risposta 502 e picchi di
  13 s. Non usarlo.
- **`docker restart` o `docker compose up -d web`** (modifiche a `docker-compose.yml`, `.env`, `settings.py`,
  immagine): 50-60 s di 502, inevitabili: il container viene ricreato. Da fare quando nessuno lavora.
- Modifiche ai worker celery (`tasks.py`, patch kraken): riavvio del worker interessato, il web non c'entra.
- Costo: due processi da ~950 MB di RSS invece di uno (misurato subito dopo l'avvio).
- La vecchia analisi (sotto) resta per il contesto.

**Causa.** Il processo uWSGI è uno solo (`uwsgi.ini` nell'immagine: nessun `processes`). Ogni riciclo
(`UWSGI_MAX_REQUESTS=300`, `UWSGI_RELOAD_ON_RSS=1500`, introdotti il 16/11 per contenere la memoria) e ogni
`docker restart goocr-web-1` lasciano nginx senza backend per 3-50 s: nginx risponde 502. Stanotte i riavvii
sono stati cinque, per modifiche Python.

**Correzione** (`docker-compose.yml`, servizio `web`, environment):
```
- UWSGI_MASTER=1
- UWSGI_PROCESSES=2
- UWSGI_LAZY_APPS=1
- UWSGI_THREADS=2
```
Con il master e due processi il riciclo avviene un processo alla volta (`lazy-apps` carica Django nel figlio, non nel
master, quindi il figlio nuovo parte mentre l'altro serve). Costo: circa +600 MB di RSS a regime (due heap). Se la
memoria non lo permette, alternativa: `UWSGI_MAX_REQUESTS=2000` e `UWSGI_RELOAD_ON_RSS=2500` (ricicli rari) e
accettare 3 s di 502 ogni ora circa. Per i riavvii manuali: `docker compose up -d web` ricrea il container; con
`UWSGI_TOUCH_RELOAD`/`SIGHUP` al master (`docker kill -s HUP goocr-web-1`) si ricarica il codice senza fermare il
container: con master+2 processi è un reload graceful, 0 secondi di 502.

**Accettazione.** `docker logs goocr-web-1` mostra `spawned uWSGI worker 1` e `2`; `docker kill -s HUP
goocr-web-1` ricarica senza 502 (verificare con `curl` in loop ogni 0,5 s durante il reload); memoria
disponibile dopo un'ora sopra 3 GB.

---

## G. Cose da non dimenticare

- `screenshot`: non esiste un browser nella sessione del modello; il proprietario verifica l'aspetto e incolla
  screenshot. Non creare viste di accesso con token o simili (rifiutate, giustamente).
- La pagina vecchia dei lavori è su `/lavori/vecchia/` (`pagine.lavori`): da togliere quando il cruscotto è
  accettato, insieme a `attivita.py` quando tutte le fasi hanno il registro.
- `LAVORI.md` sezione 1 ha la checklist tecnica (voci D-K ancora aperte: cursore «Altri 500», archivio in cache,
  conteggi per comune in SQL, ritenzione di `TaskReport`, script in `strumenti/`, protezione dei mount).
- `PASSAGGIO.md`: aggiornare «Decisioni prese» e «Prossimi passi» a ogni sezione chiusa.

---

## H. Efficienza di segmentazione e trascrizione (misure del 16/11 e piano)

**Misure (mediane di 48 ore, `storico.confronto_dispositivi`).** Segmentazione su GPU 13,2 s a pagina = rete 0,9 s
(GPU) + vettorizzazione 7,3 s (CPU, kraken) + ~5 s di resto (apertura immagine, scrittura linee, ordinamento).
Trascrizione 8,2 s a pagina. **La trascrizione non usa mai la GPU**: `apps/core/models.py` `DocumentPart.transcribe`
crea `RecognitionInferenceConfig(accelerator='cpu', num_line_workers=0)`; la patch elParet (`fasi_segmentazione.py`)
corregge solo `SegmentationTaskModel.predict`; `nvidia-smi` durante 4 trascrizioni: 0 %, 0 MiB. L'etichetta
GPU/CPU nei lavori viene da `gpu.py` (scelta), non dall'esecuzione.

**Dove va il tempo della trascrizione** (per pagina da ~60 righe): `load_model` da disco a ogni pagina (0,5-2 s);
`predict` chiamato **una volta per riga** con una `Segmentation` di una riga (estrazione del poligono e dewarping
su CPU per riga, nessun batch anche se kraken 7 ha `batch_size` e `num_line_workers`); `LineTranscription.save()`
con `new_version()` per riga (60 scritture). Il passaggio dei risultati fra fasi (baseline e poligoni in Postgres)
è trascurabile: pochi KB. Il trasferimento GPU↔CPU in sé non è il problema.

**Lavori, in ordine di resa per sforzo.** Tutto in `goocr_claude/`, con monkeypatch come già fa
`fasi_segmentazione.installa()`; niente modifiche a eScriptorium né a kraken.
1. **Riconoscimento su GPU** (mezza giornata). Patch di `RecognitionTaskModel.predict` identica a quella della
   segmentazione: se `config.accelerator == 'cpu'` e `gpu.scegli('tra')` dà `cuda:N`, sostituire la config con
   `RecognitionInferenceConfig(accelerator='gpu', device=[N], **altri campi uguali)`. Verifica: `nvidia-smi` mostra
   il processo del worker live; mediana della trascrizione scende (atteso: la rete passa da ~3 s a <0,5 s per pagina).
2. **Cache dei modelli per processo** (mezza giornata). Patch di `RecognitionTaskModel.load_model` e
   `SegmentationTaskModel.load_model`: dizionario `{(path, mtime): modello}` per processo, massimo 3 voci (LRU),
   svuotato se la memoria disponibile scende sotto 1,5 GB. Con `--max-tasks-per-child=10` la cache vive 10 pagine.
   Verifica: nei log `load_models` compare una volta ogni 10 pagine, non a ogni pagina.
3. **Trascrizione a batch** (2-3 giorni). Sostituire `DocumentPart.transcribe` (assegnando il metodo sulla classe
   all'avvio) con una versione elParet: una sola `Segmentation` con tutte le righe della pagina; `predict` una volta
   con `batch_size=32`, `num_line_workers=2`, `no_legacy_polygons=True` (da provare: estrazione dei poligoni più
   rapida); poi scritture in blocco (`bulk_create` per le righe nuove, `bulk_update` per `content`, `graphs`,
   `avg_confidence`; `new_version()` solo se il testo cambia). Mantenere identici: `version_source`,
   `max_avg_confidence`, `transcription.avg_confidence`, `workflow_state`, `calculate_progress()`. Atteso: 8 s →
   2-3 s a pagina su GPU.
4. **Segmentazione: più pagine in parallelo, non più GPU.** La vettorizzazione (7,3 s) è un algoritmo CPU di
   kraken (scheletrizzazione e poligonizzazione con scikit-image/shapely) e non si porta sulla GPU senza riscriverlo:
   non vale la pena. La leva è la concorrenza del worker `default` (oggi 1 per memoria: fino a 6 GB per figlio).
   Prima misurare da dove vengono i 6 GB (`tracemalloc` o `/proc/<pid>/status` durante una segmentazione; sospetti:
   immagine a piena risoluzione in float64 e contesto CUDA), poi `OMP_NUM_THREADS=1` e `-c 2` o `-c 3` se la memoria
   regge (vedi `LAVORI.md` voce C, interruttore di memoria).
5. **Da non fare.** Pipeline «tutta su GPU» fra segmentazione e riconoscimento: le parti CPU (vettorizzazione,
   estrazione dei poligoni, dewarping) sono algoritmi, non trasferimenti; dopo 1-3 la GPU è già una frazione
   piccola del tempo. Il punto 3 riusa quello che kraken 7 offre già (batch e worker per riga).

**Esito del 16/11 (ore 16:30, Fable).** Fatti e committati i punti H.1 e H.2 in `fasi_segmentazione.installa()`:
patch di `RecognitionTaskModel.predict` e cache dei modelli (`load_model`) per processo. **Misura del punto 1,
riga per riga**: con la GPU la trascrizione è andata **peggio** (mediana 11,6 s contro 8,2; ritmo 9/min contro 19;
scheda al 14-56 % con tre processi): a batch 1 ogni riga paga trasferimento e lancio dei kernel più del calcolo
su CPU. Quindi la correzione GPU del riconoscimento si attiva **solo** con la scelta esplicita «gpu» per la fase
«tra» in Impostazioni (`gpu.modo('tra') == 'gpu'`); in «auto» la trascrizione resta su CPU. **La GPU per la
trascrizione ha senso solo dopo H.3 (batch)**: farlo per primo, poi rimettere «auto» sulla GPU e rimisurare.
Metrica da usare: **righe al secondo** (righe trascritte / durata del lavoro, da `LineTranscription` e
`TaskReport`), non secondi a pagina: i registri cambiano numero di righe per pagina (Sale ~2-10, Lumezzane ~60).
`storico.confronto_dispositivi` va esteso con questa metrica. Dopo il cambio (CPU + cache) la prima misura è
11,2 s mediana su 26 pagine di registri diversi da prima: non confrontabile; aspettare 24 ore di `confronto_dispositivi`.

**Fatto il 16/11 ore 17:10 (Fable): H.3 in forma minima, `goocr_claude/trascrizione.py`.** `DocumentPart.transcribe`
sostituito (da `fasi_segmentazione.installa()`, all'avvio del worker) con la stessa logica ma UNA `Segmentation` con
tutte le righe e UNA chiamata a `predict` (batch 1, zero worker: batch > 1 cambiava 8 testi su 42 e non era più
veloce su CPU). Fallback al metodo originale se i record non coincidono con le righe. Prova isolata su una pagina
da 42 righe: 36,6 s → 12,8 s, 42/42 testi uguali. In produzione (CPU, 3 processi): **righe al secondo da 2,9-3,1 a
4,6** a regime (i primi 5 minuti dopo il riavvio sono più lenti: carico dei modelli nei figli). Si spegne con
`ELPARET_TRASCRIZIONE_UNICA=0`. Prossimo passo per chi continua: rimisurare la GPU («gpu» esplicito per la fase
«tra») ora che la chiamata è unica, poi provare `batch_size` > 1 solo con GPU e confrontare i testi su 200 righe.
