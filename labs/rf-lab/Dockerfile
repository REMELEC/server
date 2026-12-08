FROM python:3.10-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    RF_LAB_HOST=127.0.0.1 \
    RF_LAB_PORT=8086 \
    RF_LAB_DATABASE=/data/rf-lab.sqlite3

WORKDIR /app
COPY pyproject.toml README.md ./
COPY src ./src
RUN pip install --no-cache-dir . \
    && mkdir -p /data \
    && useradd --system --uid 10001 --home-dir /nonexistent rf-lab \
    && chown -R rf-lab:rf-lab /data

USER 10001:10001
EXPOSE 8086
VOLUME ["/data"]
HEALTHCHECK --interval=30s --timeout=3s --start-period=5s --retries=3 \
  CMD python -c "from urllib.request import urlopen; urlopen('http://127.0.0.1:8086/api/v1/health', timeout=2).read()"
CMD ["rf-lab", "serve"]
