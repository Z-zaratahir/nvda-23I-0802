.PHONY: up down test train hooks

up:
	docker compose up --build -d

down:
	docker compose down

test:
	docker compose --profile test run --rm --build test

hooks:
	git config core.hooksPath .githooks

train:
	docker compose run --rm --build -T app python -m nvda.train
