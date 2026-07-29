# Q-PRIME convenience targets
.PHONY: up down logs clean test reproduce dev llm

up:            ## Start the full stack (build on first run)
	docker compose up -d --build

down:          ## Stop the stack (data volumes preserved)
	docker compose down

clean:         ## Stop the stack and delete all data volumes
	docker compose down -v

logs:          ## Tail the Q-PRIME services
	docker compose logs -f qprime-core qprime-simulator qprime-dashboard qprime-nlp qprime-nlp-web qprime-provision

llm:           ## Start the optional local LLM and pull the summariser model
	docker compose --profile llm up -d ollama
	docker compose --profile llm exec ollama ollama pull "$${MODEL:-qwen2.5:7b-instruct-q4_K_M}"

test:          ## Run the test suite
	python -m pytest tests/ -v

reproduce:     ## Reproduce the paper's headline results offline
	python scripts/reproduce_paper.py

dev:           ## Run the Q-PRIME Python services natively (no Docker)
	python services/core/app.py & \
	python services/simulator/app.py & \
	python services/dashboard/app.py & \
	EDGE_SERVER_API=http://localhost:5005/api/all_streams python services/nlp/app.py & \
	wait
