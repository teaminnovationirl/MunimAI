# MunimAI single-container image (Hugging Face Spaces / Render / any Docker host).
# Stage 1 builds the React SPA; stage 2 runs FastAPI + in-process worker + a bundled
# PostgreSQL (demo data is synthetic and re-seeded on every cold start).

FROM node:22-bookworm-slim AS web
WORKDIR /src/frontend
RUN npm install -g pnpm@12.26.0
COPY frontend/package.json frontend/pnpm-lock.yaml frontend/pnpm-workspace.yaml ./
RUN pnpm install --frozen-lockfile
COPY frontend/ ./
RUN pnpm build

FROM python:3.12-slim-bookworm AS runtime
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_LINK_MODE=copy \
    UV_COMPILE_BYTECODE=1
RUN apt-get update \
    && apt-get install -y --no-install-recommends postgresql libglib2.0-0 \
    && rm -rf /var/lib/apt/lists/* \
    && pip install --no-cache-dir uv==0.13.13 \
    && useradd -m -u 1000 user

WORKDIR /app
COPY backend/pyproject.toml backend/uv.lock backend/
RUN cd backend && uv sync --frozen --no-dev
COPY backend/ backend/
COPY data/ data/
COPY deploy/entrypoint.sh deploy/entrypoint.sh
COPY --from=web /src/frontend/dist frontend/dist
RUN chown -R user:user /app

USER user
ENV PATH="/app/backend/.venv/bin:$PATH" \
    PORT=7860 \
    APP_ENV=prod \
    DEMO_MODE=true \
    DEMO_SEED_STAGE=month_end \
    DATABASE_URL=postgresql+psycopg://munim@127.0.0.1:5432/munim \
    LLM_MODE=replay_then_live \
    SPEECH_PROVIDER=mock \
    CHANNELS_ENABLED=web_sim \
    WORKER_ENABLED=true
EXPOSE 7860
HEALTHCHECK --interval=30s --timeout=5s --start-period=120s \
    CMD python -c "import os,urllib.request;urllib.request.urlopen('http://127.0.0.1:%s/health' % os.environ.get('PORT','7860'), timeout=4)"
CMD ["bash", "/app/deploy/entrypoint.sh"]
