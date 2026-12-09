.PHONY: install install-gcp web run cli test eval lint tf-validate deploy

install:
	uv pip install -e ".[dev]"

install-gcp:
	uv pip install -e ".[dev,gcp]"

# Launch the interactive ADK Web UI (http://localhost:8000)
web:
	adk web .

# Run the agent in the terminal via ADK CLI
run:
	adk run travel_planner

# Run the custom CLI with persistent SQLite sessions & interactive HITL prompts
cli:
	python -m travel_planner.main

# Run deterministic unit & offline regression tests
test:
	pytest -m "not integration" -v

# Run ADK golden dataset evaluation via ADK CLI
eval:
	adk eval travel_planner evals/golden_dataset.evalset.json --config_file_path evals/test_config.json

# Lint code with ruff
lint:
	ruff check travel_planner tests

# Validate Terraform IaC configuration
tf-validate:
	cd deployment/terraform && terraform init -backend=false && terraform validate

# Deploy to Vertex AI Agent Engine / Cloud Run via ADK CLI & agents-cli
deploy:
	bash deployment/deploy.sh
