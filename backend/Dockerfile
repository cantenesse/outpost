# One Dockerfile for every environment. `dev` and `prod` share the same base image and
# the same locked dependencies; they differ only in dev tooling and in whether the source
# is baked in (prod) or bind-mounted (dev). The same image runs the `api` and `monitor`
# services; `arp-scan` is what the monitor scans with, and `ping` and `snmp` are for the WAN
# module.
FROM python:3.14-slim AS base
# The prod image runs as a non-root user, which gets no capabilities of its own; the file
# capability lets arp-scan and ping open their raw sockets when the container is given NET_RAW.
RUN apt-get update \
    && apt-get install -y --no-install-recommends arp-scan iputils-ping snmp libcap2-bin \
    && setcap cap_net_raw+ep "$(command -v arp-scan)" \
    && setcap cap_net_raw+ep "$(readlink -f "$(command -v ping)")" \
    && apt-get purge -y libcap2-bin \
    && rm -rf /var/lib/apt/lists/*
COPY --from=ghcr.io/astral-sh/uv:0.12.5 /uv /usr/local/bin/uv
ENV UV_PROJECT_ENVIRONMENT=/opt/venv \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    PATH=/opt/venv/bin:$PATH \
    PYTHONUNBUFFERED=1
WORKDIR /srv/backend
COPY pyproject.toml uv.lock ./

FROM base AS dev
RUN uv sync --frozen --no-install-project
CMD ["sh", "-c", "alembic upgrade head && python -m app.dev_seed && uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload --reload-dir app"]

FROM base AS prod
RUN uv sync --frozen --no-install-project --no-dev
COPY . .
RUN useradd --system --no-create-home app
USER app
CMD ["sh", "-c", "alembic upgrade head && uvicorn app.main:app --host 0.0.0.0 --port 8000"]
