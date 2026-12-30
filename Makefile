.PHONY: help install dev test lint format migrate up down logs k6 frontend

help:
	@echo "Targets: install dev test lint format migrate up down logs k6 frontend"

install:
	cd backend && pip install -r requirements.txt
	cd frontend && npm install

dev:
	cd backend && uvicorn app.main:app --reload --reload-dir app --port 8000

test:
	cd backend && pytest --cov=app --cov-report=term-missing

lint:
	cd backend && ruff check . && ruff format --check .

format:
	cd backend && ruff check --fix . && ruff format .

migrate:
	cd backend && alembic upgrade head

up:
	docker compose up --build -d

down:
	docker compose down

logs:
	docker compose logs -f backend

frontend:
	cd frontend && npm run dev

k6:
	k6 run k6/transfer.js
