FROM eclipse-mosquitto:2.0.22

COPY --chown=mosquitto:mosquitto broker/mosquitto.conf /mosquitto/config/mosquitto.conf
COPY --chown=mosquitto:mosquitto broker/acl /mosquitto/config/acl
COPY broker/entrypoint.sh /remelec-entrypoint.sh
RUN mkdir -p /mosquitto/config/conf.d /mosquitto/secrets \
    && chown mosquitto:mosquitto /mosquitto/config/conf.d /mosquitto/secrets \
    && chmod 0700 /mosquitto/secrets \
    && chmod 0755 /remelec-entrypoint.sh \
    && chmod 0644 /mosquitto/config/mosquitto.conf \
    && chmod 0600 /mosquitto/config/acl
ENTRYPOINT ["/remelec-entrypoint.sh"]
CMD ["/usr/sbin/mosquitto", "-c", "/mosquitto/config/mosquitto.conf"]
