FROM python:3.10-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

RUN useradd --system --uid 10003 --create-home adapter
WORKDIR /app
COPY adapter/requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -r requirements.txt
COPY adapter/app.py adapter/mqtt_gateway.py adapter/alerts.py adapter/run.py /app/
RUN chown -R adapter:adapter /app

USER adapter
EXPOSE 8081
CMD ["gunicorn", "--workers", "1", "--threads", "8", "--bind", "0.0.0.0:8081", "run:app"]