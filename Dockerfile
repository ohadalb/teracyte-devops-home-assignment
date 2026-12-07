FROM python:3.12-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

# Create a non-root user to run the application.
RUN groupadd --gid 10001 app \
    && useradd --uid 10001 --gid app --create-home --shell /bin/bash app

# Runtime dependencies only (requirements-local.txt adds pytest for host development).
# Copied before the source so this layer is reused until a requirements file changes.
COPY services/api/requirements.txt services/api/requirements.txt
COPY pipelines/steps/preprocess/requirements.txt pipelines/steps/preprocess/requirements.txt
COPY pipelines/steps/ml_infer/requirements.txt pipelines/steps/ml_infer/requirements.txt
COPY pipelines/steps/db_update/requirements.txt pipelines/steps/db_update/requirements.txt
RUN python -m pip install --no-cache-dir \
    -r services/api/requirements.txt \
    -r pipelines/steps/preprocess/requirements.txt \
    -r pipelines/steps/ml_infer/requirements.txt \
    -r pipelines/steps/db_update/requirements.txt

# Only the runtime code. 
COPY services/ services/
COPY pipelines/ pipelines/
COPY scripts/ scripts/
COPY tests/e2e_verify.py tests/e2e_verify.py

# Supplied toy-model helpers (train.py) used by the model handoff gate in the runner.
# The notebook and README are excluded by .dockerignore.
COPY examples/ examples/

# Mount point for the shared data volume. Owned by app so a fresh named volume is writable.
RUN mkdir -p /app/data && chown app:app /app/data

USER app

EXPOSE 8000

CMD ["python", "-m", "uvicorn", "services.api.main:app", "--host", "0.0.0.0", "--port", "8000"]
