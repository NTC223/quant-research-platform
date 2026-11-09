FROM docker:27-cli AS docker-cli

FROM apache/airflow:slim-3.3.1-python3.11

ARG AIRFLOW_VERSION=3.3.1
ARG PYTHON_VERSION=3.11

USER airflow

RUN pip install --no-cache-dir \
    --constraint "https://raw.githubusercontent.com/apache/airflow/constraints-${AIRFLOW_VERSION}/constraints-${PYTHON_VERSION}.txt" \
    "pyiceberg[hive]" "pyarrow" "pytest" "polars>=1.0" "numpy" \
    "python-dotenv>=1.0.1" "boto3>=1.34.0" \
    "apache-airflow-providers-postgres" "apache-airflow-providers-celery" "redis" \
    "apache-airflow-providers-fab"

USER root

COPY --from=docker-cli /usr/local/bin/docker /usr/local/bin/docker

RUN set -eux; \
    unset PYTHONPATH; \
    python3 -m venv /opt/dbt-venv; \
    /opt/dbt-venv/bin/pip install --no-cache-dir --upgrade pip; \
    /opt/dbt-venv/bin/pip install --no-cache-dir \
        "dbt-core==1.9.*" \
        "dbt-spark[PyHive]==1.9.*"; \
    /opt/dbt-venv/bin/pip check; \
    chown -R airflow:root /opt/dbt-venv

RUN set -eux; \
    { \
        echo '#!/usr/bin/env bash'; \
        echo '# Chạy dbt trong venv riêng, tách khỏi thư viện của Airflow'; \
        echo 'exec env -u PYTHONPATH PYTHONNOUSERSITE=1 /opt/dbt-venv/bin/dbt "$@"'; \
    } > /usr/local/bin/dbt; \
    chmod +x /usr/local/bin/dbt

USER airflow

RUN python3 -c "import site; print(site.getusersitepackages())" > /tmp/usersite.txt \
    && printf '/workspace\n/workspace/packages\n' > "$(cat /tmp/usersite.txt)/workspace.pth" \
    && rm /tmp/usersite.txt
