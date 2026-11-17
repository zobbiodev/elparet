"""Prova del parser unico del dispositivo (goocr_claude/dispositivo.py). Nessun database.
Lanciare con: docker compose exec -T web python manage.py shell < strumenti/test_dispositivo.py
Regola: il tag di scelta («dispositivo cuda:0») non deve mai diventare GPU né CPU."""
from goocr_claude.dispositivo import reale, NON_REGISTRATO

casi = [
    ('core.tasks.transcribe', 'goocr: dispositivo cuda:0 (automatico: scheda video libera)', NON_REGISTRATO),
    ('core.tasks.transcribe', 'goocr: dispositivo cuda:0 (scelto) / goocr: tra eseguita su gpu', 'GPU'),
    ('core.tasks.transcribe', 'goocr: dispositivo cuda:0 (automatico) / goocr: tra eseguita su cpu', 'CPU'),
    ('core.tasks.segment', 'goocr: dispositivo cuda:0 / predict: config=gpu/[0]', 'GPU'),
    ('core.tasks.segment', 'predict: config=cpu/None -> corretta su gpu', 'GPU'),
    ('core.tasks.segment', 'goocr: dispositivo cuda:0 (automatico)', NON_REGISTRATO),
    # riga blindata dal tensore: vince anche se il tag di scelta o la configurazione dicono il contrario
    ('core.tasks.transcribe', 'goocr: dispositivo cuda:0 (automatico) / goocr: eseguito su cpu (tensore cpu) / goocr: tra eseguita su gpu', 'CPU'),
    ('core.tasks.segment', 'predict: config=cpu/None / goocr: eseguito su gpu (tensore cuda:0)', 'GPU'),
    ('core.tasks.transcribe', 'goocr: eseguito su non registrato', NON_REGISTRATO),
    ('goocr_claude.indicizza', '', 'CPU'),
    ('goocr_claude.pulizia', 'dispositivo cuda:0', 'CPU'),
]
ok = True
for metodo, msg, atteso in casi:
    esito = reale(metodo, msg)
    if esito != atteso:
        ok = False
    print('OK  ' if esito == atteso else 'ERRORE', metodo, '|', msg[:50], '->', esito, '(atteso', atteso + ')')
print('TUTTO OK' if ok else 'CI SONO ERRORI')
