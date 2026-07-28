# Q-PRIME convenience targets
.PHONY: up down logs clean test reproduce dev

up:            ## Start the full stack (build on first run)
	docker compose up -d --build

down:          ## Stop the stack (data volumes preserved)
	docker compose down

clean:         ## Stop the stack and delete all data volumes
	docker compose down -v

logs:          ## Tail the Q-PRIME services
	docker compose logs -f qprime-core qprime-simulator qprime-dashboard qprime-provision

test:          ## Run the test suite
	python -m pytest tests/ -v

reproduce:     ## Reproduce the paper's headline results offline
	python scripts/reproduce_paper.py

dev:           ## Run the three Q-PRIME services natively (no Docker)
	python services/core/app.py & \
	python services/simulator/app.py & \
	python services/dashboard/app.py & \
	wait
