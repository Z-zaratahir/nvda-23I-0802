.PHONY: up down test hooks

up:
	docker compose up --build -d

down:
	docker compose down

test:
	docker compose --profile test run --rm --build test

hooks:
	git config core.hooksPath .githooks
