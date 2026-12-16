.PHONY: up down dev seed test check eval types fmt

up:
	docker compose up -d db

down:
	docker compose down

dev:
	cd backend && uv run uvicorn app.main:app --reload --port 8000

seed:
	cd backend && uv run python -m scripts.seed --stage=$(or $(STAGE),month_end)

test:
	cd backend && uv run pytest

check:
	cd backend && uv run ruff check . && uv run ruff format --check . && uv run pyright && uv run pytest
	cd frontend && pnpm lint && pnpm exec tsc --noEmit && pnpm test && pnpm build

types:
	cd backend && uv run python -m scripts.export_openapi > ../frontend/openapi.json
	cd frontend && pnpm types

fmt:
	cd backend && uv run ruff format . && uv run ruff check --fix .
