# remelec-lab: the REMELEC analog-electronics experiment (labdiscoverylib application, validator, simulator).
# Build context: server/ (see compose.yaml).
FROM python:3.10-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    NGSPICE=ngspice

RUN apt-get update \
    && apt-get install -y --no-install-recommends ngspice \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --system --uid 10004 --create-home lab

WORKDIR /app
COPY labs/remelec-analog/requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -r requirements.txt

COPY labs/remelec-analog/remelec/ /app/remelec/
COPY labs/remelec-analog/remelec_lab/ /app/remelec_lab/
COPY labs/remelec-analog/config/ /app/config/
COPY labs/remelec-analog/practices/ /app/practices/
COPY labs/remelec-analog/wsgi.py /app/wsgi.py
COPY theme/remelec/assets/logo/remelec-logo.png /app/remelec_lab/static/remelec-logo.png
# Browser simulation engine (ngspice in WebAssembly, pinned and checked against its npm integrity), then every text
# static file precompressed: the server sends .gz files as they are (remelec_lab/assets.py).
COPY labs/remelec-analog/tools/fetch_engine.py labs/remelec-analog/tools/precompress.py /app/tools/
RUN python /app/tools/fetch_engine.py --dest /app/remelec_lab/static/vendor \
    && python /app/tools/precompress.py /app/remelec_lab/static
RUN mkdir -p /srv/static && chown -R lab:lab /app /srv/static

USER lab
EXPOSE 5000
# the static files go to the volume Caddy serves (/lab/static/*), then the application starts
CMD ["sh", "-c", "python -m remelec_lab.publish_static /srv/static && exec gunicorn --workers 2 --threads 8 --timeout 60 --bind 0.0.0.0:5000 wsgi:app"]
