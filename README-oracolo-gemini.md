# Oracolo temporaneo Gemini (Vertex AI)

Affianca l'Oracolo attuale (Claude via chat, campagne con zip) finché dura il credito di prova Google Cloud
(264 €, scadenza 03/01/2027). Non lo sostituisce: stessa uscita `{"oracolo", "righe": {id riga: testo}}`, stesso import
(`campagna.importa_globale`), livello di trascrizione separato «Oracolo Gemini flash» / «Oracolo Gemini pro».
Il codice di eScriptorium non è toccato: tutto è nell'app elParet `goocr_claude/oracolo_gemini/`.

Pagina: **Oracolo → Oracolo temporaneo Gemini** (`/goocr/claude/oracolo-gemini/`): stato, spesa, avvio su un registro,
registro di ogni chiamata (token e costo stimato).

## Funzioni
- **A · correzione**: righe di Kraken con confidenza sotto `ORACOLO_SOGLIA_CONF`, con la riga prima e dopo come contesto.
  Uscita JSON vincolata: `testo_corretto`, `confidenza_stimata` (0-1), `parole_incerte[]`, `note` (in `media/oracolo_gemini/`).
- **B · pagina intera**: righe nell'ordine delle linee di base, salvate nel livello «Oracolo Gemini <profilo>»
  (esportabile da eScriptorium in ALTO/PageXML come ogni livello).
- **C · tabella A2A**: atti con tipologia nati / morti / matrimoni, date GG/MM/AAAA, abbinati alle righe per posizione
  (`media/oracolo_gemini/tabella_<pagina>_<profilo>.json`).
- **Confronto**: campione stratificato (scrivano, decennio, tipo di registro; split per pagina) di righe validate a mano,
  letto da Kraken e dai profili flash e pro, con il CER.

Le istruzioni di sistema chiedono la trascrizione diplomatica (grafia non normalizzata, abbreviazioni non sciolte,
`[illeggibile]`) e includono i cognomi del Lago d'Iseo presenti nell'indice di elParet.

## Attivare
1. Credenziali (una volta, sul portatile, nel WSL):
   ```
   gcloud auth application-default login --no-launch-browser
   gcloud auth application-default set-quota-project <PROJECT_ID>
   ```
   Il file `~/.config/gcloud/application_default_credentials.json` è montato **in sola lettura** nei container
   `web` e `celery-low-priority`. Nessuna chiave nel repository.
2. Copia le righe di `oracolo-gemini.env.esempio` in `.env` e imposta `ORACOLO=gemini-vertex` e il PROJECT_ID.
3. Verifica i modelli disponibili (non usare ID a memoria) e scrivili in `.env`:
   ```
   docker compose up -d web celery-low-priority
   docker compose exec web python manage.py oracolo_gemini_modelli
   docker compose exec web python manage.py oracolo_gemini_modelli --regione global   # se in europe-west1 mancano
   ```
4. `docker compose up -d web celery-low-priority` per rileggere `.env`.

## Disattivare
`ORACOLO=claude-chat` in `.env`, poi `docker compose up -d web celery-low-priority`. Le trascrizioni già fatte restano.

## Ritorno automatico all'Oracolo claude-chat
Senza modifiche al codice Gemini non si usa più (con un avviso nei log `goocr`) quando:
- la data supera `ORACOLO_SCADENZA` (2027-01-03);
- la spesa stimata registrata supera `ORACOLO_TETTO_EUR` (200 € predefinito);
- Google risponde con un errore di fatturazione, credito, permessi o quota esaurita: l'Oracolo resta **sospeso**
  finché non si preme «Riattiva» nella pagina.
I 429 (troppe richieste) si riprovano con attesa crescente fino a 6 volte; le pagine vanno a Gemini una per task.

## Costi
Prezzi in `goocr_claude/oracolo_gemini/prezzi.json` (dollari per milione di token, con le fasce di data; `usd_eur` = 1
sovrastima di proposito). Da ricontrollare sulla pagina prezzi di Vertex AI. La spesa vera è nella console:
- credito: https://console.cloud.google.com/billing/<ACCOUNT>/credits
- report: https://console.cloud.google.com/billing/<ACCOUNT>/reports (filtro servizio «Vertex AI»)

Avviso di budget (non blocca la spesa, manda email):
Console → Fatturazione → **Budget e avvisi** → **Crea budget** → ambito: il progetto, servizi: tutti →
importo 200 € → soglie 50 %, 90 %, 100 % della spesa effettiva → email agli amministratori della fatturazione → Fine.

## Termini (da verificare con un parere prima di pubblicare un modello)
Le condizioni di Google vietano di usare l'output per «creare o migliorare modelli simili a un modello Google» o un
servizio concorrente. Usare Gemini per trascrivere e correggere i registri va bene; addestrare un modello Kraken da
pubblicare sull'output di Gemini va valutato prima.

## Installazione del rilascio
```
scripts/rilascio.sh v26.12            # crea dist/elparet-v26.12.zip
unzip elparet-v26.12.zip && cd elparet-v26.12
docker compose build web              # l'immagine include google-genai==3.7.0
docker compose up -d
docker compose exec web python manage.py migrate goocr_claude
```
