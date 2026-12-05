# One container: FastAPI, the built React dashboard, and OPA on localhost.
FROM node:22-slim AS dashboard
WORKDIR /src/dashboard
COPY dashboard/package.json dashboard/package-lock.json ./
RUN npm ci
COPY dashboard/ ./
RUN npm run build

FROM openpolicyagent/opa:1.20.2-static AS opa

FROM python:3.11-slim
WORKDIR /app
COPY --from=opa /opa /usr/local/bin/opa
COPY --from=ghcr.io/astral-sh/uv:latest /uv /usr/local/bin/uv
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project
COPY agent/ agent/
COPY app/ app/
COPY audit/ audit/
COPY policies/ policies/
COPY scripts/ scripts/
COPY deploy/start.sh deploy/start.sh
COPY --from=dashboard /src/app/static/dashboard app/static/dashboard
RUN sed -i 's/\r$//' deploy/start.sh && useradd --system app && chown -R app audit
ENV PATH="/app/.venv/bin:$PATH" PYTHONUNBUFFERED=1
USER app
EXPOSE 8000
CMD ["sh", "deploy/start.sh"]
