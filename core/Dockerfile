FROM python:3.10-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY core/pyproject.toml ./
COPY core/remelec_core ./remelec_core
COPY shared/contracts/schemas/lab-manifest.schema.json /app/lab-manifest.schema.json
RUN pip install --no-cache-dir . gunicorn==23.0.0 && mkdir /data
EXPOSE 8000
HEALTHCHECK --interval=5s --timeout=3s --start-period=10s --retries=6 \
  CMD python -c "from urllib.request import urlopen; urlopen('http://127.0.0.1:8000/api/v1/health', timeout=2).read()"
CMD ["gunicorn", "--bind", "0.0.0.0:8000", "--workers", "2", "remelec_core.runtime:create_app_from_env()"]
