# Q-PRIME convenience targets
.PHONY: up down clean logs dev

up:            ## Build and start the full stack (dashboard, core, simulator)
	docker compose up -d --build

down:          ## Stop the stack
	docker compose down

clean:         ## Stop the stack and wipe stored records
	docker compose down -v

logs:          ## Follow logs from every service
	docker compose logs -f

dev:           ## Run the simulator natively against a local core on :5005
	SIM_TARGET_URL=http://localhost:5005/api/all_streams python3 app.py
