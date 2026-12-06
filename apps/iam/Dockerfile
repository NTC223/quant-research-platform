# syntax=docker/dockerfile:1
FROM python:3.11-slim

WORKDIR /app

COPY pyproject.toml ./
COPY iam ./iam
RUN --mount=type=cache,target=/root/.cache/pip \
    pip install --timeout 300 --retries 5 \
      --trusted-host pypi.org --trusted-host files.pythonhosted.org \
      .

RUN useradd --create-home --uid 1000 appuser
USER 1000

EXPOSE 8000

CMD ["uvicorn", "--factory", "iam.main:app_factory", "--host", "0.0.0.0", "--port", "8000"]
