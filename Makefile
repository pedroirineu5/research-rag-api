.DEFAULT_GOAL := help

ENV ?= dev
MESSAGE ?= update schema
MIGRATION_USER ?= 1000:1000

ifneq ($(filter $(ENV),dev prod),$(ENV))
$(error ENV must be dev or prod)
endif

COMPOSE = docker compose -f docker-compose.$(ENV).yml
DEV_COMPOSE = docker compose -f docker-compose.dev.yml

.PHONY: help build start stop restart logs ps migrate makemigrations

help:
	@echo make build              - Build the images
	@echo make start              - Start the services
	@echo make stop               - Stop services and keep database data
	@echo make restart            - Restart services
	@echo make logs               - Follow API logs
	@echo make ps                 - Show service status
	@echo make migrate            - Apply existing migrations
	@echo make makemigrations MESSAGE="description" - Generate a migration in dev
	@echo Add ENV=prod to select production. Default: ENV=dev.

build:
	$(COMPOSE) build

start:
	$(COMPOSE) up -d

stop:
	$(COMPOSE) down

restart:
	$(COMPOSE) restart

logs:
	$(COMPOSE) logs -f api

ps:
	$(COMPOSE) ps

migrate:
	$(COMPOSE) run --rm -T api alembic upgrade head

makemigrations:
	$(DEV_COMPOSE) run --rm -T --user $(MIGRATION_USER) api alembic revision --autogenerate -m "$(MESSAGE)"
