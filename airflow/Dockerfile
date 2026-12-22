FROM apache/airflow:3.1.3-python3.12

# dbt gets its own environment: its dependencies clash with Airflow's.
USER root
RUN python -m venv /opt/dbt && chown airflow:0 /opt/dbt -R
USER airflow
RUN /opt/dbt/bin/pip install --no-cache-dir "dbt-core>=1.10,<1.11" "dbt-postgres>=1.9,<1.11"

COPY --chown=airflow:0 pyproject.toml README.md /opt/paperpulse/
COPY --chown=airflow:0 paperpulse /opt/paperpulse/paperpulse
RUN pip install --no-cache-dir "/opt/paperpulse[warehouse]"

COPY --chown=airflow:0 warehouse /opt/paperpulse/warehouse
# Group-writable, so the container also works under another user id.
RUN mkdir -p /opt/paperpulse/digests && chmod -R g+w /opt/paperpulse
COPY --chown=airflow:0 airflow/dags /opt/airflow/dags
