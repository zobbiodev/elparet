"""elParet: su quale dispositivo ha girato davvero un lavoro (GPU o CPU).

Regola unica: il dispositivo si legge SOLO dai messaggi scritti durante l'esecuzione, mai dal tag di scelta
(«dispositivo cuda:0 (automatico…)»): in automatico la scelta dice cosa era permesso, non cosa è successo.
Il bug è tornato 20-30 volte perché ogni modulo leggeva il tag per conto suo. Da qui in poi tutti chiamano
`reale()`: fase.py, storico.py, il registro. Chi non trova il dato scrive «non registrato», mai un'ipotesi.

Sorgenti:
- trascrizione (core.tasks.transcribe): «goocr: tra eseguita su gpu|cpu», scritto da gpu.dopo a fine lavoro,
  con il valore che predict_r ha effettivamente passato a kraken (fasi_segmentazione.py).
- segmentazione (core.tasks.segment): «config=gpu» / «config=cpu» (dispositivo ricevuto da kraken per la rete),
  o «corretta su gpu». Il tag della scelta non entra.
- indicizzazione e pulizia: sempre CPU (non usano la scheda video).
"""
import re

NON_REGISTRATO = 'non registrato'
_TRA = re.compile(r'tra eseguita su (gpu|cpu)')
# la riga blindata (dal 17/11 sera): dispositivo del tensore entrato nella rete, scritta da gpu.dopo per ogni lavoro
# di inferenza. Vale per segmentazione e trascrizione e vince su tutto il resto.
_ESEGUITO = re.compile(r'goocr: eseguito su (gpu|cpu) \(tensore ([\w:]+)\)')


def reale(metodo, messaggi):
    """'GPU', 'CPU' o NON_REGISTRATO, per il metodo del TaskReport (es. 'core.tasks.transcribe')."""
    msg = messaggi or ''
    nome = (metodo or '').rsplit('.', 1)[-1]
    if nome in ('indicizza', 'pulizia'):
        return 'CPU'
    m = _ESEGUITO.search(msg)
    if m:
        return m.group(1).upper()
    if nome == 'transcribe':
        m = _TRA.search(msg)
        return m.group(1).upper() if m else NON_REGISTRATO
    if nome == 'segment':
        if 'config=gpu' in msg or 'corretta su gpu' in msg:
            return 'GPU'
        if 'config=cpu' in msg:
            return 'CPU'
        return NON_REGISTRATO
    return NON_REGISTRATO
