FROM ghcr.io/astral-sh/uv:0.9.28 AS uv

FROM python:3.13-slim AS base
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_PROJECT_ENVIRONMENT=/opt/venv \
    PATH="/opt/venv/bin:$PATH"
WORKDIR /app
COPY --from=uv /uv /uvx /usr/local/bin/
COPY pyproject.toml uv.lock ./

FROM base AS development
RUN uv sync --frozen --no-install-project
COPY . .
CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000", "--reload"]

FROM base AS production
RUN uv sync --frozen --no-install-project --no-dev && \
    useradd --create-home --uid 10001 appuser
COPY --chown=appuser:appuser main.py alembic.ini ./
COPY --chown=appuser:appuser app ./app
COPY --chown=appuser:appuser alembic ./alembic
USER appuser
EXPOSE 8000
CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "2"]
