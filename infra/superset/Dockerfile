FROM apache/superset:6.1.0

USER root

RUN uv pip install --python /app/.venv/bin/python --no-cache \
      "trino[sqlalchemy]==0.340.0" \
      "authlib==1.9.6" \
      "psycopg2-binary==2.9.13"

USER superset
