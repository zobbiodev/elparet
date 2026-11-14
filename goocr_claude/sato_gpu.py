"""elParet: filtro di Sato su GPU per la vettorizzazione delle linee di kraken.

skimage.filters.sato sulla mappa delle baseline costa circa 7 s per pagina, tutti su CPU. Questa versione
replica la stessa costruzione (Hessiana con derivate gaussiane come skimage: sigma/sqrt2, troncamento 8, o 100
se sigma=1; kernel di scipy) su PyTorch. Verificata su due pagine reali: differenza massima ~2e-7 (precisione
dei float), nessun pixel cambia lato della soglia di kraken (0.17). Se la GPU non c'è, si usa il filtro originale."""
import logging

import numpy as np

log = logging.getLogger('goocr')
_ORIGINALE = {}


def sato_gpu(img, sigmas=range(1, 10, 2), black_ridges=False, dev='cuda:0'):
    import torch
    import torch.nn.functional as F
    from scipy.ndimage._filters import _gaussian_kernel1d
    dtype = torch.float32
    x = torch.as_tensor(np.asarray(img), dtype=dtype, device=dev)
    if not black_ridges:
        x = -x
    out = torch.zeros_like(x)

    def gconv(t, ordine_r, ordine_c, sig, raggio):
        kr = torch.as_tensor(_gaussian_kernel1d(sig, ordine_r, raggio), dtype=dtype, device=dev)
        kc = torch.as_tensor(_gaussian_kernel1d(sig, ordine_c, raggio), dtype=dtype, device=dev)
        t = t[None, None]
        t = F.conv2d(t, kr.view(1, 1, -1, 1), padding=(raggio, 0))
        t = F.conv2d(t, kc.view(1, 1, 1, -1), padding=(0, raggio))
        return t[0, 0]

    for s in sigmas:
        sig = s / np.sqrt(2)
        raggio = int((8 if s > 1 else 100) * sig + 0.5)
        g_r = gconv(x, 1, 0, sig, raggio)
        g_c = gconv(x, 0, 1, sig, raggio)
        hrr = gconv(g_r, 1, 0, sig, raggio)
        hrc = gconv(g_r, 0, 1, sig, raggio)
        hcc = gconv(g_c, 0, 1, sig, raggio)
        lam = (hrr + hcc) / 2 + torch.sqrt(((hrr - hcc) / 2) ** 2 + hrc ** 2)
        out = torch.maximum(out, (s ** 2) * torch.clamp(lam, min=0))
    return out.cpu().numpy()


def _gpu_vett():
    """La fase 1b (Sato) segue la sua scelta in Impostazioni: auto, gpu o cpu."""
    try:
        from .gpu import usa_gpu
        return usa_gpu('vett')
    except Exception:
        return True


def installa():
    """Sostituisce skimage.filters.sato con la versione su GPU, solo per la modalità 'constant' a 2 dimensioni."""
    try:
        import skimage.filters as sf
        import torch
        from scipy.ndimage._filters import _gaussian_kernel1d  # noqa: F401  (serve alla versione GPU)
    except Exception:
        return False
    if getattr(sf.sato, '_elparet_gpu', False):
        return True
    _ORIGINALE['sato'] = sf.sato

    def sato(image, sigmas=range(1, 10, 2), black_ridges=True, mode='reflect', cval=0):
        if mode == 'constant' and np.ndim(image) == 2 and torch.cuda.is_available() and _gpu_vett():
            try:
                return sato_gpu(image, sigmas=sigmas, black_ridges=black_ridges).astype(np.float32)
            except Exception:
                log.exception('goocr: sato su GPU non riuscito, uso la versione su CPU')
        return _ORIGINALE['sato'](image, sigmas=sigmas, black_ridges=black_ridges, mode=mode, cval=cval)

    sato._elparet_gpu = True
    sf.sato = sato
    return True
