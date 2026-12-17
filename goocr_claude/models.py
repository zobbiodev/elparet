"""elParet: archivio indicizzato secondo il modello A2A (Archives to All),
con i termini dei registri di stato civile napoleonici.

  Fonte      registro e pagina da cui viene il dato
  Evento     un atto o una voce d'indice (Nascita, Morte, Matrimonio, Pubblicazione, Allegato)
  Persona    una persona così come compare in quell'evento (osservazione, non ancora "ricostruita")
  Relazione  il ruolo della persona nell'evento (Neonato, Padre, Madre, Defunto, Coniuge, Testimone...)
"""
from django.db import models

TIPI = ['Nascita', 'Morte', 'Matrimonio', 'Pubblicazione', 'Allegato']
RUOLI = ['Neonato', 'Defunto', 'Coniuge', 'Sposo', 'Sposa', 'Padre', 'Madre', 'Padre dello sposo',
         'Madre dello sposo', 'Padre della sposa', 'Madre della sposa', 'Testimone', 'Notificante',
         'Ufficiale', 'Altro']
RUOLO_PRINCIPALE = {'Nascita': 'Neonato', 'Morte': 'Defunto', 'Matrimonio': 'Coniuge',
                    'Pubblicazione': 'Coniuge', 'Allegato': 'Altro'}


def ruoli_soggetto(tipo):
    """Ruoli, in ordine di preferenza, della persona da mostrare per prima in un evento. Un allegato parla dell'intestatario
    (fede di battesimo o di morte) oppure degli sposi (consenso, pubblicazioni)."""
    return {'Nascita': ('Neonato',), 'Morte': ('Defunto',), 'Allegato': ('Intestatario', 'Defunto', 'Neonato', 'Battezzato', 'Sposo', 'Sposa')
            }.get(tipo, ('Coniuge', 'Sposo'))


class Fonte(models.Model):
    documento = models.ForeignKey('core.Document', null=True, blank=True, on_delete=models.SET_NULL, related_name='+')
    parte = models.ForeignKey('core.DocumentPart', null=True, blank=True, on_delete=models.SET_NULL, related_name='+')
    archivio = models.CharField(max_length=200, blank=True)
    fondo = models.CharField(max_length=200, blank=True)
    comune = models.CharField(max_length=200, blank=True)
    tipo_registro = models.CharField(max_length=100, blank=True)
    anni = models.CharField(max_length=30, blank=True)
    segnatura = models.CharField(max_length=100, blank=True)
    registro = models.CharField(max_length=300, blank=True)
    pagina = models.IntegerField(null=True, blank=True)
    link = models.CharField(max_length=300, blank=True)
    tipo_documento = models.CharField(max_length=50, blank=True)   # Nati, Morti, Matrimoni, Pubblicazioni, Allegati
    forma = models.CharField(max_length=20, blank=True)            # Indice / Atti
    periodo = models.CharField(max_length=50, blank=True)          # Napoleonico, Restaurazione, ...
    tipo_pagina = models.CharField(max_length=50, blank=True)      # Copertina, Frontespizio, Vuota, Indice, Atto, Allegato

    class Meta:
        unique_together = ('parte',)


class Evento(models.Model):
    fonte = models.ForeignKey(Fonte, on_delete=models.CASCADE, related_name='eventi')
    chiave = models.CharField(max_length=200, unique=True)
    tipo = models.CharField(max_length=30, db_index=True)
    origine = models.CharField(max_length=20)               # Indice / Atto
    data = models.DateField(null=True, blank=True)
    data_testo = models.CharField(max_length=300, blank=True)
    anno = models.IntegerField(null=True, blank=True, db_index=True)
    foglio = models.IntegerField(null=True, blank=True)
    numero_atto = models.IntegerField(null=True, blank=True)
    luogo = models.CharField(max_length=200, blank=True)
    avvisi = models.CharField(max_length=500, blank=True)
    righe = models.CharField(max_length=300, blank=True)    # id delle righe eScriptorium
    trascrizione = models.CharField(max_length=200, blank=True)
    corretto_a_mano = models.BooleanField(default=False)
    autore = models.CharField(max_length=100, blank=True)    # chi ha fatto la correzione a mano (es. Autore A)
    aggiornato = models.DateTimeField(auto_now=True)


class Persona(models.Model):
    evento = models.ForeignKey(Evento, on_delete=models.CASCADE, related_name='persone')
    cognome = models.CharField(max_length=200, blank=True, db_index=True)
    nomi = models.CharField(max_length=300, blank=True)
    sesso = models.CharField(max_length=1, blank=True)      # M / F / vuoto
    eta = models.CharField(max_length=50, blank=True)
    professione = models.CharField(max_length=200, blank=True)
    domicilio = models.CharField(max_length=200, blank=True)
    testo = models.CharField(max_length=500, blank=True)


class Relazione(models.Model):
    evento = models.ForeignKey(Evento, on_delete=models.CASCADE, related_name='relazioni')
    persona = models.ForeignKey(Persona, on_delete=models.CASCADE, related_name='relazioni')
    ruolo = models.CharField(max_length=50)
    ordine = models.IntegerField(default=1)


class PaginaAuto(models.Model):
    """Tipo di pagina assegnato in automatico: se nell'editor la pagina ha un tipo diverso,
    vuol dire che è stato corretto a mano e la classificazione automatica non lo tocca più."""
    parte = models.OneToOneField('core.DocumentPart', on_delete=models.CASCADE, related_name='+')
    tipo = models.CharField(max_length=50)
    aggiornato = models.DateTimeField(auto_now=True)


class Ritaglio(models.Model):
    """Riquadro buono di una pagina, salvato quando la si ritaglia o se ne toglie la striscia della pagina accanto.
    Dopo una nuova segmentazione le righe fuori dal riquadro vengono tolte (se il progetto lo prevede)."""
    parte = models.OneToOneField('core.DocumentPart', on_delete=models.CASCADE, related_name='+')
    x0 = models.FloatField()
    y0 = models.FloatField()
    x1 = models.FloatField()
    y1 = models.FloatField()
    origine = models.CharField(max_length=20, blank=True)     # ritaglio / striscia
    aggiornato = models.DateTimeField(auto_now=True)


class OpzioniProgetto(models.Model):
    """Pulizia automatica dopo ogni segmentazione (spenta di base)."""
    progetto = models.OneToOneField('core.Project', on_delete=models.CASCADE, related_name='+')
    ritagli = models.BooleanField(default=False)      # riapplica i riquadri salvati
    strisce = models.BooleanField(default=False)      # togli da sola la colonna della pagina accanto
    priorita = models.CharField(max_length=10, default='normale')   # normale, alta, massima: ordine delle trascrizioni in attesa


class Interesse(models.Model):
    """Pagina di interesse: probabile presenza di persone dell'albero (automatico) o segnata a mano."""
    parte = models.OneToOneField('core.DocumentPart', on_delete=models.CASCADE, related_name='+')
    livello_auto = models.IntegerField(default=0)        # 0-3, dal confronto con il GEDCOM
    motivo_auto = models.TextField(blank=True)
    eventi = models.IntegerField(default=0)              # eventi ★★ o più nella pagina
    manuale = models.CharField(max_length=2, blank=True)  # 'si' segnata, 'no' esclusa, '' automatico
    nota = models.TextField(blank=True)                  # perché è importante (a mano)
    utente = models.CharField(max_length=150, blank=True)
    aggiornato = models.DateTimeField(auto_now=True)


class InteresseEvento(models.Model):
    """Abbinamento automatico di un evento dell'archivio a una persona dell'albero (per chiave: sopravvive all'indice)."""
    chiave = models.CharField(max_length=200, db_index=True)
    parte_id = models.IntegerField(null=True, blank=True)
    livello = models.IntegerField(default=0)
    punti = models.IntegerField(default=0)
    motivo = models.CharField(max_length=500, blank=True)
    persona = models.CharField(max_length=40, blank=True)   # id GEDCOM


class MisuraMacchina(models.Model):
    """Un campione della macchina ogni 30 secondi (macchina.py): CPU, RAM, GPU, memoria GPU e pagine al minuto. Tenuto sempre, per il grafico."""
    quando = models.DateTimeField(db_index=True)
    cpu = models.FloatField(null=True, blank=True)
    ram = models.FloatField(null=True, blank=True)
    gpu = models.IntegerField(null=True, blank=True)
    vram = models.FloatField(null=True, blank=True)
    pag_tra = models.IntegerField(null=True, blank=True)     # pagine trascritte nell'ultimo minuto
    pag_seg = models.IntegerField(null=True, blank=True)     # pagine segmentate nell'ultimo minuto
    pag_seg_gpu = models.IntegerField(null=True, blank=True)  # ...di cui sulla GPU (dispositivo reale)
    pag_tra_gpu = models.IntegerField(null=True, blank=True)  # trascritte nell'ultimo minuto sulla GPU
    pag_conv = models.IntegerField(null=True, blank=True)     # convertite (immagine) nell'ultimo minuto
    pag_pul = models.IntegerField(null=True, blank=True)      # pulite
    pag_ind = models.IntegerField(null=True, blank=True)      # indicizzate
    modi = models.JSONField(null=True, blank=True)            # {fase: modo impostato} e dispositivo scelto in quel momento
    processi = models.IntegerField(null=True, blank=True)     # processi dei worker (somma di tutte le code)
    thread = models.IntegerField(null=True, blank=True)       # thread interni dei worker


class CambioModo(models.Model):
    """Ogni volta che si cambia GPU / CPU / automatico per una fase (Impostazioni): chi, quando e cosa ne è risultato."""
    quando = models.DateTimeField(auto_now_add=True, db_index=True)
    utente = models.CharField(max_length=150, blank=True)
    fase = models.CharField(max_length=20)
    da = models.CharField(max_length=10)
    a = models.CharField(max_length=10)
    dispositivo = models.CharField(max_length=40, blank=True)   # dispositivo scelto dopo il cambio

    class Meta:
        ordering = ['-quando']

    class Meta:
        ordering = ['quando']


class Scrittore(models.Model):
    """Una persona che ha scritto i registri (parroco, scrivano). Un identificativo stabile per il database degli scrittori."""
    nome = models.CharField(max_length=200, blank=True)          # chi è, come lo chiamiamo (vuoto finché non si conferma)
    note = models.CharField(max_length=500, blank=True)
    creato = models.DateTimeField(auto_now_add=True)


class ScrittoreRiga(models.Model):
    """Lo scrittore di una riga (LineTranscription di Line). Tutte le righe dello stesso atto hanno lo stesso scrittore:
    l'atto è la chiave `atto`. La firma (impronta dell'immagine) e l'origine (a mano, automatica) servono al raggruppamento."""
    line_id = models.IntegerField(unique=True)
    atto = models.CharField(max_length=120, blank=True, db_index=True)
    scrittore = models.ForeignKey(Scrittore, null=True, blank=True, on_delete=models.SET_NULL, related_name='righe')
    origine = models.CharField(max_length=20, blank=True)        # manuale, automatica
    aggiornato = models.DateTimeField(auto_now=True)


class CognomeEscluso(models.Model):
    """Un «cognome» che in realtà è una lettura sbagliata (articolo, parola comune, frammento): non entra nelle statistiche.
    Si toglie dall'elenco per riammetterlo. Non modifica le persone: il dato resta com'è nell'archivio."""
    cognome = models.CharField(max_length=200, unique=True)
    motivo = models.CharField(max_length=200, blank=True)
    utente = models.CharField(max_length=150, blank=True)
    creato = models.DateTimeField(auto_now_add=True)


class ImportAntenati(models.Model):
    """Un caricamento dell'elenco dei registri di Antenati (raccolto dal browser, da file o incollato)."""
    utente = models.CharField(max_length=150, blank=True)
    origine = models.CharField(max_length=20)                 # file, testo
    nome = models.CharField(max_length=300, blank=True)       # nome del file caricato
    ricevuti = models.IntegerField(default=0)
    nuovi = models.IntegerField(default=0)
    aggiornati = models.IntegerField(default=0)
    scartati = models.IntegerField(default=0)
    nota = models.CharField(max_length=300, blank=True)
    creato = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ['-creato']


class RaccoltaAntenati(models.Model):
    """Una raccolta dell'elenco dei registri direttamente dal portale (raccolta_antenati.py): un elenco di unità (un comune o
    un anno) percorse una pagina alla volta, con pausa, a piccoli passi del worker; si può fermare e riprendere."""
    STATI = [('in_corso', 'In corso'), ('fermata', 'Fermata'), ('finita', 'Finita'), ('errore', 'Errore')]
    utente = models.CharField(max_length=150, blank=True)
    stato = models.CharField(max_length=10, choices=STATI, default='in_corso', db_index=True)
    unita = models.JSONField(default=list)          # [{"t": "localita"|"anno", "v": ...}, ...]
    idx = models.IntegerField(default=0)            # unità in corso
    pagina = models.IntegerField(default=1)         # prossima pagina dell'unità
    tot_unita = models.IntegerField(default=0)      # risultati dichiarati dal portale per l'unità in corso
    richieste = models.IntegerField(default=0)
    visti = models.IntegerField(default=0)          # registri letti (con i doppioni tra unità)
    nuovi = models.IntegerField(default=0)
    aggiornati = models.IntegerField(default=0)
    errori = models.IntegerField(default=0)         # errori di seguito
    pausa = models.FloatField(default=1.5)
    richiesta_stop = models.BooleanField(default=False)
    import_id = models.IntegerField(null=True, blank=True)
    messaggio = models.CharField(max_length=300, blank=True)
    creata = models.DateTimeField(auto_now_add=True, db_index=True)
    aggiornata = models.DateTimeField(auto_now=True)
    fine = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['-creata']


class RegistroAntenati(models.Model):
    """Un registro del portale Antenati (ark «an_ua…»): catalogo per scegliere cosa scaricare. I campi tipo e anni sono
    ricavati dal testo (antenati_catalogo.analizza); «testo» conserva il testo grezzo per rianalizzarlo senza tornare sul sito."""
    ark = models.CharField(max_length=40, unique=True)
    titolo = models.CharField(max_length=300, blank=True)
    segnatura = models.CharField(max_length=100, blank=True)
    fondo = models.CharField(max_length=300, blank=True)
    localita = models.CharField(max_length=150, blank=True, db_index=True)
    conservato = models.CharField(max_length=200, blank=True)
    tipo = models.CharField(max_length=20, blank=True)
    anno_da = models.SmallIntegerField(null=True, blank=True)
    anno_a = models.SmallIntegerField(null=True, blank=True)
    tot_pagine = models.IntegerField(null=True, blank=True)
    manifest = models.CharField(max_length=200, blank=True)   # link diretto (IIIF) al registro: si ricava aprendo la pagina del registro
    testo = models.CharField(max_length=500, blank=True)
    import_id = models.IntegerField(null=True, blank=True)
    creato = models.DateTimeField(auto_now_add=True)
    aggiornato = models.DateTimeField(auto_now=True)

    class Meta:
        indexes = [models.Index(fields=['tipo', 'anno_da'])]


class ControlloPagina(models.Model):
    """Esito del controllo umano della segmentazione di una pagina (fase 8): ok, da risegmentare, nota.
    «risegmenta» è solo un segno: riscrivere le righe cancellerebbe le trascrizioni, quindi non accoda nulla da solo."""
    ESITI = [('ok', 'Ok'), ('risegmenta', 'Da risegmentare'), ('nota', 'Nota')]
    parte_id = models.IntegerField(unique=True)
    esito = models.CharField(max_length=12, choices=ESITI)
    nota = models.TextField(blank=True)
    utente = models.CharField(max_length=150, blank=True)
    aggiornato = models.DateTimeField(auto_now=True)


class Esportazione(models.Model):
    """Una esportazione fatta da elParet (CSV, Excel, Word): chi, cosa, quando. Fase 20 del flusso (registro di fase)."""
    utente = models.CharField(max_length=150, blank=True)
    formato = models.CharField(max_length=10)                     # csv, xlsx, docx
    selezione = models.CharField(max_length=300, blank=True)      # a parole: registro, comune, filtro
    file = models.CharField(max_length=300, blank=True)
    righe = models.IntegerField(null=True, blank=True)
    byte = models.IntegerField(null=True, blank=True)
    creata = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ['-creata']


class Lavoro(models.Model):
    """Registro unico dei lavori di elParet (v13, R3): indice, interesse, campagne, addestramento, lotto.
    Lo storico resta nel database, con data e ora, comune e registro."""
    TIPI = [('indice', 'Indice'), ('interesse', 'Interesse'), ('campagna', 'Campagna Oracolo'),
            ('addestramento', 'Addestramento'), ('lotto', 'Lotto'), ('riavvio', 'Riavvio totale')]
    STATI = [('in_corso', 'In corso'), ('fatto', 'Fatto'), ('errore', 'Errore'), ('interrotto', 'Interrotto')]
    tipo = models.CharField(max_length=20, choices=TIPI)
    stato = models.CharField(max_length=12, choices=STATI, default='in_corso', db_index=True)
    comune = models.CharField(max_length=200, blank=True)
    registro = models.CharField(max_length=300, blank=True)
    utente = models.CharField(max_length=150, blank=True)
    dispositivo = models.CharField(max_length=30, blank=True)
    riferimento = models.CharField(max_length=60, blank=True)   # es. gruppo di addestramento
    inizio = models.DateTimeField(auto_now_add=True, db_index=True)
    fine = models.DateTimeField(null=True, blank=True)
    messaggio = models.TextField(blank=True)

    class Meta:
        ordering = ['-inizio']

    def durata_secondi(self):
        if not self.fine:
            return None
        return int((self.fine - self.inizio).total_seconds())


class StatoPagina(models.Model):
    """Quando ogni fase di una pagina è stata fatta, nell'ordine della catena: segmentazione, pulizia,
    trascrizione, indice. Il controllo periodico (coerenza.py) confronta questi istanti e rimette in coda
    le fasi a valle di una fase più recente."""
    parte = models.OneToOneField('core.DocumentPart', on_delete=models.CASCADE, related_name='+')
    segmentata_il = models.DateTimeField(null=True, blank=True)
    pulita_il = models.DateTimeField(null=True, blank=True)
    pulita_con = models.CharField(max_length=10, blank=True)       # firma delle opzioni usate per la pulizia
    trascritta_il = models.DateTimeField(null=True, blank=True)
    indicizzata_il = models.DateTimeField(null=True, blank=True)
    aggiornato = models.DateTimeField(auto_now=True)


class PrioritaRegistro(models.Model):
    """Priorità di un singolo registro: eccezione alla priorità del comune. Vale la più alta delle due."""
    documento = models.OneToOneField('core.Document', on_delete=models.CASCADE, related_name='+')
    priorita = models.CharField(max_length=10, default='normale')   # normale, alta, massima


class RunIndice(models.Model):
    """Un run di indicizzazione su un registro: inizio, fine ed esito. Se resta «in corso», il run è caduto a metà."""
    documento = models.ForeignKey('core.Document', on_delete=models.CASCADE, related_name='+')
    inizio = models.DateTimeField()
    fine = models.DateTimeField(null=True, blank=True)
    esito = models.CharField(max_length=12, default='in corso')   # in corso, completato
    creati = models.IntegerField(default=0)
    manuali = models.IntegerField(default=0)
    rimossi = models.IntegerField(default=0)


class TitoloFirma(models.Model):
    """Una parola che indica il titolo di chi firma (arcip, delegat…). Nel database, non nel codice: l'indicizzazione
    aggiunge i candidati nuovi, che restano in attesa finché un umano non li approva. Le confidenze vengono dall'OCR."""
    parola = models.CharField(max_length=60, unique=True)     # radice minuscola, cercata come parte di parola
    titolo = models.CharField(max_length=60)                  # arciprete, delegato, parroco…
    stato = models.CharField(max_length=12, default='candidato', db_index=True)   # candidato, approvato, scartato
    occorrenze = models.IntegerField(default=0)
    confidenza = models.FloatField(null=True, blank=True)     # media dell'OCR sulle righe dove compare
    primo_registro = models.CharField(max_length=200, blank=True)
    ultimo_registro = models.CharField(max_length=200, blank=True)
    esempi = models.TextField(blank=True)                     # JSON: [{riga, testo, conf}] dove la parola compare, per leggere la striscia
    creato = models.DateTimeField(auto_now_add=True)


class TitoloRegistro(models.Model):
    """Il titolo dominante di un registro (quello che lo scrittore usa in quel registro), con la quota."""
    registro = models.CharField(max_length=200, unique=True)
    titolo = models.CharField(max_length=60, blank=True)
    quota = models.IntegerField(default=0)
    aggiornato = models.DateTimeField(auto_now=True)


class ChiamataOracolo(models.Model):
    """Una chiamata all'Oracolo temporaneo Gemini (Vertex AI): token e costo stimato, per il tetto di spesa e la pagina dei costi."""
    quando = models.DateTimeField(auto_now_add=True, db_index=True)
    funzione = models.CharField(max_length=20)          # correzione / pagina / tabella / confronto
    profilo = models.CharField(max_length=10)           # flash / pro
    modello = models.CharField(max_length=80)
    parte = models.IntegerField(null=True, blank=True)  # DocumentPart, se la chiamata riguarda una pagina
    token_ingresso = models.IntegerField(default=0)
    token_uscita = models.IntegerField(default=0)       # comprende i token di ragionamento
    token_ragionamento = models.IntegerField(default=0)
    costo_eur = models.DecimalField(max_digits=10, decimal_places=5, default=0)
    secondi = models.FloatField(default=0)
    esito = models.CharField(max_length=20)             # ok / errore / scartata
    errore = models.CharField(max_length=500, blank=True)


class Verifica(models.Model):
    """Una lettura fatta sull'immagine (da Claude o a mano) che corregge un evento: i campi cambiati, i valori di prima e le note.
    L'evento diventa «corretto a mano» e l'indicizzazione automatica non lo tocca più."""
    evento = models.ForeignKey(Evento, on_delete=models.CASCADE, related_name='verifiche')
    campi = models.JSONField(default=dict)              # campi corretti, come inviati
    prima = models.JSONField(default=dict)              # valori sostituiti, per poter tornare indietro
    note = models.TextField(blank=True)
    autore = models.CharField(max_length=100, blank=True)   # es. claude
    data = models.CharField(max_length=30, blank=True)      # data dichiarata dall'autore
    creato = models.DateTimeField(auto_now_add=True)
    oracolo = models.CharField(max_length=30, blank=True)   # claude (lettura d'oracolo verificata sull'immagine)
    # [{campo, letto, corretto, motivo, certezza, nota, line_id, bbox}] — una voce per campo corretto
    correzioni = models.JSONField(default=list)


CERTEZZE_LEGAME = ['documentato', 'dedotto', 'ipotesi']     # vuoto = importato da MyHeritage, da valutare


class PersonaAlbero(models.Model):
    """Una persona dell'albero di famiglia, dentro elParet (archivio di riferimento; MyHeritage resta per Smart Match e DNA).
    Le date si tengono due volte: il testo originale (GEDCOM o atto: «anni dicianove mesi quattro») e la forma normalizzata."""
    cognome = models.CharField(max_length=200, blank=True, db_index=True)
    nomi = models.CharField(max_length=300, blank=True)
    sesso = models.CharField(max_length=1, blank=True)
    nascita = models.CharField(max_length=200, blank=True)  # testo originale della data
    nascita_data = models.DateField(null=True, blank=True)
    nascita_anno = models.IntegerField(null=True, blank=True, db_index=True)
    nascita_luogo = models.CharField(max_length=300, blank=True)
    morte = models.CharField(max_length=200, blank=True)
    morte_data = models.DateField(null=True, blank=True)
    morte_anno = models.IntegerField(null=True, blank=True)
    morte_luogo = models.CharField(max_length=300, blank=True)
    professione = models.CharField(max_length=300, blank=True)
    domicilio = models.CharField(max_length=300, blank=True)   # contrada / residenza
    soprannome = models.CharField(max_length=200, blank=True)  # detto, per il libro (colonna del capostipite)
    vivente = models.BooleanField(null=True)
    mh_id = models.CharField(max_length=50, blank=True, db_index=True)
    gedcom_id = models.CharField(max_length=50, blank=True, db_index=True)   # @I234567@ del GEDCOM importato
    gedcom_ordine = models.IntegerField(null=True, blank=True)   # posizione nel file: libri.py rompe le parità con quest'ordine
    sincronizzato = models.DateTimeField(null=True, blank=True)  # ultimo import/applica da MyHeritage: dopo, se aggiornato è più
                                                                 # recente, la persona è stata cambiata in elParet
    origine = models.CharField(max_length=20, blank=True)    # myheritage (import) / elparet
    note = models.TextField(blank=True)
    creato = models.DateTimeField(auto_now_add=True)
    aggiornato = models.DateTimeField(auto_now=True)
    # ciclo verso MyHeritage per le persone create in elParet: '' | 'da caricare' | 'caricata'
    stato_mh = models.CharField(max_length=20, blank=True, db_index=True)
    # proprietà dei campi: {campo: {'da': 'elparet', 'fonte': 'doc:pag', 'autore', 'quando'}}. L'import GEDCOM non tocca i campi
    # di proprietà elparet (nemmeno per svuotarli) e scriverli non segna la persona come cambiata in elParet.
    proprieta = models.JSONField(default=dict, blank=True)


class Famiglia(models.Model):
    """Una coppia (anche con un solo partner noto) e i suoi figli."""
    partner1 = models.ForeignKey(PersonaAlbero, null=True, blank=True, on_delete=models.SET_NULL, related_name='famiglie_p1')
    partner2 = models.ForeignKey(PersonaAlbero, null=True, blank=True, on_delete=models.SET_NULL, related_name='famiglie_p2')
    matrimonio = models.CharField(max_length=200, blank=True)   # testo originale della data
    matrimonio_data = models.DateField(null=True, blank=True)
    matrimonio_anno = models.IntegerField(null=True, blank=True)
    matrimonio_luogo = models.CharField(max_length=300, blank=True)
    certezza = models.CharField(max_length=20, blank=True)      # della coppia: documentato / dedotto / ipotesi
    gedcom_id = models.CharField(max_length=50, blank=True, db_index=True)
    origine = models.CharField(max_length=20, blank=True)
    note = models.TextField(blank=True)
    sincronizzato = models.DateTimeField(null=True, blank=True)
    creato = models.DateTimeField(auto_now_add=True)
    aggiornato = models.DateTimeField(auto_now=True)


class FiglioFamiglia(models.Model):
    famiglia = models.ForeignKey(Famiglia, on_delete=models.CASCADE, related_name='figli')
    figlio = models.ForeignKey(PersonaAlbero, on_delete=models.CASCADE, related_name='famiglie_origine')
    certezza = models.CharField(max_length=20, blank=True)      # del legame genitori-figlio
    ordine = models.IntegerField(default=0)
    nota = models.CharField(max_length=500, blank=True)

    class Meta:
        unique_together = ('famiglia', 'figlio')


class NomeAlternativo(models.Model):
    """Una grafia con cui la persona compare (Rossetti scritto Bossetti, Roseti…), un nome da sposata, un soprannome."""
    persona = models.ForeignKey(PersonaAlbero, on_delete=models.CASCADE, related_name='nomi_alternativi')
    cognome = models.CharField(max_length=200, blank=True, db_index=True)
    nomi = models.CharField(max_length=300, blank=True)
    tipo = models.CharField(max_length=30, blank=True)          # atto / sposata / soprannome / altro
    evento = models.ForeignKey(Evento, null=True, blank=True, on_delete=models.SET_NULL, related_name='+')
    nota = models.CharField(max_length=500, blank=True)


class Evidenza(models.Model):
    """La prova di una persona dell'albero: un atto dell'archivio (tipo «atto», con la persona come è scritta nell'atto)
    o un indizio esterno (Smart Match, FamilySearch, Geni, record, fonte: tipo «indizio»)."""
    ETICHETTE = ['atto', 'sm', 'fs', 'geni', 'rec', 'src', 'disc']
    persona = models.ForeignKey(PersonaAlbero, on_delete=models.CASCADE, related_name='evidenze')
    evento = models.ForeignKey(Evento, null=True, blank=True, on_delete=models.SET_NULL, related_name='evidenze')
    persona_atto = models.ForeignKey(Persona, null=True, blank=True, on_delete=models.SET_NULL, related_name='evidenze')
    ruolo = models.CharField(max_length=50, blank=True)         # ruolo nell'atto (Neonato, Padre, Testimone…)
    tipo = models.CharField(max_length=20, default='atto')      # atto / indizio
    certezza = models.CharField(max_length=20, blank=True)      # documentato / dedotto / ipotesi
    etichetta = models.CharField(max_length=10, blank=True)     # atto / sm / fs / geni / rec / src / disc (libro)
    titolo = models.CharField(max_length=300, blank=True)
    url = models.CharField(max_length=500, blank=True)
    testo = models.TextField(blank=True)
    nota = models.TextField(blank=True)
    annullata = models.BooleanField(default=False)              # al posto di cancellare: resta la traccia
    autore = models.CharField(max_length=100, blank=True)
    origine = models.CharField(max_length=20, blank=True)
    creato = models.DateTimeField(auto_now_add=True)


class Ipotesi(models.Model):
    STATI = ['aperta', 'confermata', 'smentita']
    FORZE = ['forte', 'media', 'debole']
    albero = models.ForeignKey(PersonaAlbero, on_delete=models.CASCADE, related_name='ipotesi')
    altre = models.ManyToManyField(PersonaAlbero, blank=True, related_name='ipotesi_altre')   # le altre persone coinvolte
    testo = models.TextField()
    stato = models.CharField(max_length=20, default='aperta')
    motivo = models.TextField(blank=True)
    fonti = models.JSONField(default=list)              # id di eventi, link, citazioni
    contro = models.TextField(blank=True)               # cosa non torna
    decide = models.TextField(blank=True)               # il documento che la conferma o la smentisce
    forza = models.CharField(max_length=10, blank=True)
    nel_libro = models.BooleanField(null=True)          # vuoto = da rivedere (resta nei «Ragionamenti»); sì = sezione «Ipotesi»; no = mai stampata
    ordine = models.PositiveSmallIntegerField(default=0)   # 1, 2, 3… prima delle altre; 0 = per forza
    autore = models.CharField(max_length=100, blank=True)
    creato = models.DateTimeField(auto_now_add=True)
    aggiornato = models.DateTimeField(auto_now=True)


class CollegamentoIndiceAtto(models.Model):
    """Una voce d'indice e l'atto che le corrisponde: la stessa persona scritta da due scrivani diversi."""
    indice = models.ForeignKey(Evento, on_delete=models.CASCADE, related_name='atti_collegati')
    atto = models.ForeignKey(Evento, on_delete=models.CASCADE, related_name='indici_collegati')
    autore = models.CharField(max_length=100, blank=True)
    certezza = models.CharField(max_length=30, blank=True)  # verificato_immagine / dedotto / automatico
    punteggio = models.FloatField(null=True, blank=True)
    nota = models.CharField(max_length=500, blank=True)
    creato = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ('indice', 'atto')


class AliasLettura(models.Model):
    """Decisione su un alias di lettura (grafia letta male → cognome giusto) di un comune: «escluso» quando la grafia è
    anche un cognome vero (Ferraro, Ferrari), «confermato» quando va usato anche se sembra un cognome vero."""
    comune = models.CharField(max_length=200)
    letto = models.CharField(max_length=200)
    giusto = models.CharField(max_length=200)
    stato = models.CharField(max_length=20)               # escluso / confermato
    autore = models.CharField(max_length=100, blank=True)
    nota = models.CharField(max_length=500, blank=True)
    aggiornato = models.DateTimeField(auto_now=True)

    class Meta:
        unique_together = ('comune', 'letto', 'giusto')


class VoceQuaderno(models.Model):
    """Un documento del quaderno di ricerca (era il database dell'artefatto claude.ai): collezione + chiave, dati come erano.
    Le collezioni restano libere (regole, persone, atti, decisioni, ipotesi, dna, fonti, fonti_online, libri_t, …)."""
    collezione = models.CharField(max_length=60, db_index=True)
    chiave = models.CharField(max_length=200)
    dati = models.JSONField(default=dict)
    origine = models.CharField(max_length=20, blank=True)            # artefatto (import) / elparet
    versione_origine = models.IntegerField(null=True, blank=True)
    aggiornato_origine = models.CharField(max_length=40, blank=True)  # updatedAt nell'artefatto
    autore = models.CharField(max_length=100, blank=True)
    archiviata = models.BooleanField(default=False)                   # al posto di cancellare
    creato = models.DateTimeField(auto_now_add=True)
    aggiornato = models.DateTimeField(auto_now=True)
    importato = models.DateTimeField(null=True, blank=True)           # se aggiornato > importato, è stata toccata in elParet

    class Meta:
        unique_together = ('collezione', 'chiave')


# ---------------------------------------------------------------- contatti e richieste (v4 punto 8)
STATI_RICHIESTA = ['proposta', 'in preparazione', 'da inviare', 'inviata', 'risposta', 'chiusa', 'sospesa']
STATI_SOLO_BRUNO = {'inviata', 'risposta', 'chiusa'}     # nessun agente sposta una richiesta oltre «da inviare»


class Contatto(models.Model):
    """Persona o ente a cui si chiede un documento. L'indirizzo dedotto dal formato fa perdere settimane: verificato + fonte."""
    nome = models.CharField(max_length=300)
    tipo = models.CharField(max_length=30, blank=True)        # parrocchia / comune / archivio / ricercatore / altro
    email = models.CharField(max_length=300, blank=True)
    telefono = models.CharField(max_length=100, blank=True)
    indirizzo = models.TextField(blank=True)
    verificato = models.BooleanField(default=False)
    fonte_verifica = models.CharField(max_length=500, blank=True)   # dove è stato verificato l'indirizzo (sito ufficiale, …)
    id_artefatto = models.CharField(max_length=50, blank=True, db_index=True)   # id nella lista contatti dell'artefatto
    note = models.TextField(blank=True)
    autore = models.CharField(max_length=100, blank=True)
    creato = models.DateTimeField(auto_now_add=True)
    aggiornato = models.DateTimeField(auto_now=True)


class Richiesta(models.Model):
    """Una richiesta di documento, che nasce con il PERCHÉ: quale persona o legame dell'albero serve a documentare."""
    chiave = models.CharField(max_length=120, unique=True)       # es. comune_esempio_rossi
    contatto = models.ForeignKey(Contatto, null=True, blank=True, on_delete=models.SET_NULL, related_name='richieste')
    oggetto = models.TextField()
    perche = models.TextField()
    persona = models.ForeignKey(PersonaAlbero, null=True, blank=True, on_delete=models.SET_NULL, related_name='richieste')
    famiglia = models.ForeignKey(Famiglia, null=True, blank=True, on_delete=models.SET_NULL, related_name='richieste')
    stato = models.CharField(max_length=20, default='proposta')
    proposta_da = models.CharField(max_length=100, blank=True)
    evidenza = models.ForeignKey(Evidenza, null=True, blank=True, on_delete=models.SET_NULL, related_name='richieste')
    altre_persone = models.ManyToManyField(PersonaAlbero, blank=True, related_name='richieste_collegate')
    perche_confermato = models.BooleanField(default=True)   # False: perché ricostruito, da verificare (Contattatore/Ricercatore)
    note = models.TextField(blank=True)
    creato = models.DateTimeField(auto_now_add=True)
    aggiornato = models.DateTimeField(auto_now=True)


class StoricoRichiesta(models.Model):
    richiesta = models.ForeignKey(Richiesta, on_delete=models.CASCADE, related_name='storico')
    da_stato = models.CharField(max_length=20, blank=True)
    a_stato = models.CharField(max_length=20)
    autore = models.CharField(max_length=100, blank=True)
    nota = models.TextField(blank=True)
    quando = models.DateTimeField(auto_now_add=True)


class Messaggio(models.Model):
    richiesta = models.ForeignKey(Richiesta, on_delete=models.CASCADE, related_name='messaggi')
    data = models.DateField(null=True, blank=True)
    direzione = models.CharField(max_length=10)               # inviato / ricevuto / bozza
    mezzo = models.CharField(max_length=20, blank=True)       # email / lettera / telefono / di persona / modulo web
    testo = models.TextField(blank=True)
    allegati = models.JSONField(default=list, blank=True)
    thread_gmail = models.CharField(max_length=200, blank=True)
    autore = models.CharField(max_length=100, blank=True)
    creato = models.DateTimeField(auto_now_add=True)


# ---------------------------------------------------------------- coda di lavoro per l'agente del browser (v4 punto 7)
AZIONI_LAVORO = ['crea_persona', 'compila_campo', 'cambia_data', 'aggiungi_nota', 'aggiungi_foto', 'tagga_foto', 'aggiungi_fonte', 'aggiungi_fatto']
STATI_LAVORO = ['da fare', 'in corso', 'fatto', 'fallito', 'annullato']


class LavoroMH(models.Model):
    """Un'istruzione completa per l'agente economico che carica su MyHeritage: non deve decidere niente.
    Fuori dalla coda, sempre: unioni, scollegamenti, cancellazioni (il codice le rifiuta). I cambi di data (cambia_data) li mette
    in coda solo il Ricercatore, con la fonte, senza altre approvazioni (deciso da Bruno il 16/12/2026)."""
    profilo_mh = models.CharField(max_length=50, db_index=True, blank=True)   # vuoto per crea_persona
    persona = models.ForeignKey(PersonaAlbero, null=True, blank=True, on_delete=models.SET_NULL, related_name='lavori')
    mh_id_nuovo = models.CharField(max_length=50, blank=True)   # crea_persona: il profilo creato, riscritto sulla persona
    azione = models.CharField(max_length=30)
    campo = models.CharField(max_length=100, blank=True)
    valore = models.TextField(blank=True)
    foto = models.CharField(max_length=500, blank=True)          # percorso su C: (export elParet) o URL
    istruzioni = models.TextField(blank=True)                    # passi precisi, se servono
    stato = models.CharField(max_length=20, default='da fare')
    esito = models.TextField(blank=True)
    proposto_da = models.CharField(max_length=100, blank=True)
    eseguito_da = models.CharField(max_length=100, blank=True)
    evidenza = models.ForeignKey(Evidenza, null=True, blank=True, on_delete=models.SET_NULL, related_name='lavori')
    data = models.DateTimeField(auto_now_add=True)
    aggiornato = models.DateTimeField(auto_now=True)


# ---------------------------------------------------------------- revisioni dei libri di famiglia
class RevisioneLibro(models.Model):
    """Ogni volta che un libro esce da elParet (stampa, file, PDF): numero progressivo per libro, mai riusato, con i dati di quel
    momento e il PDF. È un registro per controlli futuri: si aggiunge soltanto, non si cancella e si corregge solo la nota
    (le note di prima restano in opzioni['note_prima'])."""
    sid = models.CharField(max_length=80, db_index=True)         # il libro (slug del cognome)
    cognome = models.CharField(max_length=100)
    numero = models.PositiveIntegerField()
    data = models.DateTimeField(auto_now_add=True)
    uscita = models.CharField(max_length=10)                     # stampa | pdf | html
    nota = models.CharField(max_length=300, blank=True)
    opzioni = models.JSONField(default=dict, blank=True)         # viventi nascosti, luoghi, atti, nostra linea
    persone = models.PositiveIntegerField(default=0)
    famiglie = models.PositiveIntegerField(default=0)
    atti = models.PositiveIntegerField(default=0)                # atti citati, non per forza stampati
    impronta = models.CharField(max_length=64)                   # sha256 dei dati del libro
    pdf_impronta = models.CharField(max_length=64, blank=True)   # sha256 del PDF archiviato
    autore = models.CharField(max_length=150, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['sid', 'numero'], name='revisione_libro_unica')]
        ordering = ['sid', 'numero']

    @property
    def nome(self):
        """AAAA.MM.DD_REVXXXX_NOMELIBRO"""
        import re
        import unicodedata
        from django.utils import timezone
        n = unicodedata.normalize('NFKD', self.cognome).encode('ascii', 'ignore').decode().upper()
        return f'{timezone.localtime(self.data):%Y.%m.%d}_REV{self.numero:04d}_{re.sub(r"[^A-Z0-9]+", "-", n).strip("-") or "LIBRO"}'


# ---------------------------------------------------------------- allegati di matrimonio: fascicoli, carte, stato
class Fascicolo(models.Model):
    """Le carte di uno stesso matrimonio in un registro di allegati. Ricostruibile (fascicoli.ricostruisci): non ci si scrive a mano."""
    documento = models.ForeignKey('core.Document', on_delete=models.CASCADE, related_name='+')
    chiave = models.CharField(max_length=40, unique=True)        # doc:prima pagina (48:57; 48:57b se due cominciano lì)
    da_pagina = models.IntegerField()
    a_pagina = models.IntegerField()
    comune = models.CharField(max_length=200, blank=True)
    anno = models.IntegerField(null=True, blank=True, db_index=True)
    sposo_cognome = models.CharField(max_length=200, blank=True)
    sposo_nomi = models.CharField(max_length=300, blank=True)
    sposa_cognome = models.CharField(max_length=200, blank=True)
    sposa_nomi = models.CharField(max_length=300, blank=True)
    persone = models.JSONField(default=dict)                     # {'sposo': [[cognome, nomi], …grafie], 'padre sposo': …}
    certezza = models.CharField(max_length=10)                   # certo / probabile
    motivo = models.CharField(max_length=300, blank=True)
    matrimonio = models.ForeignKey(Evento, null=True, blank=True, on_delete=models.SET_NULL, related_name='fascicoli')
    matrimonio_certezza = models.CharField(max_length=10, blank=True)
    altri_eventi = models.JSONField(default=list)                # pubblicazioni e voci d'indice della stessa coppia
    non_lette = models.JSONField(default=list)                   # pagine del fascicolo mai lette
    senza_carte = models.JSONField(default=list)                 # pagine lette in cui non comincia nessuna carta (spesso continuazioni)
    aggiornato = models.DateTimeField(auto_now=True)


class Carta(models.Model):
    """Quello che il fascicolo aggiunge a un evento «Allegato»: si ricostruisce insieme al fascicolo."""
    evento = models.OneToOneField(Evento, on_delete=models.CASCADE, related_name='carta')
    fascicolo = models.ForeignKey(Fascicolo, null=True, blank=True, on_delete=models.SET_NULL, related_name='carte')
    certezza = models.CharField(max_length=10, blank=True)       # certa / probabile / posizione
    motivo = models.CharField(max_length=300, blank=True)
    tipo = models.CharField(max_length=20, blank=True, db_index=True)   # battesimo / nascita / morte / consenso / pubblicazione / …
    chi = models.CharField(max_length=60, blank=True)            # chi è l'intestatario per la coppia (padre della sposa…); vuoto = non si sa
    ruoli = models.JSONField(default=dict)                       # {'Padre:1': {'di': 'sposo', 'come': …}}; chi manca = non si sa
    luogo = models.CharField(max_length=200, blank=True)         # dove è successo il fatto, com'è scritto
    luogo_norm = models.CharField(max_length=200, blank=True, db_index=True)
    fuori_comune = models.BooleanField(null=True)                # il fatto è di un altro comune; None = luogo non letto
    aggiornato = models.DateTimeField(auto_now=True)


class FoglioDoppio(models.Model):
    """Lo stesso foglio di carta fotografato in più registri, riconosciuto dalle immagini (fogli_doppi.py). Ricostruibile."""
    parte = models.OneToOneField('core.DocumentPart', on_delete=models.CASCADE, related_name='+')
    gruppo = models.IntegerField(db_index=True)                  # la parte più bassa fra le foto dello stesso foglio
    punti = models.IntegerField(default=0)                       # punti dell'immagine in comune
    creato = models.DateTimeField(auto_now_add=True)


STATI_CARTA = ['da guardare', "letta sull'immagine", 'non è dei nostri', 'non leggibile']


class StatoCarta(models.Model):
    """Che cosa ne ha fatto chi l'ha guardata. Legato alla chiave dell'evento, non all'evento: sopravvive alle reindicizzazioni."""
    chiave = models.CharField(max_length=200, unique=True)
    stato = models.CharField(max_length=30, db_index=True)
    motivo = models.TextField(blank=True)
    autore = models.CharField(max_length=100, blank=True)
    impronta = models.CharField(max_length=200, blank=True)      # che carta era: se la lettura cambia, lo si segnala
    storico = models.JSONField(default=list)
    creato = models.DateTimeField(auto_now_add=True)
    aggiornato = models.DateTimeField(auto_now=True)
