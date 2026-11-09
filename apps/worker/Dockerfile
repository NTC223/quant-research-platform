FROM python:3.11-slim AS builder

WORKDIR /app

RUN pip install --no-cache-dir uv

COPY pyproject.toml README.md ./

RUN uv pip install --system --no-cache .

COPY . .

FROM python:3.11-slim

WORKDIR /app

COPY --from=builder /usr/local/lib/python3.11/site-packages /usr/local/lib/python3.11/site-packages
COPY --from=builder /usr/local/bin /usr/local/bin
COPY --from=builder /app/app ./app
COPY --from=builder /app/pyproject.toml ./
COPY --from=builder /app/README.md ./

ENV PYTHONPATH=/app:/packages

USER 1000

CMD ["python", "-m", "app.main"]
