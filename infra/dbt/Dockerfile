ARG SPARK_BASE=alpha-lakehouse/spark
FROM ${SPARK_BASE}:local

USER root

RUN set -eux; \
    apt-get update; \
    apt-get install -y --no-install-recommends git; \
    apt-get clean; \
    rm -rf /var/lib/apt/lists/*

RUN pip install --no-cache-dir \
    "dbt-core==1.9.*" \
    "dbt-spark[PyHive]==1.9.*"

ENV PYTHONPATH="${SPARK_HOME}/python:${SPARK_HOME}/python/lib/py4j-0.10.9.7-src.zip"

WORKDIR /workspace/analytics/dbt

ENTRYPOINT ["dbt"]
