HF = https://huggingface.co
EMBED_GGUF = models/embeddinggemma-300M-Q8_0.gguf
CHAT_GGUF = models/gemma-3-1b-it-Q4_K_M.gguf
SWARM_PY = swarm/.venv/bin
RATE ?= 40
DURATION ?= 2m

.PHONY: models embeddings llm swarm-setup world swarm load drill-rabbitmq drill-trading drill-redis consistency mem web-test e2e data-test replay-dlq help up down nuke infra build test smoke ps logs pipeline-once

INFRA = postgres mongo redis rabbitmq rustfs lgtm postgres-exporter redis-exporter

help:
	@echo "make up          build and start everything (http://localhost:3000)"
	@echo "make infra       start only databases, broker, object store and Grafana"
	@echo "make down        stop everything (keeps data)"
	@echo "make nuke        stop everything and delete all data volumes"
	@echo "make test        run service and web unit tests"
	@echo "make smoke       two test accounts trade against each other through the gateway"
	@echo "make e2e         Playwright end-to-end suite against the running stack"
	@echo "make replay-dlq  move dead-lettered events back to their queues"
	@echo "make load        k6 load test (RATE=40 DURATION=2m); see docs/RUNBOOK.md"
	@echo "make drill-rabbitmq | drill-trading | drill-redis | consistency   failure drills and checks"
	@echo "make models      download EmbeddingGemma and Gemma 3 1B (GGUF) into models/"
	@echo "make embeddings  llama.cpp embedding server on the host (port 8081)"
	@echo "make llm         llama.cpp generation server on the host (port 8082)"
	@echo "make swarm-setup Python venv for the world engine and the swarm, plus Chromium"
	@echo "make world       run the world engine (opens markets, writes news, resolves)"
	@echo "make swarm       run the AI trader swarm (SWARM_CONCURRENCY in .env)"
	@echo "make mem         memory used by containers, llama.cpp and the swarm (see README budget)"
	@echo "make ps | logs   status / follow logs"

.env:
	cp .env.example .env

up: .env
	docker compose up -d --build

infra: .env
	docker compose up -d $(INFRA)

down:
	docker compose down

nuke:
	docker compose down -v

build:
	cd services && ./gradlew build -x test
	cd web && pnpm install --frozen-lockfile && pnpm build

test: data-test web-test
	cd services && ./gradlew test

web-test:
	cd web && pnpm install --frozen-lockfile && pnpm lint && pnpm test

data-test:
	python3 -m pytest -q data/tests

e2e:
	cd e2e && pnpm install --frozen-lockfile && pnpm exec playwright install chromium && pnpm test

replay-dlq:
	python3 scripts/replay_dlq.py

load:
	docker run --rm --network host -v "$(CURDIR)/load:/load" -e RATE=$(RATE) -e DURATION=$(DURATION) \
	  -e ADMIN_USERNAME -e ADMIN_PASSWORD grafana/k6:1.4.2 run /load/trading.js

drill-rabbitmq:
	scripts/drills/rabbitmq_outage.sh

drill-trading:
	scripts/drills/trading_restart.sh

drill-redis:
	scripts/drills/redis_loss.sh

consistency:
	scripts/drills/check_consistency.sh

mem:
	scripts/mem_report.sh

smoke: .env
	python3 scripts/smoke.py

pipeline-once:
	docker compose exec pipeline dagster job launch -m pipeline.definitions -j lake_refresh

ps:
	docker compose ps

logs:
	docker compose logs -f --tail=100

# Models run natively on the Mac for Metal GPU access (brew install llama.cpp).
# news-service reaches the embedding server through host.docker.internal:8081; Grafana scrapes /metrics.
$(EMBED_GGUF):
	mkdir -p models
	curl -fL -o $@ $(HF)/ggml-org/embeddinggemma-300M-GGUF/resolve/main/embeddinggemma-300M-Q8_0.gguf

$(CHAT_GGUF):
	mkdir -p models
	curl -fL -o $@ $(HF)/ggml-org/gemma-3-1b-it-GGUF/resolve/main/gemma-3-1b-it-Q4_K_M.gguf

models: $(EMBED_GGUF) $(CHAT_GGUF)

embeddings: $(EMBED_GGUF)
	llama-server -m $(EMBED_GGUF) --embeddings --host 0.0.0.0 --port 8081 --metrics -c 2048 -np 8

llm: $(CHAT_GGUF)
	llama-server -m $(CHAT_GGUF) --host 0.0.0.0 --port 8082 --metrics -c 4096 -np 4

# Phase 4: world engine and AI trader swarm run natively too (next to llama.cpp, one shared Chromium).
swarm-setup:
	python3 -m venv swarm/.venv
	$(SWARM_PY)/pip install -e 'swarm[dev]'
	$(SWARM_PY)/playwright install chromium

world:
	$(SWARM_PY)/hivebets-world

swarm:
	$(SWARM_PY)/hivebets-swarm
