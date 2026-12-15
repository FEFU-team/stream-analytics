FROM apache/superset:4.1.2
USER root
RUN pip install --no-cache-dir clickhouse-connect==0.8.18
COPY start.sh /app/start.sh
COPY superset_config.py /app/superset_config.py
ENV SUPERSET_CONFIG_PATH=/app/superset_config.py
USER superset
CMD ["bash", "/app/start.sh"]
