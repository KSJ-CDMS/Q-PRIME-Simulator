# Q-PRIME data simulator convenience targets
.PHONY: up down logs dev

up:            ## Build and start the simulator
	docker compose up -d --build

down:          ## Stop the simulator
	docker compose down

logs:          ## Follow simulator logs
	docker compose logs -f qprime-data-simulator

dev:           ## Run the simulator natively
	python3 app.py
