.PHONY: install dev backend demo frontend test build docker reset helm-lint

install:
	cd backend && uv sync
	cd frontend && npm install

backend:
	cd backend && uv run uvicorn app.main:app --reload --port 8000

demo:
	cd backend && LF_SEED_DEMO=1 uv run uvicorn app.main:app --reload --port 8000

frontend:
	cd frontend && npm run dev

dev:
	@echo "Rode 'make backend' e 'make frontend' em terminais separados e abra http://localhost:5173"

test:
	cd backend && uv run pytest -q tests
	cd backend && uv run pytest -q -rs tests_blueprint
	cd frontend && npm run typecheck

build:
	cd frontend && npm run build

docker:
	docker compose up --build

reset:
	rm -rf backend/data

helm-lint:
	helm lint deploy/helm/lakeforge
	for v in aws azure gcp on-premise; do helm template lf deploy/helm/lakeforge -f deploy/helm/lakeforge/values-$$v.yaml > /dev/null || exit 1; done
