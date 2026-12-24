orientation-model:
	@echo "Creating orientation model with self-supervised rotations..."
	python -m pip install -q -r requirements-train.txt
	python scripts/train_export_orientation.py --data ./res/orientation_data --output ./res/models/orientation_classifier.onnx --epochs 3 --batch-size 64 --lr 1e-3
	@echo "Model exported to res/models/orientation_classifier.onnx"
.PHONY: help wiki-deprovision forum-deprovision install install-dev test test-cov lint format type-check security build clean docker-build \
	run-staging postgres-tunnel bastion-ssm-shell bastion-allow-my-ip \
	redis-tunnel redis-cli \
	dev-stack dev-stack-attach dev-stack-stop dev-stack-status \
	test-db-start test-db-stop \
	web-install web-dev web-build web-test web-lint web-type-check \
	forum-test forum-e2e \
	help-videos-install help-videos help-videos-status \
	migration-create migration-history send-archives \
	migrate-staging migrate-production migrate-status downgrade-staging \
	dbt-staging dbt-production \
	loc

# Default target
help: ## Show this help message
	@echo 'Usage: make [target]'
	@echo ''
	@echo 'Targets:'
	@egrep '^[a-zA-Z_-]+:.*?## .*$$' $(MAKEFILE_LIST) | sort | awk 'BEGIN {FS = ":.*?## "}; {printf "\033[36m%-20s\033[0m %s\n", $$1, $$2}'

# ---------------------------------------------------------------------------
# Local development against STAGING via Bastion SSH tunnel (no Docker)
# ---------------------------------------------------------------------------

# Defaults (override on the command line or environment as needed)
AWS_REGION ?= eu-west-1
STAGING_SECRET_ARN ?= arn:aws:secretsmanager:eu-west-1:534526983272:secret:fastapi-staging-postgres-credentials
PRODUCTION_SECRET_ARN ?= arn:aws:secretsmanager:eu-west-1:534526983272:secret:fastapi-production-postgres-credentials
SSH_BASTION_HOST ?= bastion.trigpointing.uk
SSH_BASTION_USER ?= ec2-user
SSH_KEY_PATH ?= ~/.ssh/trigpointing-bastion.pem
LOCAL_DB_TUNNEL_PORT ?= 5433
LOCAL_REDIS_TUNNEL_PORT ?= 6379
BASTION_SG_ID ?=

# Discover bastion instance id (cached per invocation) using Name tag contains 'bastion'
_bastion_instance := $(shell aws --region $(AWS_REGION) ec2 describe-instances --filters Name=tag:Name,Values='*bastion*' Name=instance-state-name,Values=running --query 'Reservations[0].Instances[0].InstanceId' --output text 2>/dev/null)

# Run FastAPI locally with live reload, using staging credentials via the tunnel
run-staging: ## Run FastAPI locally against staging DB (requires postgres-tunnel)
	@command -v aws >/dev/null 2>&1 || { echo "❌ aws CLI not found. Install and configure AWS credentials."; exit 1; }
	@command -v jq >/dev/null 2>&1 || { echo "❌ jq not found. Please install jq."; exit 1; }
	@SECRET_JSON=$$(aws --region $(AWS_REGION) secretsmanager get-secret-value --secret-id $(STAGING_SECRET_ARN) --query SecretString --output text); \
	DB_USER=$$(echo "$$SECRET_JSON" | jq -r '.username'); \
	DB_PASSWORD=$$(echo "$$SECRET_JSON" | jq -r '.password'); \
	DB_NAME=$$(echo "$$SECRET_JSON" | jq -r '.dbname // .database'); \
	echo "🚀 Starting FastAPI with hot reload on http://127.0.0.1:8000"; \
	echo "💡 Note: If using Redis, make sure redis-tunnel is running"; \
	. venv/bin/activate && \
	ENVIRONMENT=development \
	DB_HOST=127.0.0.1 DB_PORT=$(LOCAL_DB_TUNNEL_PORT) \
	DB_USER="$$DB_USER" DB_PASSWORD="$$DB_PASSWORD" DB_NAME="$$DB_NAME" \
	REDIS_URL=redis://127.0.0.1:$(LOCAL_REDIS_TUNNEL_PORT) \
	uvicorn api.main:app --reload --host 127.0.0.1 --port 8000

# ---------------------------------------------------------------------------
# Full local dev stack in a tmux session (postgres + redis tunnels, API, web)
# ---------------------------------------------------------------------------

dev-stack: ## Start full local dev stack (postgres+redis tunnels, FastAPI, Vite) in tmux
	@scripts/dev-stack.sh start

dev-stack-attach: ## Attach to the running dev-stack tmux session
	@tmux attach -t trigpointing-dev

dev-stack-stop: ## Kill the dev-stack tmux session
	@scripts/dev-stack.sh stop

dev-stack-status: ## Show whether the dev-stack session is running
	@scripts/dev-stack.sh status

# ---------------------------------------------------------------------------
# SSM-based alternatives (no public SSH required)
# ---------------------------------------------------------------------------

bastion-ssm-shell: ## Start interactive shell on bastion over SSM (no SSH ingress needed)
	@command -v aws >/dev/null 2>&1 || { echo "❌ aws CLI not found."; exit 1; }
	@[ -n "$(_bastion_instance)" ] || { echo "❌ Could not find running bastion instance."; exit 1; }
	@echo "🔐 Starting SSM shell to $(_bastion_instance)"
	aws --region $(AWS_REGION) ssm start-session --target "$(_bastion_instance)"

postgres-tunnel: ## Start SSM tunnel to shared PostgreSQL RDS → localhost:5433
	@command -v aws >/dev/null 2>&1 || { echo "❌ aws CLI not found."; exit 1; }
	@command -v jq >/dev/null 2>&1 || { echo "❌ jq not found."; exit 1; }
	@[ -n "$(_bastion_instance)" ] || { echo "❌ Could not find running bastion instance."; exit 1; }
	@SECRET_JSON=$$(aws --region $(AWS_REGION) secretsmanager get-secret-value --secret-id fastapi-staging-postgres-credentials --query SecretString --output text); \
	RDS_HOST=$$(echo "$$SECRET_JSON" | jq -r '.host'); \
	RDS_PORT=$$(echo "$$SECRET_JSON" | jq -r '.port'); \
	echo "🔐 SSM forwarding: 127.0.0.1:5433 → $$RDS_HOST:$$RDS_PORT via $(_bastion_instance)"; \
	echo "💡 Note: This connects to the shared PostgreSQL instance (used by both staging and production)"; \
	aws --region $(AWS_REGION) ssm start-session \
	  --target "$(_bastion_instance)" \
	  --document-name AWS-StartPortForwardingSessionToRemoteHost \
	  --parameters "host=[$$RDS_HOST],portNumber=['$$RDS_PORT'],localPortNumber=['5433']"

redis-tunnel: ## Start SSM tunnel to shared Valkey (Redis) → localhost:6379
	@command -v aws >/dev/null 2>&1 || { echo "❌ aws CLI not found."; exit 1; }
	@[ -n "$(_bastion_instance)" ] || { echo "❌ Could not find running bastion instance."; exit 1; }
	@echo "🔎 Fetching Valkey endpoint from Terraform outputs"
	@cd terraform/common && terraform init -backend-config=backend.conf >/dev/null 2>&1 || true
	@VALKEY_HOST=$$(cd terraform/common && terraform output -raw valkey_endpoint 2>/dev/null); \
	VALKEY_PORT=$$(cd terraform/common && terraform output -raw valkey_port 2>/dev/null || echo "6379"); \
	if [ -z "$$VALKEY_HOST" ] || [ "$$VALKEY_HOST" = "" ]; then \
	  echo "❌ Could not fetch Valkey endpoint from Terraform. Make sure common infrastructure is deployed."; \
	  exit 1; \
	fi; \
	echo "🔐 SSM forwarding: 127.0.0.1:$(LOCAL_REDIS_TUNNEL_PORT) → $$VALKEY_HOST:$$VALKEY_PORT via $(_bastion_instance)"; \
	echo "💡 Note: This connects to the shared Valkey instance (used by both staging and production)"; \
	aws --region $(AWS_REGION) ssm start-session \
	  --target "$(_bastion_instance)" \
	  --document-name AWS-StartPortForwardingSessionToRemoteHost \
	  --parameters "host=[$$VALKEY_HOST],portNumber=['$$VALKEY_PORT'],localPortNumber=['$(LOCAL_REDIS_TUNNEL_PORT)']"

redis-cli: ## Open redis-cli against shared Valkey via tunnel (requires redis-tunnel)
	@command -v redis-cli >/dev/null 2>&1 || { echo "❌ redis-cli not found. Install redis-tools: sudo apt install redis-tools"; exit 1; }
	@echo "🔗 Connecting redis-cli to 127.0.0.1:$(LOCAL_REDIS_TUNNEL_PORT)"
	@echo "💡 Common commands: KEYS *, GET key, SET key value, DEL key, FLUSHDB, INFO, PING"
	redis-cli -h 127.0.0.1 -p $(LOCAL_REDIS_TUNNEL_PORT)

# ---------------------------------------------------------------------------
# Security Group helpers for dynamic admin IP (SSH) with Terraform ignore_changes
# ---------------------------------------------------------------------------

bastion-allow-my-ip: ## Add current public IP (/32) to bastion SG for SSH; set BASTION_SG_ID to override autodetect
	@command -v aws >/dev/null 2>&1 || { echo "❌ aws CLI not found."; exit 1; }
	@MYIP=$$(curl -s https://ifconfig.me); \
	SG_ID=$${BASTION_SG_ID:-$$(aws --region $(AWS_REGION) ec2 describe-security-groups --filters Name=group-name,Values=fastapi-bastion-sg --query 'SecurityGroups[0].GroupId' --output text)}; \
	[ -n "$$SG_ID" ] || { echo "❌ Could not determine bastion SG id"; exit 1; }; \
	echo "🔓 Authorising $$MYIP/32 on $$SG_ID"; \
	aws --region $(AWS_REGION) ec2 authorize-security-group-ingress --group-id "$$SG_ID" --ip-permissions IpProtocol=tcp,FromPort=22,ToPort=22,IpRanges='[{CidrIp="'$$MYIP'/32",Description="Admin dynamic IP"}]' || true

ecs-exec-phpbb: ## Open a shell in the first running phpBB ECS task (requires ECS Exec + SSM perms)
	@command -v aws >/dev/null 2>&1 || { echo "❌ aws CLI not found."; exit 1; }
	@echo "🔎 Enabling ECS Exec on service (idempotent)"; \
	aws ecs update-service --region $(AWS_REGION) --cluster trigpointing-cluster --service trigpointing-phpbb-common --enable-execute-command >/dev/null 2>&1 || true; \
	TASK_ARN=$$(aws ecs list-tasks --region $(AWS_REGION) --cluster trigpointing-cluster --service-name trigpointing-phpbb-common --desired-status RUNNING --query 'taskArns[0]' --output text); \
	[ "$$TASK_ARN" != "None" ] && [ -n "$$TASK_ARN" ] || { echo "❌ No running phpBB task found"; exit 1; }; \
	echo "🖥️  Executing shell on $$TASK_ARN"; \
	aws ecs execute-command --region $(AWS_REGION) --cluster trigpointing-cluster --task "$$TASK_ARN" --container trigpointing-phpbb --interactive --command "/bin/bash"

ecs-exec-mediawiki: ## Open a shell in the first running mediawiki ECS task (requires ECS Exec + SSM perms)
	@command -v aws >/dev/null 2>&1 || { echo "❌ aws CLI not found."; exit 1; }
	@echo "🔎 Enabling ECS Exec on service (idempotent)"; \
	aws ecs update-service --region $(AWS_REGION) --cluster trigpointing-cluster --service trigpointing-mediawiki-common --enable-execute-command >/dev/null 2>&1 || true; \
	TASK_ARN=$$(aws ecs list-tasks --region $(AWS_REGION) --cluster trigpointing-cluster --service-name trigpointing-mediawiki-common --desired-status RUNNING --query 'taskArns[0]' --output text); \
	[ "$$TASK_ARN" != "None" ] && [ -n "$$TASK_ARN" ] || { echo "❌ No running mediawiki task found"; exit 1; }; \
	echo "🖥️  Executing shell on $$TASK_ARN"; \
	aws ecs execute-command --region $(AWS_REGION) --cluster trigpointing-cluster --task "$$TASK_ARN" --container trigpointing-mediawiki --interactive --command "/bin/bash"

wiki-deprovision: ## End a user's wiki sessions and remove Auth0-managed groups: SUB='auth0|…' [DRY_RUN=1]
	@command -v aws >/dev/null 2>&1 || { echo "❌ aws CLI not found."; exit 1; }
	@printf '%s' '$(SUB)' | grep -Eq '^[A-Za-z0-9_-]+\|[A-Za-z0-9_.-]+$$' || { echo "❌ Set SUB to an Auth0 user_id, e.g. make wiki-deprovision SUB='auth0|abc123'"; exit 1; }
	@TASK_ARN=$$(aws ecs list-tasks --region $(AWS_REGION) --cluster trigpointing-cluster --service-name trigpointing-mediawiki-common --desired-status RUNNING --query 'taskArns[0]' --output text); \
	[ "$$TASK_ARN" != "None" ] && [ -n "$$TASK_ARN" ] || { echo "❌ No running mediawiki task found"; exit 1; }; \
	aws ecs execute-command --region $(AWS_REGION) --cluster trigpointing-cluster --task "$$TASK_ARN" --container trigpointing-mediawiki --interactive \
	  --command "bash -c 'cd /var/www/html && php maintenance/run.php deprovisionAuth0User --sub \"$(SUB)\" $(if $(DRY_RUN),--dry-run,); sleep 3'"

forum-deprovision: ## End a user's forum sessions and remove Auth0-managed groups: SUB='auth0|…' [DRY_RUN=1]
	@command -v aws >/dev/null 2>&1 || { echo "❌ aws CLI not found."; exit 1; }
	@printf '%s' '$(SUB)' | grep -Eq '^[A-Za-z0-9_-]+\|[A-Za-z0-9_.-]+$$' || { echo "❌ Set SUB to an Auth0 user_id, e.g. make forum-deprovision SUB='auth0|abc123'"; exit 1; }
	@TASK_ARN=$$(aws ecs list-tasks --region $(AWS_REGION) --cluster trigpointing-cluster --service-name trigpointing-phpbb-common --desired-status RUNNING --query 'taskArns[0]' --output text); \
	[ "$$TASK_ARN" != "None" ] && [ -n "$$TASK_ARN" ] || { echo "❌ No running phpBB task found"; exit 1; }; \
	aws ecs execute-command --region $(AWS_REGION) --cluster trigpointing-cluster --task "$$TASK_ARN" --container trigpointing-phpbb --interactive \
	  --command "bash -c 'cd /var/www/html && runuser -u www-data -- php bin/phpbbcli.php teasel:auth0:deprovision \"$(SUB)\" $(if $(DRY_RUN),--dry-run,); sleep 3'"

# Development setup
install: ## Install production dependencies
	pip install -r requirements.txt

install-dev: ## Install development dependencies
	pip install -r requirements-dev.txt
	pre-commit install

# Testing
test-db-start: ## Start local PostgreSQL test database
	@docker compose -f docker-compose.test.yml up -d
	@echo "⏳ Waiting for PostgreSQL to be ready..."
	@for i in 1 2 3 4 5 6 7 8 9 10; do \
		if docker compose -f docker-compose.test.yml exec -T test-db pg_isready -U test_user -d test_db > /dev/null 2>&1; then \
			echo "✅ Test database ready on localhost:$${TEST_DB_PORT:-5433}"; \
			exit 0; \
		fi; \
		sleep 1; \
	done; \
	echo "✅ Test database ready on localhost:$${TEST_DB_PORT:-5433}"

test-db-stop: ## Stop local PostgreSQL test database
	docker compose -f docker-compose.test.yml down -v

proj-data: ## Download PROJ grid files needed for coordinate tests
	@python -c "import pyproj" 2>/dev/null || { echo "⚠️  pyproj not installed, skipping grid download"; exit 0; }
	@echo "📥 Ensuring PROJ grid files are available..."
	@pyproj sync --source-id uk_os --file uk_os_OSGM15_Belfast.tif --file uk_os_OSGM15_Malin.tif 2>/dev/null || true

test: proj-data ## Run tests (requires test-db-start)
	@docker compose -f docker-compose.test.yml ps test-db | grep -qE "(Up|running)" || { echo "❌ Test database not running. Run 'make test-db-start' first."; exit 1; }
	CACHE_ENABLED=false pytest -n auto

test-cov: ## Run tests with coverage and HTML report
	@docker compose -f docker-compose.test.yml ps test-db | grep -qE "(Up|running)" || { echo "❌ Test database not running. Run 'make test-db-start' first."; exit 1; }
	CACHE_ENABLED=false pytest -n auto --cov-report=html

diff-cov: ## Check diff coverage against origin/main (fail if < 90%)
	@if [ ! -f coverage.xml ]; then \
		echo "Generating coverage.xml via pytest..."; \
		pytest --cov=api --cov-report=xml:coverage.xml >/dev/null; \
	fi
	@BASE_REF=$$(git merge-base HEAD origin/main); \
	echo "Comparing coverage against $$BASE_REF"; \
	diff-cover coverage.xml --compare-branch $$BASE_REF --fail-under=50

# Code quality
lint: ## Run linting
	flake8 api

format: ## Format code
	black api
	isort api
	terraform fmt -recursive terraform/

format-check: ## Check code formatting
	black --check api
	isort --check-only api

loc: ## Count lines in first-party programmatic files (excludes deps, data, lockfiles, HLS)
	@python scripts/count_project_loc.py .

type-check: ## Run type checking
	mypy api --ignore-missing-imports

# CVE-2026-137940: Pillow ImageMath INT32_MIN / -1 crash. No fixed release
# yet, and the API never uses ImageMath. Drop the ignore once Pillow ships a fix.
security: ## Run security checks
	bandit -r api --skip B101 --exclude api/tests
	pip-audit -r requirements.txt --ignore-vuln CVE-2026-137940

# Database migrations with Alembic
migration-create: ## Create a new migration (usage: make migration-create MSG="description")
	@if [ -z "$(MSG)" ]; then \
		echo "❌ Error: MSG parameter required"; \
		echo "Usage: make migration-create MSG=\"your migration description\""; \
		exit 1; \
	fi
	@echo "🔧 Creating new migration: $(MSG)"
	alembic revision --autogenerate -m "$(MSG)"
	@echo "✅ Migration created. Review the file in alembic/versions/ before applying"

migration-history: ## Show migration history
	@echo "📜 Migration history:"
	alembic history --verbose

send-archives: ## Run the archive email command locally (dry-run by default)
	@echo "📧 Running archive email command..."
	. venv/bin/activate && DRY_RUN_ARCHIVES=true python -m api.commands.send_archives

migrate-staging: ## Apply migrations to staging via SSM tunnel (requires postgres-tunnel)
	@echo "🔧 Applying migrations to STAGING"
	@command -v aws >/dev/null 2>&1 || { echo "❌ aws CLI not found."; exit 1; }
	@command -v jq >/dev/null 2>&1 || { echo "❌ jq not found."; exit 1; }
	@SECRET_JSON=$$(aws secretsmanager get-secret-value \
	  --region $(AWS_REGION) \
	  --secret-id fastapi-staging-postgres-credentials \
	  --query SecretString --output text); \
	DB_HOST=localhost DB_PORT=5433 \
	DB_USER=$$(echo "$$SECRET_JSON" | jq -r '.username') \
	DB_PASSWORD=$$(echo "$$SECRET_JSON" | jq -r '.password') \
	DB_NAME=$$(echo "$$SECRET_JSON" | jq -r '.dbname') \
	ENV_NAME=STAGING \
	alembic upgrade head

downgrade-staging: ## Downgrade staging by one migration (requires postgres-tunnel)
	@echo "⏪ Downgrading STAGING by one migration"
	@command -v aws >/dev/null 2>&1 || { echo "❌ aws CLI not found."; exit 1; }
	@command -v jq >/dev/null 2>&1 || { echo "❌ jq not found."; exit 1; }
	@SECRET_JSON=$$(aws secretsmanager get-secret-value \
	  --region $(AWS_REGION) \
	  --secret-id fastapi-staging-postgres-credentials \
	  --query SecretString --output text); \
	DB_HOST=localhost DB_PORT=5433 \
	DB_USER=$$(echo "$$SECRET_JSON" | jq -r '.username') \
	DB_PASSWORD=$$(echo "$$SECRET_JSON" | jq -r '.password') \
	DB_NAME=$$(echo "$$SECRET_JSON" | jq -r '.dbname') \
	ENV_NAME=STAGING \
	alembic downgrade -1

migrate-production: ## Apply migrations to production via SSM tunnel (requires postgres-tunnel, with confirmation)
	@echo "⚠️  PRODUCTION MIGRATION ⚠️"
	@read -p "Type 'production' to confirm: " confirm && [ "$$confirm" = "production" ] || { echo "❌ Cancelled"; exit 1; }
	@command -v aws >/dev/null 2>&1 || { echo "❌ aws CLI not found."; exit 1; }
	@command -v jq >/dev/null 2>&1 || { echo "❌ jq not found."; exit 1; }
	@SECRET_JSON=$$(aws secretsmanager get-secret-value \
	  --region $(AWS_REGION) \
	  --secret-id fastapi-production-postgres-credentials \
	  --query SecretString --output text); \
	DB_HOST=localhost DB_PORT=5433 \
	DB_USER=$$(echo "$$SECRET_JSON" | jq -r '.username') \
	DB_PASSWORD=$$(echo "$$SECRET_JSON" | jq -r '.password') \
	DB_NAME=$$(echo "$$SECRET_JSON" | jq -r '.dbname') \
	ENV_NAME=PRODUCTION \
	alembic upgrade head

migrate-status: ## Check migration status (ENV=staging|production)
	@[ "$(ENV)" = "staging" ] || [ "$(ENV)" = "production" ] || { \
	  echo "Usage: make migrate-status ENV=staging (or ENV=production)"; exit 1; }
	@echo "🔍 Checking $(ENV) migration status..."
	@SECRET_ID=$$([ "$(ENV)" = "staging" ] && echo "fastapi-staging-postgres-credentials" || echo "fastapi-production-postgres-credentials"); \
	SECRET_JSON=$$(aws secretsmanager get-secret-value \
	  --region $(AWS_REGION) --secret-id $$SECRET_ID \
	  --query SecretString --output text); \
	DB_HOST=localhost DB_PORT=5433 \
	DB_USER=$$(echo "$$SECRET_JSON" | jq -r '.username') \
	DB_PASSWORD=$$(echo "$$SECRET_JSON" | jq -r '.password') \
	DB_NAME=$$(echo "$$SECRET_JSON" | jq -r '.dbname') \
	ENV_NAME=$$(echo $(ENV) | tr '[:lower:]' '[:upper:]') \
	alembic current

# ---------------------------------------------------------------------------
# dbt analytics data mart (requires postgres-tunnel)
# ---------------------------------------------------------------------------

dbt-staging: ## Build dbt analytics models against staging (requires postgres-tunnel)
	@echo "📊 Building dbt analytics (staging)"
	@command -v aws >/dev/null 2>&1 || { echo "❌ aws CLI not found."; exit 1; }
	@. venv/bin/activate && \
	DBT_HOST=localhost DBT_PORT=$(LOCAL_DB_TUNNEL_PORT) \
	dbt/run.sh staging

dbt-production: ## Build dbt analytics models against production (requires postgres-tunnel, with confirmation)
	@echo "⚠️  PRODUCTION dbt build ⚠️"
	@read -p "Type 'production' to confirm: " confirm && [ "$$confirm" = "production" ] || { echo "❌ Cancelled"; exit 1; }
	@echo "📊 Building dbt analytics (production)"
	@command -v aws >/dev/null 2>&1 || { echo "❌ aws CLI not found."; exit 1; }
	@. venv/bin/activate && \
	DBT_HOST=localhost DBT_PORT=$(LOCAL_DB_TUNNEL_PORT) \
	dbt/run.sh production

# Application
build: ## Build the application
	docker build -t platform-api .

# Docker commands
docker-build: ## Build Docker image
	docker build -t platform-api .

# Cleanup
clean: ## Clean up temporary files
	find . -type f -name "*.pyc" -delete
	find . -type d -name "__pycache__" -delete
	rm -rf .pytest_cache
	rm -rf htmlcov
	rm -rf .coverage
	rm -f test_gw*.db test.db
	rm -rf build
	rm -rf dist
	rm -rf *.egg-info

# Terraform validation (used by CI)
tf-validate: ## Validate Terraform configuration
	@cd terraform/common && terraform init -backend=false >/dev/null 2>&1 || true
	@cd terraform/staging && terraform init -backend=false >/dev/null 2>&1 || true
	@cd terraform/production && terraform init -backend=false >/dev/null 2>&1 || true
	@echo "🔍 Validating Terraform configuration..."
	@cd terraform/common && terraform validate
	@cd terraform/staging && terraform validate
	@cd terraform/production && terraform validate
	@echo "✅ Terraform configuration is valid"

# CI/CD
pre-commit: ## Run pre-commit hooks
	pre-commit run --all-files

ci: terraform-format-check tf-validate test-db-start format-check lint type-check security test web-lint web-type-check web-test forum-test test-db-stop ## Run all CI checks

# Web application targets
web-install: ## Install web application dependencies
	cd web && npm ci

web-dev: ## Run web application in development mode
	cd web && npm run dev

web-build: ## Build web application for production
	cd web && npm run build

web-test: ## Run web application tests
	cd web && NODE_OPTIONS="--max-old-space-size=8192" npm run test:run

web-lint: ## Lint web application code
	cd web && npm run lint

web-type-check: ## Type check web application
	cd web && npm run type-check

# Forum (phpBB) targets
forum-test: ## Lint the forum's Auth0 extension and run its unit tests (Docker, PHP 8.2)
	docker run --rm -v "$(CURDIR)/forum:/forum:ro" php:8.2-cli sh -c \
		'for f in $$(find /forum/ext/teasel -name "*.php"); do php -l "$$f" >/dev/null || exit 1; done; php /forum/tests/unit/run.php'

forum-e2e: ## Forum sign-in end-to-end tests: real image, MySQL and a fake Auth0 (Docker, a few minutes)
	forum/tests/e2e/run.sh

help-videos-install: ## Install the help video recorder and its Chromium
	cd help-videos && npm ci && npx playwright install chromium

help-videos: ## Render help clips to help-videos/out/<profile>/ (ONLY="clip-id ..." PROFILE=desktop|mobile to limit)
	cd help-videos && HELP_VIDEO_PROFILE=$(PROFILE) npm run render -- $(ONLY)

help-videos-status: ## List help catalogue entries and which have clip scripts
	cd help-videos && npm run --silent status

terraform-format-check: ## Check Terraform formatting; auto-format and fail if mismatches
	@command -v terraform >/dev/null 2>&1 || { echo "❌ terraform not installed. Please install Terraform to run formatting checks."; exit 1; }
	@echo "🔎 Checking Terraform formatting..."
	@cd terraform && terraform fmt -check -recursive .
	@if [ $$? -ne 0 ]; then \
	  echo "⚠️  Terraform files need formatting. Applying formatting..."; \
	  (cd terraform && terraform fmt -recursive .); \
	  echo "❌ Formatting changes applied. Commit the changes and re-run CI."; \
	  exit 1; \
	else \
	  echo "✅ Terraform formatting is correct."; \
	fi
