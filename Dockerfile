FROM python:3.10-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

RUN useradd --system --uid 10001 --create-home app \
    && mkdir -p /data \
    && chown app:app /data

WORKDIR /opt/remelec
COPY constraints.txt /tmp/constraints.txt
RUN pip install --no-cache-dir --constraint /tmp/constraints.txt "labdiscoveryengine==0.6.0"
# LDE 0.6.0 compiles FontAwesome's CSS into static/gen/fontawesome/css but does not ship the webfonts that CSS points
# to (../webfonts): copy them there, or the icons' fonts answer 404
RUN L=/usr/local/lib/python3.10/site-packages/labdiscoveryengine/static \
    && mkdir -p $L/gen/fontawesome \
    && cp -r $L/node_modules/@fortawesome/fontawesome-free/webfonts $L/gen/fontawesome/webfonts
RUN mkdir -p /usr/local/lib/python3.10/site-packages/labdiscoveryengine/static/.webassets-cache \
    && chown -R app:app \
        /usr/local/lib/python3.10/site-packages/labdiscoveryengine/static/gen \
        /usr/local/lib/python3.10/site-packages/labdiscoveryengine/static/.webassets-cache

    COPY wsgi.py /opt/remelec/wsgi.py
COPY theme/remelec/*.html /usr/local/lib/python3.10/site-packages/labdiscoveryengine/templates/remelec/
COPY theme/remelec/public/ /usr/local/lib/python3.10/site-packages/labdiscoveryengine/templates/remelec/public/
COPY theme/remelec/user/ /usr/local/lib/python3.10/site-packages/labdiscoveryengine/templates/remelec/user/
COPY theme/remelec/assets/ /usr/local/lib/python3.10/site-packages/labdiscoveryengine/static/remelec/
COPY docker-entrypoint.sh /usr/local/bin/docker-entrypoint
RUN chmod 755 /usr/local/bin/docker-entrypoint

USER app
EXPOSE 8080

ENTRYPOINT ["docker-entrypoint"]
CMD ["web"]