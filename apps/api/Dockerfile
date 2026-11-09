# syntax=docker/dockerfile:1
FROM python:3.11-slim

WORKDIR /app

COPY apps/api/pyproject.toml apps/api/README.md ./

RUN --mount=type=cache,target=/root/.cache/pip \
    pip install --timeout 300 --retries 5 \
      --trusted-host pypi.org --trusted-host files.pythonhosted.org \
      .

COPY packages/alpha_dsl /packages/alpha_dsl
RUN useradd --create-home --uid 1000 appuser

ENV PYTHONPATH=/packages

USER appuser

HEALTHCHECK --interval=30s --timeout=3s --retries=3 --start-period=10s \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:8000/api/v1/health').read()" || exit 1

EXPOSE 8000

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
