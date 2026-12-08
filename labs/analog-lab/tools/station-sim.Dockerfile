# Simulated REMELEC station (tools/station_sim.py). Python 3.13: its ssl module speaks TLS-PSK, like the firmware.
FROM python:3.13-slim
RUN pip install --no-cache-dir paho-mqtt==2.1.0 && useradd --system --uid 10005 station
COPY labs/analog-lab/remelec_lab/station_sim.py /app/station_sim.py
USER root
ENTRYPOINT ["python", "/app/station_sim.py"]
