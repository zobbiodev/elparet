# Servizio che trasforma il libro di famiglia (HTML già impaginato dal browser) in un PDF navigabile. Nessuna porta esposta.
FROM python:3.12-slim
ENV PLAYWRIGHT_BROWSERS_PATH=/opt/browser PYTHONUNBUFFERED=1
RUN apt-get update && apt-get install -y --no-install-recommends fontconfig libatomic1 fonts-dejavu-core fonts-liberation \
 && pip install --no-cache-dir playwright==1.65.2 pypdf==5.1.0 \
 && playwright install --with-deps --only-shell chromium && rm -rf /var/lib/apt/lists/* \
 && useradd -m servizio
COPY servizio.py /servizio.py
USER servizio
CMD ["python", "/servizio.py"]
