# syntax=docker/dockerfile:1
FROM python:3.12-slim AS base
WORKDIR /app
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=/app/src
ENV UV_SYSTEM_PYTHON=1 UV_HTTP_TIMEOUT=600 UV_CONCURRENT_DOWNLOADS=4 UV_LINK_MODE=copy
RUN pip install --no-cache-dir uv==0.9.2

# retrieve the versioned dataset from the DVC storage packaged in the repository
FROM base AS data
RUN --mount=type=cache,target=/root/.cache/uv uv pip install dvc==3.67.1
COPY .dvc/config .dvc/config
COPY data/nvda.csv.dvc data/
COPY dvc-storage/ dvc-storage/
RUN dvc config core.no_scm true && dvc config core.analytics false && dvc pull

FROM base AS runtime
COPY requirements.txt ./
RUN --mount=type=cache,target=/root/.cache/uv uv pip install -r requirements.txt
ENV DATASET_PATH=/data/nvda.csv MODEL_DIR=/models STATE_DIR=/state EVIDENCE_PATH=/evidence
ENV MLFLOW_TRACKING_URI=sqlite:////models/mlflow.db MLFLOW_ARTIFACT_ROOT=file:///models/mlartifacts
COPY src/ src/
COPY scripts/ scripts/
COPY --from=data /app/data/nvda.csv /data/nvda.csv
RUN useradd --system --uid 10001 --create-home app && mkdir /models /state /evidence && chown app /models /state /evidence
USER app
EXPOSE 8000
CMD ["uvicorn", "nvda.api:app", "--host", "0.0.0.0", "--port", "8000"]

FROM runtime AS test
USER root
COPY requirements-test.txt pyproject.toml ./
RUN --mount=type=cache,target=/root/.cache/uv uv pip install -r requirements-test.txt
COPY tests/ tests/
USER app
CMD ["pytest"]
