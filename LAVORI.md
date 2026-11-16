# elParet: checklist dei lavori

Documento operativo per chi esegue i lavori (anche un modello automatico). Ogni voce ha: obiettivo, file, passi,
verifica, rischio. Spuntare `[x]` quando la verifica è passata. Le sezioni finali (flowchart, interfaccia,
prestazioni) sono analisi: diventano voci della checklist solo dopo che il proprietario le ha scelte.

Stato al 16 novembre 2026. Ultimo commit: `e8cbea3c` (branch `antenati`).

---

## 0. Contesto tecnico (leggere prima di toccare qualcosa)

**Stack.** eScriptorium 1.0 (Django 4.2, Celery 5, kraken 7) + app `goocr_claude/` (elParet). PostgreSQL in
`goocr-db-1`, Redis in `goocr-redis-1` (db 0 = code Celery, db 1 = cache Django), uWSGI in `goocr-web-1`,
nginx su `localhost:8080`. Macchina: WSL2, 12 GB RAM, GPU RTX 4050 6 GB.

**Code Celery e worker** (`docker-compose.yml` righe 80-131, valori in `.env`):

| coda | worker | `-c` | uso |
|---|---|---|---|
| `default` | celery-main | 1 (`CELERY_MAIN_CONC`) | segmentazione (pesante: fino a 6 GB per figlio) |
| `live` | celery-live | 2 (`CELERY_LIVE_CONC`) | trascrizione pagina per pagina |
| `low-priority` | celery-low-priority | 1 (`CELERY_LOW_CONC`) | pulizia, indicizzazione, tick periodici elParet |
| `gpu` | celery-gpu | 1 | addestramento, misura macchina |
| `intensive-inference` | celery-intensive-inference | 1 | inferenza pesante di eScriptorium |

Tick periodici (beat, `goocr_claude/apps.py` righe 18-23): `autopilota` 600 s, `sospesi` 300 s, `priorita` 300 s,
`indice` 300 s, `orfani` 1800 s (tutti su `low-priority` con `expires`), `macchina` 30 s su `gpu`.

**Montaggi.** Il codice elParet entra nei container come bind mount read-only
(`docker-compose.gpu.yml` righe 6-9): `./goocr_claude` → `/usr/src/app/apps/goocr_claude`,
`./override/settings.py` → `/usr/src/app/escriptorium/settings.py`. Le modifiche sull'host sono visibili subito nei
container; uWSGI e i worker vanno riavviati per ricaricare Python. Non si possono creare file dentro il container in
quei percorsi (read-only): le migrazioni si scrivono a mano sull'host.

**Regola compose.** `.env` contiene `COMPOSE_FILE=docker-compose.yml:docker-compose.gpu.yml`. Usare sempre
`docker compose up -d <servizio>` **senza `-f`**: con `-f docker-compose.yml` da solo i mount spariscono e il web
riparte come eScriptorium puro (successo il 16/11).

**Comandi utili.**
```bash
# shell Django nel container (stdin da file, mai interattiva)
docker cp script.py goocr-web-1:/tmp/script.py
docker exec goocr-web-1 sh -c 'cd /usr/src/app && python manage.py shell < /tmp/script.py'
# ricaricare il web dopo modifiche Python
docker restart goocr-web-1          # ~40 s; healthcheck python su /login/
# ricaricare un worker
docker restart goocr-celery-live-1
# lunghezza code
docker exec goocr-redis-1 redis-cli -n 0 llen live
docker exec goocr-redis-1 redis-cli -n 0 llen default
# memoria
free -m; docker stats --no-stream
```

**Vincoli vincolanti.**
1. Mai caricare in memoria Python l'intero `TaskReport` (765.000 righe) o tutte le `LineTranscription`: uno script
   di prova è arrivato a 3,5 GB e ha messo in ginocchio la macchina. Usare `values_list`, `aggregate`, `count`,
   `exists`, `[:n]`.
2. Non riavviare, fermare o ricreare container senza chiederlo, salvo `docker restart goocr-web-1` dopo una modifica
   Python al web, che è l'operazione standard.
3. Non committare senza richiesta. Mai committare `diagnosi-v11-*.txt`.
4. Ogni run di indicizzazione scrive `RunIndice` (inizio e fine): non aggiungere percorsi che aggirano
   `indice.aggiorna`.
5. Durante un'indicizzazione completa i worker `celery-main` e `celery-live` restano fermi (memoria).
6. Tabelle in pagina: sempre `ElTab` (filtri e stile comuni), mai HTML semplice.

**Modello dati che conta.**
- `reporting.TaskReport`: una riga per pagina per task, creata al momento della pubblicazione del messaggio
  (`apps/reporting/tasks.py`, segnale `before_task_publish`), con `task_id`, `method`, `workflow_state`
  (0 coda, 1 in corso, 2 errore, 3 fatto, 4 annullato), `queued_at`, `started_at`, `done_at`, `document_part`,
  `user`. Nessun indice oltre alle FK. 765.000 righe, di cui circa 31.000 in stato 0.
- `goocr_claude.models.RunIndice`: marcatore di inizio/fine di ogni indicizzazione per documento.
- `goocr_claude.accodamento`: chiave in cache `elparet:coda:<task>:<pagine>:<model>:<transcription>:<steps>`,
  messa da `accoda()`, tolta al `task_prerun` (`apps.py` riga 31). `chiudi_orfani()` annulla i `TaskReport` in stato 0
  da oltre 30 minuti senza messaggio in Redis.

**Fatti verificati che guidano le scelte.**
- `celery_app.control.revoke(id)` con broker Redis **non toglie il messaggio dalla coda**: i worker lo scartano
  quando lo pescano, e senza `--statedb` al riavvio lo dimenticano e lo eseguono. `priorita.riordina`
  (`priorita.py` riga 103) lo usa: è una sorgente di lavoro doppio.
- Il "lotto" di `stato._stato` parte dal più vecchio lavoro ancora attivo (`queued_at` minimo): con 30.000 lavori in
  coda il lotto abbraccia 40 ore e 734.000 lavori finiti. Il "96 %" del piè di pagina è su quella base.
- uWSGI: 1 processo, 4 thread (`UWSGI_THREADS` in `docker-compose.yml`), RSS circa 1,5 GB, nessun riciclo.

---

## 1. Checklist lavori

### A. Indici su `reporting_taskreport`   `[x]` fatto 16/11 (migrazione 0011)
**Obiettivo.** Conteggi e filtri del piè di pagina, pagina Lavori, `priorita.accoda`, `chiudi_orfani` da scansione
completa a lettura di indice.
**File.** nuovo `goocr_claude/migrations/0011_indici_taskreport.py` (la tabella è di `reporting`: non si tocca
`reporting`, si usa `RunSQL` da `goocr_claude`).
**Passi.**
1. Migrazione con `atomic = False` e `CREATE INDEX CONCURRENTLY IF NOT EXISTS`:
   - `tr_user_state_queued ON reporting_taskreport (user_id, workflow_state, queued_at)`
   - `tr_task_id ON reporting_taskreport (task_id)`
   - `tr_attivi ON reporting_taskreport (workflow_state, method, document_part_id) WHERE workflow_state IN (0, 1)`
   - `tr_method_done ON reporting_taskreport (method, workflow_state, done_at DESC)`
   `reverse_sql` con i `DROP INDEX IF EXISTS`.
2. `dependencies = [('goocr_claude', '0010_run_indice'), ('reporting', <ultima migrazione: leggerla con
   docker exec goocr-web-1 ls apps/reporting/migrations>)]`.
3. Applicare con i worker fermi se possibile (chiedere): `docker exec goocr-web-1 sh -c 'cd /usr/src/app && python
   manage.py migrate goocr_claude'`.
4. Dopo: `VACUUM ANALYZE reporting_taskreport` (180.000 righe aggiornate il 15/11 hanno lasciato tuple morte):
   `docker exec goocr-db-1 psql -U <utente da variables.env> -d <db> -c 'VACUUM ANALYZE reporting_taskreport'`.
**Verifica.** `EXPLAIN` di `SELECT workflow_state, count(*) FROM reporting_taskreport WHERE user_id=<pk> AND
queued_at >= now()-interval '2 days' GROUP BY 1` usa `tr_user_state_queued`. `stato.json?n=1` a cache fredda sotto
200 ms nei log di `goocr-web-1` (`generated ... in N msecs`).
**Rischio.** Basso. `CONCURRENTLY` non blocca; se fallisce lascia un indice `INVALID` da droppare a mano.

### B. Un solo punto di accodamento, fine del `revoke`   `[ ]`
**Obiettivo.** Nessun lavoro duplicato, anche dopo riavvio dei worker.
**File.** `goocr_claude/accodamento.py`, `apps.py`, `priorita.py`, `autopilota.py` (righe 174, 264),
`addestra.py` (284), `pagine.py` (812).
**Passi.**
1. Sostituire ogni `transcribe.si(...).apply_async(...)` con `accoda(transcribe.si(...), '<coda>')`. Le code: `live`
   per trascrizioni pagina per pagina; i tre `apply_async()` senza coda vanno su `default` come oggi
   (`accoda(firma, 'default')`), per non cambiare comportamento in questo passo.
2. In `priorita.riordina`: togliere `celery_app.control.revoke(tid)` (riga 103). Tenere
   `TaskReport.filter(task_id=tid, workflow_state=0).update(workflow_state=4)`.
3. In `apps.py`, dentro `_inizia` (task_prerun), aggiungere: se `task.name == 'core.tasks.transcribe'` e **tutti** i
   `TaskReport` con quel `task_id` sono in stato 4, sollevare `celery.exceptions.Ignore()` dopo aver scritto
   `messages='goocr: sostituito da un lavoro con priorità'`. Attenzione: `Ignore` va sollevato dal prerun solo se
   Celery lo propaga; in caso contrario mettere il controllo all'inizio del task con un wrapper. Provare prima su
   **una** pagina.
4. `accodamento.libera` è già chiamato al prerun: con il passo 1 copre tutti i chiamanti.
**Verifica.** Script sola lettura: per la coda `live`, contare gli `headers.id` duplicati e i `kwargs.instance_pks`
duplicati (vedi `/tmp/conta_doppi.py` se ancora presente; altrimenti riscriverlo con `lrange` e `json.loads`,
mai `lpop`). Deve restare 0 per 15 minuti con `priorita.riordina` attivo (serve un comune con priorità alta).
**Rischio.** Medio: l'`Ignore` nel prerun. Se un report resta in stato 1 dopo l'`Ignore`, aggiungere la chiusura
esplicita (`workflow_state=4, done_at=now`).

### C. Worker: riciclo dei figli e interruttore di memoria   `[ ]`
**Obiettivo.** Niente più blocchi della macchina; più trascrizioni al minuto quando c'è memoria.
**File.** `docker-compose.yml` (righe 87, 95), `goocr_claude/tasks.py` (`misura_macchina`), `.env`.
**Passi.**
1. `celery-main`: `--max-tasks-per-child=3` (oggi 10). `celery-live`: lasciare 10.
2. `.env`: `CELERY_LIVE_CONC=3` solo dopo A e B, e solo se `free -m` mostra "available" sopra 4 GB con la
   segmentazione in corso.
3. In `misura_macchina` (ogni 30 s, worker gpu): se `available < 1500 MB` → `celery_app.control.pool_shrink(1,
   destination=['celery@<hostname live>'])`; se `available > 3500 MB` per 3 misure di fila → `pool_grow(1)` fino a
   `CELERY_LIVE_CONC`. Scrivere in cache `elparet:macchina:conc_live` il valore corrente, da mostrare in Lavori.
   Nome del worker: `celery_app.control.inspect().ping()` una volta, poi in cache.
4. uWSGI: in `docker-compose.yml` servizio `web`, aggiungere `UWSGI_MAX_REQUESTS=500` e
   `UWSGI_RELOAD_ON_RSS=1200` (riciclo del worker se supera 1,2 GB). Ricreare il web con
   `docker compose up -d web` (senza `-f`).
**Verifica.** Campionare 10 minuti `free -m` ogni 60 s + `llen live`: "available" mai sotto 1,5 GB; `live` scende
più in fretta di 8-9 al minuto.
**Rischio.** Medio. `pool_grow` su prefork: il figlio nuovo ricarica il modello (~20 s). Non scendere sotto 1.

### D. Piè di pagina e pagina Lavori: lotto sensato e lista paginata   `[~]` fatto 16/11 tranne il cursore "Altri 500" (lotto = ultime 24 ore; elenco limitato a 500 in coda + in corso + errori + finiti 10 min)
**Obiettivo.** Numeri comprensibili; niente mezzo megabyte ogni 15 secondi per scheda aperta.
**File.** `goocr_claude/stato.py`, `pagine.py` (`lavori`, JS righe 1065-1078).
**Passi.**
1. Definizione di "lotto": lavori con `queued_at >= now - 24 h` oppure, se esiste, l'ultimo `task_group`. Applicarla
   sia in `_riepilogo_leggero` sia in `_stato`, in un'unica funzione `_base_lotto(tutti_lavori, ora)`.
2. `stato.json?n=N` accetta `da=<queued_at ISO>` e `stato=<0|1|2>`; restituisce al massimo 500 righe e `prossimo`
   (il `queued_at` dell'ultima). Ordinamento: in corso, poi errori, poi in coda.
3. JS della pagina Lavori: `N_LAVORI=500`, pulsante "Altri 500"; `lista()` ogni 30 s, `giro()` ogni 5 s,
   `macchina()` ogni 15 s.
4. Il piè di pagina (`ui.py` riga 196): `setInterval(badge, 30000)`; la cache server di 20 s resta.
**Verifica.** Log uWSGI: `stato.json?n=500` sotto 300 ms; nessun 499 da nginx in 10 minuti con due schede aperte.
**Rischio.** Basso. `ElTab` filtra lato client: i filtri agiscono sulla pagina caricata, da scrivere nell'avviso.

### E. Archivio: cache e limite di prima pagina   `[ ]`
**File.** `goocr_claude/pagine.py` (`archivio_dati` riga 255, `righe_archivio` 277), `indice.py` (`aggiorna`),
`pagine.py` dove si salvano le correzioni a mano (riga ~596).
**Passi.**
1. Chiave cache `elparet:archivio:<user>:<hash(q, interesse)>`, 120 s, contenuto = la risposta JSON.
2. Invalidazione: `cache.delete_pattern('elparet:archivio:<user>:*')` (django_redis) alla fine di
   `indice.aggiorna` e dopo ogni salvataggio manuale.
3. `LIMITE_ARCHIVIO` resta 100.000 per l'Excel; per la pagina, prima risposta con 2.000 righe e `altre: true`;
   la pagina mostra "Mostra tutte" che richiama con `tutte=1`.
**Verifica.** `archivio/dati.json` a cache calda sotto 50 ms; a fredda sotto 1 s con `q` vuoto.
**Rischio.** Basso.

### F. Conteggi per comune senza scansione delle righe   `[ ]`
**File.** `goocr_claude/editor.py` (`conteggi_comuni` riga 130), `lavori_comuni.py`.
**Passi.** Sostituire il ciclo su `LineTranscription` con una query aggregata:
```python
from django.db.models import Count, Exists, OuterRef, Q
lt = LineTranscription.objects.filter(line__document_part=OuterRef('pk')).exclude(content='')
qs = (DocumentPart.objects.filter(document__in=docs)
      .annotate(tr=Exists(lt.filter(Q(transcription__name='Claude') | Q(transcription__name__startswith='kraken:')
                                    | Q(transcription__name__startswith=PREFISSO))),
                co=Exists(lt.filter(transcription__name__startswith=PREFISSO)))
      .values('document__project_id')
      .annotate(segmentate=Count('pk', filter=Q(workflow_state__in=STATI_SEGMENTATE)),
                trascritte=Count('pk', filter=Q(tr=True)), corrette=Count('pk', filter=Q(co=True))))
```
Tenere la cache di 30 s. Serve un indice su `core_linetranscription (line_id, transcription_id)` se manca
(verificare con `\d core_linetranscription` in psql).
**Verifica.** Stessi numeri di prima per ogni comune (confronto su un run); tempo sotto 300 ms.
**Rischio.** Basso.

### G. Cache delle funzioni di stima   `[ ]`
**File.** `goocr_claude/tempi.py` (`tempi_stima`), `indice_auto.py` (`tempo_per_pagina`, `situazione`),
`priorita.py` (`modello_buono`).
**Passi.** `cache.get_or_set` con 60 s su `tempi_stima()`, 300 s su `tempo_per_pagina()` e `modello_buono()` (per
quest'ultimo mettere in cache il `pk`, non l'oggetto). Sono chiamate da ogni `stato.json` e da ogni tick.
**Verifica.** Nei log del worker low-priority il tick `priorita` dura meno di 2 s.
**Rischio.** Nullo.

### H. `priorita.accoda`: candidati con una query   `[ ]`
**File.** `goocr_claude/priorita.py` righe 43-49.
**Passi.** `fatte` e `in_coda` sono due `set` costruiti su tutte le righe: sostituire con
`DocumentPart.objects.filter(workflow_state__in=STATI_SEGMENTATE).exclude(Exists(lt_del_modello)).exclude(
Exists(TaskReport aperti per la pagina)).order_by('document_id','order').values_list('pk', flat=True)[:limite]`.
Richiede A per l'`Exists` su `TaskReport`.
**Verifica.** Stesso numero di pagine accodate di prima su un giro; durata del tick sotto 2 s.
**Rischio.** Basso.

### I. Manutenzione di `TaskReport`   `[ ]`
**File.** nuovo task in `goocr_claude/tasks.py` (`goocr_claude.pulizia_report`), `apps.py` (beat, 1 volta al giorno,
`low-priority`).
**Passi.** Cancellare i report in stato 3 o 4 con `done_at < now - 60 giorni`, a blocchi di 5.000
(`filter(...)[:5000].values_list('pk')` poi `delete()`), fino a esaurimento o 20 blocchi per giro. Prima di
attivarlo: `pg_dump` della tabella (chiedere). Lo storico (`storico.py`) va verificato: se legge report più vecchi
di 60 giorni, alzare la soglia.
**Verifica.** `SELECT count(*) FROM reporting_taskreport` scende; la pagina Lavori > Storico mostra gli stessi dati.
**Rischio.** Medio: perdita di storico se la soglia è sbagliata. Non toccare lo stato 2 (errori) senza ok.

### J. Script di servizio nel repository   `[ ]`
**File.** `strumenti/` (cartella esistente).
**Passi.** Spostare e ripulire gli script di `/tmp` che hanno dimostrato utilità: `conta_doppi.py` (sola lettura),
`chiudi_fantasmi.py` (con `APPLICA=0/1`), `indice_uno.py` (`PK_REG`), `misura_memoria.sh` (campione `free -m`
+ `llen`). Ogni script: intestazione con cosa fa, cosa legge, cosa scrive, come si lancia. Nessuno deve caricare
tabelle intere.
**Verifica.** `python3 -m py_compile strumenti/*.py`.
**Rischio.** Nullo.

### K. Protezione dei mount   `[ ]`
**File.** `installa_claude.sh`, `LEGGIMI.txt`.
**Passi.** All'avvio verificare `docker inspect goocr-web-1 --format '{{range .Mounts}}{{.Destination}} {{end}}'`
contenga `/usr/src/app/apps/goocr_claude`; altrimenti stampare "web avviato senza elParet: usare docker compose up -d
web senza -f" e uscire con codice 1. In `LEGGIMI.txt` la regola compose.
**Verifica.** Lanciare lo script con il web corretto: esce 0.
**Rischio.** Nullo.

**Ordine consigliato:** A → B → C.1 e C.4 → G → F → D → E → H → C.2-C.3 → I → J, K quando capita.

---

## 2. Flowchart: fasi di troppo e fasi che mancano

Flusso attuale (`goocr_claude/flowchart.py`, `FLUSSO`): scarico → carico → conv → rete → vett → pul → tra → ind →
camp → orac → corr → addes → arch → albero → interesse → stat. Sedici fasi numerate, le stesse nel menù laterale.

**Di troppo (da unire, non da cancellare: le misure restano in Prestazioni).**
- `rete` (4) e `vett` (5) sono due sottofasi dello stesso task Celery `core.tasks.segment`. Non si possono avviare,
  fermare o ripetere separatamente. Nel flusso e nel menù diventano una fase "Segmentazione", con le due misure
  dentro la pagina.
- `conv` (3) è la conversione immagine interna di eScriptorium: automatica, nessuna decisione dell'utente. Va
  assorbita in "Caricamento" come riga di stato ("conversione: 12 pagine in attesa").
- `pul` (6, pulizia pagina) è un passo automatico post-segmentazione (`ritagli.py`, segnale `task_postrun`). Resta nel
  flusso come nodo piccolo o scompare nel riquadro Segmentazione. Da tenere solo se l'utente deve poterla rilanciare.
- Voci doppie nel menù: `campagne` ("Campagna Oracolo" → `/campagna/nuova/`) e `orac` ("Oracolo" → `/campagna/`)
  sono la stessa cosa in due stati. Una voce sola, "Oracolo", con "Nuova campagna" come pulsante dentro.

Risultato: 11 fasi invece di 16. Numerazione più corta e menù che sta in una schermata.

**Che mancano.**
- **Controllo della segmentazione** (tra Segmentazione e Trascrizione). I registri con 0 eventi (Villa, Sarezzo,
  Gardone, Marone, Sulzano, Polaveno) hanno trascrizioni povere perché la segmentazione è sbagliata o il modello non
  è adatto. Oggi non c'è un posto dove vederlo: serve una pagina "pagine con poche righe / righe troppo corte /
  confidenza media bassa" per registro, con "risegmenta con modello X".
- **Scelta del modello per registro.** `priorita.modello_buono()` sceglie un modello globale. Le mani e i formulari
  cambiano da comune a comune. Una fase "Modello" (o una colonna in Comuni) dove si assegna il modello di
  trascrizione per registro, con la prova su 3 pagine prima di lanciare tutto. Collega `addes` → `tra` in modo
  esplicito.
- **Esportazione** dopo Archivio. Esiste "Dati tabellari (CSV)" fuori dal flusso e l'Excel dell'archivio; manca il
  GEDCOM per l'albero. Un nodo "Esporta" chiude il flusso e dà un posto a CSV, Excel, GEDCOM.
- **Freccia `corr` → `ind`.** La correzione a mano modifica righe e persone, ma nel flowchart non torna all'indice.
  È quello che succede davvero (`pagine.py` ~596 chiama `indice.aggiorna`): disegnarla.
- **Manutenzione** nel gruppo Controllo accanto a Lavori: orfani, pulizia report, backup del database, stato dei
  mount. Oggi è tutto in script sparsi.

---

## 3. Interfaccia e usabilità

Ordinate per rapporto tra utilità e costo.

1. **Allarme memoria nella barra in alto.** La macchina si è bloccata più volte per memoria. `macchina.json` già
   misura ogni 30 s: un pallino nella appbar (verde > 3 GB disponibili, giallo 1,5-3, rosso < 1,5) con il valore al
   passaggio del mouse, e il contatore della concorrenza di `live` se si fa C.3. Costo: 20 righe in `ui.py`.
2. **Pagina Errori.** 374 lavori in errore sono visibili solo nella colonna "Ultimo messaggio" di Lavori. Una pagina
   `/goocr/claude/errori/` con i messaggi raggruppati per testo (prime 120 lettere), conteggio, registri coinvolti,
   e un pulsante "Riprova" che riaccoda tramite `accodamento.accoda`. Costo: una vista e una `ElTab`.
3. **Esito dell'indicizzazione per registro.** `RunIndice` esiste ma non si vede. Nella tabella Comuni/Documenti
   una colonna "Ultimo indice: data, esito, eventi" e, per i registri di morti con 0 eventi, l'avviso "trascrizione
   povera (modello X): risegmenta o cambia modello". Dà senso al lavoro fatto sui marcatori.
4. **Pagina Lavori più leggera.** Di default: in corso, errori, primi 500 in coda (vedi D). Il pulsante "Riavvio
   totale" va in Impostazioni: in una pagina che si guarda ogni 3 secondi è un rischio.
5. **Contatore del piè di pagina.** "13 in corso · 213473 in coda · fine tra ~183 h" era illeggibile anche quando
   era giusto. Formato: "in corso 13 · in coda 30.9k · ~1 g 4 h" con separatore delle migliaia e giorni quando
   supera le 48 ore. Al clic apre Lavori.
6. **Menù laterale.** Con le unioni del punto 2 scende a 11 voci numerate + Comuni, Lavori, Impostazioni. Le voci
   tecniche (Segmentazione, Pulizia) possono stare in un sottogruppo chiuso di default.
7. **Archivio.** 100.000 righe in una tabella lato client: con E arriva la prima pagina di 2.000 righe e "Mostra
   tutte". La ricerca `q` è già lato server: dirlo nel segnaposto ("cerca per cognome, nome, comune").
8. **Pagina Verifica/Correzione.** Mostrare la striscia dell'immagine accanto a ogni campo (già fatto per gli atti di
   morte): estendere a battesimi e matrimoni, è il punto in cui si guadagna qualità per l'addestramento.
9. **Coerenza dei nomi.** "Correzione a mano" nel menù, "Verifica" nell'URL e nel codice; "Comuni" nel menù ma
   `/progetti/`. Allineare i nomi visibili ai nomi nel codice o viceversa, per chi legge i log.

---

## 4. Prestazioni: dove si guadagna ancora

In ordine di guadagno atteso per ora di lavoro. Le lettere rimandano alla checklist.

1. **Indici (A)** e **VACUUM**: è la base di tutto il resto. Oggi ogni filtro su `TaskReport` è una scansione di
   765.000 righe; con `chiudi_orfani`, `priorita.accoda`, `stato`, `comuni` ne partono decine al minuto.
2. **Meno interrogazioni ripetute (G, F, H).** `tempi_stima()` esegue `confronto_dispositivi(ore=24)` a ogni chiamata
   di `stato.json`; `conteggi_comuni` scorre tutte le righe trascritte; `priorita.accoda` costruisce due insiemi su
   tutte le righe ogni 5 minuti. Sono tutte cose da cache o da aggregato SQL.
3. **Meno richieste dal browser (D).** Oggi per ogni scheda aperta: piè di pagina ogni 10 s, Lavori `giro` 3 s +
   `lista` 15 s (500 KB) + `macchina` 10 s + `comuni` 10 s + Archivio `aggiorna` 15 s. Con un solo processo uWSGI si
   fanno concorrenza da sole. Il `channelserver` (daphne) esiste già: in futuro un canale WebSocket "stato" spinge
   i numeri invece di farli chiedere.
4. **Riciclo dei processi (C.1, C.4).** `max-tasks-per-child=3` sul worker di segmentazione e `reload-on-rss` su
   uWSGI: la memoria che cresce tra un task e l'altro torna al sistema.
5. **Tabella `TaskReport` più piccola (I).** Con 60 giorni di storico la tabella scende sotto le 200.000 righe:
   indici più piccoli, VACUUM più rapido, backup più leggeri.
6. **Segmentazione.** È il vero collo: fino a 6 GB per pagina e 46 s. Tre strade da misurare, non da assumere:
   `OMP_THREADS_MAIN=1` (meno memoria per thread, più tempo), verificare che le immagini Antenati non vengano
   decodificate a risoluzione piena quando kraken lavora a 1200 px di larghezza (`fasi_segmentazione.py` misura
   `rete` e `vett`: se `vett` domina, il costo è nella vettorizzazione dei poligoni, non nella rete), e la coda
   `intensive-inference` oggi inutilizzata per la segmentazione dei registri grandi.
7. **PostgreSQL.** Verificare `shared_buffers` (default 128 MB: troppo poco per 765.000 report + le righe) e
   `work_mem`; con 12 GB totali e tutto il resto, 512 MB di `shared_buffers` è un compromesso. Controllare
   `autovacuum` su `reporting_taskreport` (`pg_stat_user_tables.n_dead_tup`).
8. **Redis.** Nessun `maxmemory`: con 40.000 messaggi è a 120 MB, va bene. Attivare `appendonly yes` solo se si
   accetta il costo in scrittura: oggi, con RDB, un crash perde fino a 5 minuti di coda, che `coerenza.pianifica`
   ricostruisce. È una scelta, non un bug.
9. **Beat** a 470 MB di RSS: carica tutta Django per mandare sei messaggi. Non è un problema di velocità, ma sono
   470 MB su 12 GB. Alternativa: `celery beat` senza `goocr_claude` in `INSTALLED_APPS` non è possibile (il beat
   schedule sta in `apps.py`); spostare lo schedule in `override/settings.py` (`CELERY_BEAT_SCHEDULE`) permette di
   avviare il beat con un settings ridotto. Guadagno: 300 MB. Costo: mezza giornata. Ultimo in lista.

---

## 5. Cose già fatte (per non rifarle)

- 16/11 `26eb7286`: tutto il blocco prestazioni (indici, Postgres, uWSGI, trascrizioni su live, cachelock, _stato
  limitato, polling). Vedi 6.5.
- 16/11 (non ancora committato): **pagina Lavori nuova** (`cruscotto.py`): il worker low-priority calcola ogni 2 minuti
  un'istantanea (adesso, quanto manca per tipo con ritmo misurato, fatto in 10 min/1 h/24 h, per comune con
  posizione in coda e fine stimata, errori raggruppati, ultimi 40 finiti, run dell'indice, code Redis, macchina) e
  la mette in cache; pagina e piè di pagina leggono solo `cruscotto.json` (28 ms, zero query). Costo del calcolo:
  2 s ogni 2 minuti. La pagina vecchia resta su `/lavori/vecchia/`. Voce 3.1 (allarme memoria: RAM in rosso sopra
  88 %), 3.2 (errori raggruppati), 3.3 (run dell'indice), 3.4 (lista limitata, riavvio in fondo) e 3.5
  (contatore leggibile) sono coperte.
- 16/11 `26eb7286` (dettaglio): indici su `reporting_taskreport` (migrazione 0011), parametri Postgres nel compose
  (servizio `db`, `command:`), uWSGI 2 thread con riciclo (`UWSGI_MAX_REQUESTS`, `UWSGI_RELOAD_ON_RSS`),
  trascrizioni sempre su `live` via `accoda` (autopilota, addestra, pagine), `cachelock.una_volta` su
  `comuni.json` e piè di pagina, `_stato` con elenco limitato (`n` max 2000, default 500), polling del browser
  dimezzato. Dettagli e misure in 6.5.
- 16/11 `e8cbea3c`: web con `UWSGI_THREADS=4`, healthcheck python su `/login/`.
- 16/11 `c9f306b8`: `conteggi_comuni` in cache 30 s.
- 16/11 `361028b4`: piè di pagina (`stato.json?n=1`) con aggregati nel database (`_riepilogo_leggero`).
- 16/11 `2a938abb`: `accodamento.py`, `chiudi_orfani`, tick su `low-priority` con `expires`, `task_prerun` che
  libera la chiave.
- 15/11 `6839b8c1`: indice dei morti su tutte le pagine, `RunIndice` (migrazione 0010), `RX_ATTO` tollerante.
- Pulizia una tantum del 15/11: 180.904 report orfani chiusi; code Redis ricostruite senza doppi
  (`default` 110.496 → 24.324; `live` 602.784 → 16.171).
- `.env`: `CELERY_MAIN_CONC=1`, `CELERY_LIVE_CONC=2`, `CELERY_LOW_CONC=1`, `OMP_THREADS_MAIN=2`. La concorrenza 2 sul
  main è stata provata: memoria esaurita, code ferme. Non riprovarla senza C.

---

## 6. Analisi di prestazione del 16 novembre (ore 03:00-04:10) e piano

Misure prese con il sistema sotto carico normale (trascrizione in corso, nessuna segmentazione), senza fermare
nulla. Strumenti: log uWSGI e nginx, `/proc`, `docker stats`, `pg_stat_*`, `EXPLAIN`, `redis-cli info`.

### 6.1 Cosa è stato misurato

**Macchina.** 12 core, 12 GB a WSL su 16 GB fisici (`.wslconfig`: `memory=12GB`, `swap=8GB`); Windows ha
0,7 GB liberi: **non si può dare più memoria a WSL**. Disponibili 787 MB, swap usato 6 GB. `PSI memory
full avg10 = 36 %`: per il 36 % del tempo **tutti** i processi sono fermi in attesa di memoria. `PSI io full
14 %`. Questi sono i "drop" dell'interfaccia: non è l'applicazione lenta, è la macchina che si ferma.

**uWSGI (`goocr-web-1`).** RSS 7,5 GB + 3,1 GB in swap dopo 29 minuti dal riavvio (parte da 1,5 GB). 27 thread.
Nessuna libreria nativa pesante mappata (niente torch/CUDA nel web): è heap Python che non torna al sistema.
Le richieste in quei 29 minuti: `lavori/comuni.json` ×5 (5-57 s), `archivio/dati.json` ×2 (3,9 MB, 3,5 s),
`archivio/evento/<pk>.json` ×1, `stato.json?n=1` (0,02-0,9 s). Nessun riciclo dei worker configurato.

**Tempi per endpoint, ultime 6 ore** (log uWSGI):

| endpoint | richieste | media | p95 | max |
|---|---|---|---|---|
| `/goocr/claude/stato.json` | 48 | 1,3 s | 4,3 s | 14,4 s |
| `/goocr/claude/lavori/comuni.json` | 5 | 21,7 s | 19,6 s | 57,7 s |
| `/archivio/dati.json` | 2 | 2,0 s | — | 3,6 s |
| `/archivio/evento/4031.json` | 1 | 1,35 s | | |
| `/`, `/login/`, `/archivio/aggiorna.json`, `/lavori/` | 81 | < 60 ms | | |

**PostgreSQL 15** (`goocr-db-1`, 99 % CPU al momento della misura, config di default):
- `shared_buffers = 128 MB`, `work_mem = 4 MB`, `effective_cache_size = 4 GB`, `jit` attivo, parallelismo attivo.
- Cache hit 80 % (sano: > 99 %). File temporanei: 4.693 per **169 GB** scritti su disco (sort e hash che non
  stanno in 4 MB).
- `reporting_taskreport`: 307 MB, 811.000 righe, **601.916 scansioni sequenziali, 238 miliardi di righe lette**.
  Nessun indice oltre alle FK. La causa: a ogni avvio di task eScriptorium esegue
  `SELECT 1 FROM reporting_taskreport WHERE task_id = '...' LIMIT 1` e poi un `UPDATE ... WHERE task_id`
  (`apps/reporting/tasks.py`, `task_prerun`/`task_postrun`). `EXPLAIN`: *Parallel Seq Scan, 2 workers*. Con
  circa 15 pagine al minuto sono 45 scansioni complete al minuto da 307 MB, ciascuna con 3 processi: è il 99 %
  di CPU del database e la ragione per cui ogni pagina web aspetta.
- `core_linetranscription` 1,5 GB (568.000 righe), `core_line` 398 MB (364.000). `conteggi_comuni` fa un
  `DISTINCT` su tutte le righe: hash join di 1,9 GB con 16 partizioni su disco (`work_mem`).
- Piano del conteggio del piè di pagina: *Parallel Seq Scan* su 316.000 righe stimate. Con l'indice
  `(user_id, workflow_state, queued_at)` diventa un index scan.

**Redis.** 118 MB, 30 op/s, latenza 0,13 ms media. `mem_fragmentation_ratio = 0,12`: Redis è in parte **in swap**
(RSS minore della memoria logica). Le code: `default` 23.062, `live` 27.260. Non è Redis il problema, ma subisce
la pressione degli altri.

**Worker.** `live`: 104 trascrizioni in 10 minuti, 10,4 s l'una con `-c 2`. `main` (coda `default`): 48
trascrizioni in 10 minuti, nessuna segmentazione. **Il worker di segmentazione sta facendo trascrizioni**: sono i
tre `apply_async()` senza coda (`autopilota.py` 174 e 264, `addestra.py` 284, `pagine.py` 812) che finiscono
in `default`. Figli: 500-530 MB l'uno per la trascrizione.

### 6.2 Diagnosi in una frase

Il database spende tutta la CPU a cercare per `task_id` senza indice; il web accumula heap Python senza mai
riciclarlo fino a 7,5 GB; con 12 GB in tutto la macchina finisce in swap e si ferma a intervalli: ogni richiesta
dell'interfaccia paga sia l'attesa del database sia lo stallo di memoria.

### 6.3 Piano, in ordine di effetto per ora di lavoro

**P1. Riciclo di uWSGI e limite ai thread** `[x]` fatto 16/11   (10 minuti; effetto: fine della crescita a 7,5 GB)
`docker-compose.yml`, servizio `web`, environment: `UWSGI_MAX_REQUESTS=300`, `UWSGI_RELOAD_ON_RSS=1500`,
`UWSGI_THREADS=2` (4 thread con endpoint da 1-2 GB l'uno moltiplicano la memoria; 2 bastano a non bloccare il
healthcheck). Ricreare con `docker compose up -d web` (senza `-f`). Verifica: `grep VmRSS /proc/$(pgrep -f
'uwsgi --ini' | head -1)/status` ogni 10 minuti per un'ora, mai sopra 1,6 GB.

**P2. Indice su `task_id` e sugli altri campi** `[x]` fatto 16/11   (30 minuti; effetto: CPU del database da 99 % a < 10 %)
È la voce A della checklist. Primo e più importante: `CREATE INDEX CONCURRENTLY tr_task_id ON
reporting_taskreport (task_id)`. Poi `(user_id, workflow_state, queued_at)`, il parziale su `workflow_state IN
(0,1)`, e `(method, workflow_state, done_at DESC)`. Dopo: `VACUUM ANALYZE reporting_taskreport; ANALYZE
core_line; ANALYZE core_linetranscription`. Verifica: `pg_stat_user_tables.seq_scan` su `reporting_taskreport`
smette di crescere; `EXPLAIN` del `SELECT 1 ... WHERE task_id` mostra *Index Scan*.

**P3. Parametri di PostgreSQL** `[x]` fatto 16/11   (15 minuti + riavvio del database: chiedere)
`docker-compose.yml`, servizio `db`:
```yaml
    command: postgres -c shared_buffers=512MB -c work_mem=32MB -c effective_cache_size=2GB
                      -c max_parallel_workers_per_gather=1 -c jit=off -c random_page_cost=1.1
```
Motivazioni: 128 MB di buffer per 2,2 GB di tabelle calde dà 80 % di hit; 4 MB di `work_mem` hanno scritto 169 GB
di file temporanei; i 2 worker paralleli per ogni lookup triplicano i processi in competizione con kraken; il JIT
costa più di quanto rende su query da millisecondi; il disco è SSD. Budget: 512 MB di buffer + 32 MB × poche
query concorrenti, dentro i 12 GB. Verifica: `pg_stat_database.temp_bytes` non cresce; cache hit > 95 % dopo
un'ora.

**P4. Trascrizioni fuori dalla coda di segmentazione** `[x]` fatto 16/11   (10 minuti)
I quattro `apply_async()` senza coda vanno su `live` tramite `accodamento.accoda(firma, 'live')` (voce B,
passo 1). Così `default` resta libera per la segmentazione e la concorrenza di `live` governa davvero la
memoria. Verifica: nei log di `goocr-celery-main-1` non compaiono più `core.tasks.transcribe`.

**P5. Protezione dalla valanga sulla cache** `[x]` fatto 16/11 (cachelock.py)   (20 minuti)
`cache.get_or_set` con più thread fa calcolare lo stesso risultato a tutti i thread insieme (`comuni.json`:
5 chiamate da 5 a 57 s). In `goocr_claude/lavori_comuni.py` e `stato.py` (`stato`, caso `n=1`): prima di calcolare,
`cache.add(chiave + ':lock', 1, 60)`; se fallisce, attendere fino a 5 s rileggendo la cache, poi restituire il
valore vecchio o calcolare comunque. Verifica: con due schede Lavori aperte, una sola riga `comuni.json` lunga nei
log ogni 30 s.

**P6. Endpoint pesanti** `[ ]`   Voci D (Lavori paginata, `stato.json?n=100000` mai più intero), E (Archivio in
cache e prima pagina da 2.000 righe), F (`conteggi_comuni` come aggregato SQL), G (cache delle stime), H
(`priorita.accoda` con `Exists`). Effetto: le richieste da 1-2 GB di heap spariscono; con P1 il web resta
sotto 1 GB.

**P7. Meno richieste dal browser** `[x]` fatto 16/11   (15 minuti)
`ui.py` riga 196: piè di pagina ogni 30 s (oggi 10). `pagine.py` righe 1078, 1087: `giro` 5 s, `lista` 30 s,
`macchina` 15 s, `comuni` 30 s. Archivio `aggiorna.json` 15 s va bene (29 ms).

**P8. Budget di memoria** (da tenere a mente, non un lavoro)

| processo | oggi | obiettivo |
|---|---|---|
| uWSGI | 7,5 GB + swap | ≤ 1,5 GB (P1, P6) |
| PostgreSQL | 0,3 GB + file temporanei | 0,8 GB (P3) |
| celery-main (segmentazione) | 0,6 GB, fino a 6 GB per figlio | 1 figlio, `max-tasks-per-child=3` (voce C) |
| celery-live (trascrizione) | 0,95 GB con `-c 2` | 1,5 GB con `-c 3` quando il resto è a posto |
| beat, low-priority, gpu, intensive, channels, nginx | 1,0 GB | 1,0 GB |
| Redis | 0,12 GB | 0,12 GB, mai in swap |
| sistema + cache disco | resto | ≥ 3 GB liberi |

Con P1-P3 i 12 GB bastano e la segmentazione può tornare a girare insieme alla trascrizione. Senza, nessun
aumento di concorrenza regge.

### 6.4 Cosa non è il problema
- Redis: latenza 0,13 ms, 30 op/s.
- nginx: nessun errore proprio; i 499 sono il browser che abbandona dopo i timeout del web.
- La rete neurale nel web: non c'è torch nel processo uWSGI.
- Il numero di righe dell'archivio in sé: `goocr_claude_evento` è 4,8 MB.

### 6.5 Esito degli interventi del 16 novembre (ore 04:10-04:40)

Applicati: P1, P2 (voce A), P3, P4, P5, P7 e la parte principale di D (elenco limitato). Misure a 20 minuti dalle
modifiche, con la trascrizione in corso su due worker e la pagina Lavori aperta nel browser.

| misura | prima | dopo |
|---|---|---|
| memoria disponibile | 787 MB (swap 6 GB) | 5,5-6,1 GB (swap 1,3 GB, in calo) |
| `PSI memory full avg10` | 36 % | 0,00 % |
| uWSGI RSS | 7,5 GB + 3,1 GB swap dopo 30 min | 0,6-1,1 GB, riciclo a 300 richieste o 1,5 GB |
| CPU PostgreSQL | 99 % | 2-9 % (picco 19 %) |
| scansioni sequenziali su `reporting_taskreport` | ~45/min | ~20/min (vedi sotto) |
| lookup per `task_id` | Parallel Seq Scan, costo 34.956 | Index Only Scan, costo 8,4 |
| `stato.json?n=1` (piè di pagina) | 1,3 s media, 14 s max | 20-900 ms |
| `stato.json?n=…` (pagina Lavori) | 78 s, 3,6 GB, 524 KB | 0,65 s, 324 KB (n=500) |
| `lavori/comuni.json` | 5-57 s | 2,6 s media, 5,7 s max a cache fredda |
| trascrizioni al minuto | 15 | 19 |

Postgres: `shared_buffers` 512 MB, `work_mem` 32 MB, `effective_cache_size` 2 GB, 1 worker parallelo, JIT spento,
`random_page_cost` 1,1. `VACUUM ANALYZE` su `reporting_taskreport`, `core_line`, `core_linetranscription`.

**Trovato durante il lavoro.** La coda `default` (23.000 messaggi) è per la gran parte `core.tasks.transcribe`
(i quattro `apply_async()` senza coda), con 4.641 `core.tasks.segment` nel mezzo (accodate il 15/11 alle 20; un
campione di testa e coda non le mostrava). Il worker `main` fa quindi trascrizioni finché non arriva a quelle
segmentazioni; i nuovi accodamenti di trascrizione vanno su `live`. Il cruscotto (`cruscotto.py`) conta dal database,
non dai campioni, e le mostra.

**Ancora aperto.**
- Circa 20 scansioni sequenziali al minuto restano, una per trascrizione: c'è ancora una query per task su
  `reporting_taskreport` senza indice adatto (da identificare con `pg_stat_activity`; candidati: filtri su
  `done_at IS NULL` o su `document_part_id + method` senza stato).
- `lavori/comuni.json` a cache fredda 2,6-5,7 s: voci F e G.
- D: resta il cursore "Altri 500" e il conteggio dei finiti. Il lotto è limitato alle ultime 24 ore, ma in 24 ore ci sono
  740.000 report su 811.000: il planner sceglie ancora la scansione (giusto), 150-300 ms per conteggio, dietro
  cache di 20 s. Soluzione: `fatti` ed `errori` su una finestra di 1 ora (`tr_user_state_queued`), `in_corso` e
  `in_coda` con `tr_attivi` (già index scan), `percento` calcolato sull'ultima ora. Le ~20 scansioni al minuto
  residue sono queste, non query per task.
- Il piè di pagina ora riceve anche `sospesi` (elenco di pk): usato da `_stato`, innocuo per il JS.

### 6.6 Pagina Lavori nuova (cruscotto), 16 novembre ore 04:40-05:00

- `goocr_claude/cruscotto.py`: `calcola()` (istantanea), `aggiorna()` (in cache, TTL 10 min), `cruscotto_json`
  (solo cache), `pagina` (HTML + JS). Task `goocr_claude.cruscotto` ogni 120 s su `low-priority` (`apps.py`),
  rotta `/lavori/` → `cruscotto.pagina`; la pagina precedente resta su `/lavori/vecchia/`. Il piè di pagina legge
  `cruscotto.json` (`ui.py`): nessuna query del browser verso il database, né dal piè di pagina né dalla pagina.
- Costo: 2,0 s a worker libero, 4,8 s con il worker che indicizza in parallelo; 21 KB di JSON; pagina 23 ms,
  JSON 28 ms. Se la cache è vuota (primo avvio, worker fermo) la vista accoda un calcolo (una volta ogni 2 min).
- Contenuto: frase di sintesi ("sta facendo N lavori su …, trascrizione X in coda a Y/min → fine …"), macchina
  (RAM in rosso sopra 88 %), riquadri Adesso / Quanto manca (per tipo, ritmo misurato su 30 min, poi 24 h, poi
  stima) / Fatto (10 min, 1 h, 24 h, errori, durata media), tabella per comune (stato: al lavoro, in attesa,
  completo, fermo; posizione dell'ultimo lavoro in coda e fine stimata), errori 24 h raggruppati per messaggio,
  ultimi 40 finiti, run dell'indice (`RunIndice`), storico chiuso in un `details`, riavvio in fondo.
- Da sapere: la fine stimata per comune è la posizione del suo **ultimo** lavoro in coda al ritmo di trascrizione:
  con i comuni interfogliati in coda risultano tutti simili (~30 h). Se serve "quando finisce il grosso", usare la
  mediana delle posizioni (da fare, 5 righe in `calcola`).
- Cosmetico, preesistente: a ogni tick il beat scrive `ERROR Couldn't create a TaskReport ... user attribute is
  mandatory` (eScriptorium vuole `user_pk` nei kwargs). Si può zittire passando `kwargs={'user_pk': <pk>}` nelle
  voci di `beat_schedule` e accettando `**kw` nei task elParet.
- Il cruscotto ha mostrato subito due cose che la pagina vecchia nascondeva: 4.641 segmentazioni in mezzo alla coda
  `default` (dietro ~15.000 trascrizioni, al ritmo del solo worker `main`) e 1.432 trascrizioni in coda per Caino
  con le pagine già trascritte al 100 % (ri-passaggio con un altro modello o lavoro ridondante: da verificare con
  `transcription_pk` dei messaggi).
