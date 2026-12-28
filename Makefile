SHELL := /bin/bash
CLUSTER ?= enterprise-ai
KCTX := kind-$(CLUSTER)
NS := enterprise-ai
K := kubectl --context $(KCTX) -n $(NS)
H := helm --kube-context $(KCTX) -n $(NS)
TAG ?= local-$(shell git rev-parse --short HEAD)
export CLUSTER
.PHONY: setup dev down test ingest validate cluster-up deploy-local smoke-test load-test rollback cluster-down local-model speech console synthetic model-server
setup:
	python3 scripts/setup.py
	mkdir -p .local
dev: setup
	docker compose up -d --build --wait
down:
	docker compose down
test:
	python3 -m unittest discover -s tests -v
	python3 -m unittest discover -s console -v
	python3 -m unittest discover -s audio -p 'test*.py' -v
ingest:
	python3 scripts/ingest.py docs/operations.md
validate:
	bash scripts/validate.sh
cluster-up: setup
	kind create cluster --name $(CLUSTER) --image kindest/node:v1.34.11@sha256:44e222ee2132dab25ff87301682f89eb82c7880ea3a1bf543bfe9708fd08d67d --wait 150s
deploy-local: setup
	docker build -t ea-platform:$(TAG) .
	docker image inspect pgvector/pgvector:pg16 >/dev/null || docker pull pgvector/pgvector:pg16
	docker image inspect redis:7-alpine >/dev/null || docker pull redis:7-alpine
	kind load docker-image --name $(CLUSTER) ea-platform:$(TAG) pgvector/pgvector:pg16 redis:7-alpine
	$(K) get namespace $(NS) >/dev/null 2>&1 || $(K) create namespace $(NS)
	$(K) get secret platform-keys >/dev/null 2>&1 || $(K) create secret generic platform-keys --from-env-file=.env
	$(H) upgrade --install enterprise-ai helm/platform -f helm/platform/values-dev.yaml --set-string image.tag=$(TAG) --atomic --wait --timeout 4m
	$(H) test enterprise-ai --timeout 2m
smoke-test:
	bash scripts/kind-check.sh
load-test:
	bash scripts/kind-check.sh --load
rollback:
	$(H) rollback enterprise-ai 0 --wait --timeout 3m
cluster-down:
	kind delete cluster --name $(CLUSTER)
model-server:
	OLLAMA_NO_CLOUD=1 OLLAMA_HOST=127.0.0.1:18434 ollama serve
local-model: setup
	OLLAMA_HOST=127.0.0.1:18434 ollama create policy-writer -f models/Modelfile
	docker compose -f docker-compose.yml -f compose.ollama.yaml up -d --build --wait
	$(MAKE) ingest
synthetic: setup
	python3 scripts/synthesize.py docs/operations.md .local/operations-$$(date +%s).jsonl --endpoint http://127.0.0.1:18434
speech:
	./audio/run.sh
console:
	python3 console/serve.py
