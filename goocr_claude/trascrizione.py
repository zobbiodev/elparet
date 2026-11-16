"""elParet: trascrizione di una pagina con UNA chiamata a kraken invece di una per riga.

eScriptorium 1.0 (`DocumentPart.transcribe`) costruisce una `Segmentation` di una riga sola e chiama `predict`
per ogni riga: ogni chiamata riapre il lavoro sull'immagine. Misurato il 16/11/2026 su una pagina da 42 righe
(worker al lavoro, CPU): riga per riga 36,6 s; una sola Segmentation con tutte le righe 12,8 s, con 42 testi su
42 identici e i record nell'ordine delle righe. Batch > 1 e worker per riga sono stati più lenti e cambiano il testo
(padding): qui si usa batch 1, zero worker, cioè lo stesso calcolo di eScriptorium fatto una volta sola.

Il metodo sotto è la copia di `DocumentPart.transcribe` con la sola differenza della chiamata unica; se il numero
di record non coincide con le righe, torna al metodo originale per quella pagina. Si installa nei worker da
`fasi_segmentazione.installa()`.
"""
import logging
from statistics import mean

log = logging.getLogger('goocr')
_ORIGINALE = {}


def transcribe_unica(self, model, transcription, text_direction=None, user=None):
    from django.db.models import Avg
    from kraken.configs import RecognitionInferenceConfig
    from kraken.containers import BaselineLine, Segmentation
    from kraken.tasks import RecognitionTaskModel
    from PIL import Image
    from core.models import LineTranscription

    recognizer = RecognitionTaskModel.load_model(model.file.path)
    lines = [l for l in self.lines.all() if l.baseline]
    text_direction = (text_direction
                      or (self.document.main_script and self.document.main_script.text_direction)
                      or 'horizontal-lr')
    if (self.document.main_script
            and self.document.main_script.text_direction in ('horizontal-rl', 'vertical-rl')):
        reorder = 'R'
    else:
        reorder = 'L'
    seg = Segmentation(type='baselines', imagename='/dummy.png', text_direction=text_direction, script_detection=False,
                       lines=[BaselineLine(id=str(l.pk), baseline=l.baseline, boundary=l.mask, language=None) for l in lines],
                       language=None)
    rec_config = RecognitionInferenceConfig(accelerator='cpu', bidi_reordering=reorder, num_line_workers=0)
    with Image.open(self.image.file.name) as im:
        records = list(recognizer.predict(im=im, segmentation=seg, config=rec_config)) if lines else []
    if len(records) != len(lines):
        log.warning('goocr: trascrizione unica: %s record per %s righe (pagina %s): uso il metodo originale', len(records), len(lines), self.pk)
        return _ORIGINALE['transcribe'](self, model, transcription, text_direction=text_direction, user=user)

    line_confidences = []
    created = True
    for line, pred in zip(lines, records):
        lt, created = LineTranscription.objects.get_or_create(line=line, transcription=transcription)
        if not created:
            lt.new_version()
        lt.version_author = user and user.username or ''
        lt.version_source = 'kraken:' + model.name
        lt.content = pred.prediction
        lt.graphs = [{'c': letter, 'poly': poly, 'confidence': float(confidence)}
                     for letter, poly, confidence in zip(pred.prediction, pred.cuts, pred.confidences)]
        if lt.graphs:
            line_avg_confidence = mean([g['confidence'] for g in lt.graphs if 'confidence' in g])
            lt.avg_confidence = line_avg_confidence
            line_confidences.append(line_avg_confidence)
        lt.save()
    if line_confidences:
        avg_line_confidence = mean(line_confidences)
        if not self.max_avg_confidence or avg_line_confidence > self.max_avg_confidence:
            self.max_avg_confidence = avg_line_confidence
    self.workflow_state = self.WORKFLOW_STATE_TRANSCRIBING
    self.calculate_progress()
    self.save()
    if line_confidences and not created:
        lines_with_confidence = transcription.linetranscription_set.filter(avg_confidence__isnull=False)
        transcription.avg_confidence = lines_with_confidence.aggregate(avg=Avg('avg_confidence')).get('avg')
        transcription.save()
    elif line_confidences:
        transcription.avg_confidence = avg_line_confidence
        transcription.save()


def installa():
    """Sostituisce DocumentPart.transcribe (una volta per processo). Si spegne con ELPARET_TRASCRIZIONE_UNICA=0."""
    import os
    if os.getenv('ELPARET_TRASCRIZIONE_UNICA', '1') == '0' or 'transcribe' in _ORIGINALE:
        return False
    from core.models import DocumentPart
    _ORIGINALE['transcribe'] = DocumentPart.transcribe
    DocumentPart.transcribe = transcribe_unica
    log.info('goocr: trascrizione con una sola chiamata a kraken per pagina attiva')
    return True
