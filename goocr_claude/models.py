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
