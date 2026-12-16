"""elParet: Oracolo temporaneo Gemini su Vertex AI (credito di prova Google Cloud).

Affianca l'Oracolo attuale (Claude via chat, campagne con zip), non lo sostituisce: stesso formato di uscita
{"oracolo": "<modello>", "righe": {"<id riga>": "testo"}}, stesse righe numerate della pagina.
Si spegne da solo (e si torna all'Oracolo claude-chat) dopo ORACOLO_SCADENZA, oltre il tetto di spesa,
o al primo errore di fatturazione o di quota esaurita. Vedi README-oracolo-gemini.md."""
