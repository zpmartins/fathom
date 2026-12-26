FROM node:22-slim AS web
WORKDIR /web
COPY web/package.json web/package-lock.json ./
RUN npm ci
COPY web ./
# the built-in naming styles, which the web app imports (../src from /web)
COPY src/fathom/resources/names /src/fathom/resources/names
RUN npm run build -- --outDir /web-dist

FROM python:3.12-slim

RUN apt-get update \
    && apt-get install -y --no-install-recommends git tzdata \
    && rm -rf /var/lib/apt/lists/*

# pinned (C4/T1); Dependabot proposes newer patch releases
COPY --from=ghcr.io/astral-sh/uv:0.11.32 /uv /uvx /bin/

WORKDIR /app
COPY pyproject.toml uv.lock README.md LICENSE ./
COPY src ./src
COPY --from=web /web-dist ./src/fathom/web/static
RUN uv sync --frozen --no-dev

ENV PATH="/app/.venv/bin:$PATH" \
    FATHOM_HOME=/fathom-home \
    FATHOM_VAULT=/vault \
    FATHOM_CONTAINER=1

# /vault is a bind mount owned by the host user, not by the container user.
RUN git config --system --add safe.directory /vault \
    && useradd --uid 1000 --create-home fathom \
    && mkdir -p /vault /fathom-home \
    && chown fathom /vault /fathom-home

USER 1000
ENTRYPOINT ["fathom"]
CMD ["--help"]
