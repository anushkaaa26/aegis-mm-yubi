# syntax=docker/dockerfile:1.7
FROM python:3.12.7-slim-bookworm@sha256:60d9996b6a8a3689d36db740b49f4327be3be09a21122bd02fb8895abb38b50d AS base

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONHASHSEED=0 \
    OMP_NUM_THREADS=1 \
    OPENBLAS_NUM_THREADS=1 \
    MKL_NUM_THREADS=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy

WORKDIR /app

COPY --from=ghcr.io/astral-sh/uv:0.5.11 /uv /usr/local/bin/uv

FROM base AS runtime
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project
COPY config ./config
COPY src ./src
RUN uv sync --frozen --no-dev
RUN useradd -m -u 1000 aegis && mkdir -p /app/report /app/bench && chown -R aegis:aegis /app
USER aegis
ENV PATH="/app/.venv/bin:$PATH"
CMD ["aegis", "run"]

FROM base AS test
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --extra dev --no-install-project
COPY config ./config
COPY src ./src
COPY tests ./tests
RUN uv sync --frozen --extra dev
ENV PATH="/app/.venv/bin:$PATH"
CMD ["pytest"]
