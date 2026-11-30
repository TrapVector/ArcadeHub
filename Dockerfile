# One image for the Cloud Run service and its jobs (docs/deploy.md).
#   service:  the default command, the MCP server on 0.0.0.0:$PORT
#   job:      --command hub --args migrate (later: sync <source>)
# Base image pinned by digest; Python 3.12 as in pyproject.toml. uv as in CI.

FROM python:3.12-slim-bookworm@sha256:44cf1793efa7c7a476bb0f2cff81443f4a072c90c1cb127e2924933daa3e8c64 AS build
RUN pip install --no-cache-dir --root-user-action=ignore uv==0.11.32
ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never
WORKDIR /app
# Dependencies first, so code changes don't reinstall them.
COPY pyproject.toml uv.lock README.md ./
RUN uv sync --frozen --no-dev --no-install-project
COPY src ./src
COPY migrations ./migrations
# Editable install: hub migrate finds migrations/ next to src/ (db/migrate.py).
RUN uv sync --frozen --no-dev

FROM python:3.12-slim-bookworm@sha256:44cf1793efa7c7a476bb0f2cff81443f4a072c90c1cb127e2924933daa3e8c64
RUN useradd --system --uid 10001 --no-create-home arcadehub
WORKDIR /app
COPY --from=build --chown=root:root /app /app
ENV PATH=/app/.venv/bin:$PATH \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1
USER arcadehub
# Cloud Run sets PORT and needs 0.0.0.0 (container contract).
CMD ["sh", "-c", "exec python -m arcadehub.server --host 0.0.0.0 --port \"${PORT:-8080}\""]
