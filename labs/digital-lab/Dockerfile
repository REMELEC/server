FROM python:3.10-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    DIGITAL_LAB_DATABASE=/data/digital-lab.sqlite3

WORKDIR /opt/digital-lab
COPY pyproject.toml README.md ./
COPY src ./src
RUN python -m pip install --no-cache-dir .

RUN mkdir -m 700 -p /data && chown -R 10001:10001 /data /opt/digital-lab
USER 10001:10001
EXPOSE 8080
HEALTHCHECK --interval=30s --timeout=3s --start-period=10s --retries=3 \
  CMD python -c "from urllib.request import urlopen; urlopen('http://127.0.0.1:8080/api/v1/health', timeout=2).read()"
CMD ["digital-lab", "serve", "--host", "0.0.0.0", "--port", "8080"]
