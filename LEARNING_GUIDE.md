# From a document question to a recoverable deployment

Start with one operational question. **When does the liveness probe detect a stalled worker?** Run the service, prove where the answer came from, interrupt indexing, restore the data, then move the same image into Kubernetes. By the end you should be able to explain the behavior from source code and measurements.

Use a local Docker context and a clean checkout. Run commands from the repository root in Bash. The core path needs Python 3.11 or newer, Docker with Compose v2, Make, curl and jq. The cluster path adds Kind, kubectl and Helm 3. Terraform and Trivy are needed for infrastructure checks. Only the optional language-model and speech sections require model files. The Azure section stops before any cloud changes.

## 1. Verify the answer and its source

```bash
docker context show
docker info --format '{{.OSType}} {{.Architecture}}'
make setup
make test
make dev
make ingest
docker compose ps
curl -fsS http://127.0.0.1:18080/readyz
```

Look for four healthy services and an API response with `role` equal to `api`. The ingest command posts [the operations runbook](docs/operations.md) and waits for indexing. Run `make console` in a separate terminal, then open [the local console](http://127.0.0.1:18110) and enter the question above. For a terminal-only check, call the same document API using the local authenticated client.

```bash
PYTHONPATH=scripts python3 - <<'PY'
from check import call
question = "When does the liveness probe detect a stalled worker?"
response = call("/ask", {"question": question})
print(response["mode"], response["answer"])
first = response["sources"][0]
print(first["title"], first["passage"], first["text"])
assert "90 seconds" in first["text"]
PY
```

The runbook quotes a heartbeat gap **over 90 seconds**. On the local model-backed run the top source was `operations.md`, passage 4. Check [the worker and the probe](src/app.py) to verify that value. The kubelet also needs consecutive probe failures before restarting a container. A 90-second application threshold does not guarantee recovery at second 90.

**What you just verified.** The console uses a loopback Python service to call the API. It keeps credentials outside browser JavaScript. The default CPU path returns the strongest passage directly. When the optional model is configured, the API sends the question and up to three passages to an OpenAI-compatible endpoint. Always inspect both the source and the generated wording. A fluent sentence can still misstate a threshold.

### Follow the request across the services

```mermaid
sequenceDiagram
    participant U as Operator
    participant A as FastAPI
    participant D as PostgreSQL + pgvector
    participant Q as Redis
    participant W as Worker
    participant M as Optional inference
    U->>A: POST /documents
    A->>D: Persist text and unique digest
    A->>Q: Push document ID
    A-->>U: 202 with ID
    W->>Q: Blocking pop
    W->>D: Lock document and write passages
    W->>D: Mark ready in same transaction
    U->>A: POST /ask
    A->>D: Rank ready passages
    opt Evidence passes filters and model configured
        A->>M: Question with evidence
        M-->>A: Answer and usage
    end
    A-->>U: Answer, mode and sources
```

Read [src/store.py](src/store.py) while inspecting the database.

```bash
docker compose exec -T db psql -U evidence -d evidence \
  -c 'SELECT ready, count(*) AS documents FROM documents GROUP BY ready' \
  -c 'SELECT vector_dims(embedding) AS dimensions, count(*) AS passages FROM passages GROUP BY 1'
docker compose exec -T queue sh -c 'REDISCLI_AUTH="$REDIS_PASSWORD" redis-cli LLEN index'
```

A finished ingest has at least one ready document and 384 dimensions. Queue length ordinarily returns to zero. An empty queue can also mean that a worker already took the item and failed. Compare the queue with the count of unready database rows.

**Trace the ranking.** [src/retrieval.py](src/retrieval.py) splits on newlines and limits passage lengths to 900 characters. It filters common words, hashes remaining words into 384 buckets and normalizes the counts. Run exactly that projection over the runbook.

```bash
python3 - <<'PY'
from pathlib import Path
from src.retrieval import chunks, embed, terms
q = "When does the liveness probe detect a stalled worker?"
v = embed(q)
rows = []
for n, line in enumerate(chunks(Path("docs/operations.md").read_text()), 1):
    score = sum(a*b for a,b in zip(v, embed(line)))
    if score > .13 and set(terms(q)) & set(terms(line)):
        rows.append((round(score, 4), n, line))
for hit in sorted(rows, reverse=True)[:3]:
    print(hit)
PY
```

The heartbeat passage scored about 0.5394 in the local run. For unit vectors the dot product approximates cosine similarity. PostgreSQL calculates `1 - cosine_distance` using the pgvector `<=>` operator. The API ranks five candidates, requires a score above 0.13 and at least one shared term, then returns at most three. Try a paraphrase without shared terminology. This lexical baseline can miss synonyms. To introduce a semantic model, version the embedding function and dimensions, build a second set of passage vectors, compare retrieval on reviewed questions, then switch readers. Never mix two representations in one distance calculation.

## 2. Understand the image and its trust boundary

```bash
docker image inspect ea-platform:dev --format '{{.Config.User}}'
docker compose exec -T api python -c 'import os; print(os.getuid(), os.getgid())'
docker compose exec -T worker python -c 'import os; print(os.getenv("ROLE"))'
git check-ignore .env
```

The runtime UID and GID are 10001. [Dockerfile](Dockerfile) builds dependency wheels in one stage, installs those wheels in the runtime stage and copies the application. The image runs either the API or worker based on `ROLE`. [Compose](docker-compose.yml) restricts filesystem writes, drops Linux capabilities and connects only the API to the gateway network. Redis and PostgreSQL receive no published host ports.

[The setup script](scripts/setup.py) creates separate random values for the API, database, Redis and inference endpoint. It preserves an existing `.env`. Avoid printing the resolved Compose configuration, copying secrets to tickets or embedding them in image layers. Changing the database password in a file does not update a previously initialized PostgreSQL volume. Coordinate the actual role password change and the application restart.

**Prove access control.** The following call deliberately omits authorization. Expect a 401 from the application. A connection refusal indicates a different failure layer.

```bash
curl -sS -o /dev/null -w '%{http_code}\n' -H 'Content-Type: application/json' \
  -d '{"question":"When does the liveness probe detect a stalled worker?"}' \
  http://127.0.0.1:18080/ask
```

The shared bearer token protects one document collection. Deploy separate collections behind a customer identity gateway where isolation is required. A production multi-tenant design also needs document-level authorization before retrieval, tenant-scoped deduplication and audit records.

## 3. Recover a stalled index and restore the database

This drill uses a separate, temporary Compose project. Leave port 18580 free. The subshell creates an isolated volume and removes **only this drill's resources** at exit. Start from the image built by `make dev`.

```bash
(
set -euo pipefail
export COMPOSE_PROJECT_NAME="index-drill-$(date +%s)-$$"
export PORT=18580 BASE_URL=http://127.0.0.1:18580
unset MODEL_URL
trap 'docker compose down --volumes' EXIT
docker compose up -d --wait --no-build db queue api
PYTHONPATH=scripts python3 - <<'PY'
from check import call
from pathlib import Path
doc = {"title": "operations.md", "text": Path("docs/operations.md").read_text()}
key = call("/documents", doc)["id"]
assert call("/documents", doc)["id"] == key
assert not call("/documents/" + key)["ready"]
print("One durable document awaiting a worker")
PY
docker compose exec -T queue sh -c 'REDISCLI_AUTH="$REDIS_PASSWORD" redis-cli LLEN index'
docker compose exec -T db psql -U evidence -d evidence -c 'SELECT ready, count(*) FROM documents GROUP BY ready'
docker compose up -d --wait --no-build worker
python3 scripts/ingest.py docs/operations.md
docker compose exec -T queue sh -c 'REDISCLI_AUTH="$REDIS_PASSWORD" redis-cli LLEN index'
docker compose exec -T db psql -U evidence -d evidence -c 'SELECT ready, count(*) FROM documents GROUP BY ready'
docker compose exec -T db pg_dump -U evidence -Fc evidence \
  | docker compose exec -T db sh -ec 'createdb -U evidence recovered && pg_restore -U evidence -d recovered --exit-on-error'
docker compose exec -T db psql -U evidence -d recovered -c 'SELECT vector_dims(embedding), count(*) FROM passages GROUP BY 1'
)
```

| Point in the local test | Recorded result | Why it matters |
| --- | --- | --- |
| Two submissions, no worker | One unready row, queue depth 1 | A unique content digest deduplicates the writes. |
| Worker becomes available | One ready row, queue depth 0 | Queue consumers can recover independently from the HTTP service. |
| Restore into a second database | 13 passages of 384 dimensions | The pgvector extension and stored vectors survived a logical dump and restore. Passage count changes when the runbook changes. |

The document commits before Redis notification. A crash between them can leave an unnotified record. The worker checks every five seconds and can requeue an unready item after 45 seconds without a fresh notification. PostgreSQL row locks and the ready flag make duplicate delivery safe. This is at-least-once processing. Making the worker call an external payment or messaging API would require a separate idempotency mechanism for the side effect.

The restore drill intentionally uses a different database on the same server. It proves the archive restores. It does not measure a regional failover. For a real handover, perform a timed restore into a separate isolated server, compare counts and representative answers, measure the age of the newest recovered transaction and record cutover time. These observations establish recovery point and recovery time for the tested scenario.

## 4. Move the release to Kind

Kind runs Kubernetes nodes in Docker containers. A Deployment reconciles a desired number of stateless pods. A StatefulSet gives each replica a stable identity and can associate it with an individual disk. A Service supplies an address that survives pod replacement. Helm renders these objects and records revisions.

```bash
export CLUSTER=enterprise-ai
export KCTX="kind-$CLUSTER"
make validate
make cluster-up
make deploy-local
make smoke-test
```

The validation script renders three value files and checks Kubernetes schemas. It also renders the Azure, KEDA, ingress and inference options. It skips three add-on resource types whose schemas require the installed controllers. Check those against the target API server before real deployment. The smoke test temporarily forwards the Kind API to 127.0.0.1:18081. The Compose API on 18080 uses its own database. Ingesting into one stack does not populate the other.

Use the dedicated lab context in the same shell. The following helpers address only that cluster and namespace.

```bash
kind get clusters
kubectl config get-contexts -o name
labctl() { kubectl --context "${KCTX:?Choose the lab context}" -n enterprise-ai "$@"; }
labhelm() { helm --kube-context "${KCTX:?Choose the lab context}" -n enterprise-ai "$@"; }
labctl get deployment,statefulset,svc,pods,pvc
labctl get endpointslice -l kubernetes.io/service-name=enterprise-ai-api
labhelm test enterprise-ai
labhelm history enterprise-ai
```

Inspect [the app manifest](helm/platform/templates/apps.yaml) and [data manifest](helm/platform/templates/data.yaml). The API and worker have separate Deployments. Redis is disposable and carries identifiers. The local PostgreSQL StatefulSet requests a ReadWriteOnce persistent volume. On AKS, the chart omits that database and connects to a managed server. Local PVC retention cannot protect against deleting a Kind node. Keep a verified backup before cluster teardown.

### Diagnose the first boot

The first installation recorded two API and worker restarts while the database was initializing. Read the startup retry loop in [src/app.py](src/app.py). It retries transient database connection errors up to 25 attempts with two-second delays. This bounded wait leaves persistent failures visible.

- **Startup** allows the process to initialize before other probes take over. A process that exits still restarts. A longer probe window alone cannot repair an unhandled startup exception.
- **Readiness** runs a PostgreSQL query and Redis ping. Failed readiness removes the pod from normal Service traffic. A worker backlog can exist while the API remains ready.
- **Liveness** checks that the process answers and, for the worker, that its heartbeat remains recent. Restarting every replica when a shared database fails would add pressure during recovery.

```bash
labctl get events --sort-by=.metadata.creationTimestamp | tail -20
labctl logs deployment/enterprise-ai-api --tail=30
labctl logs deployment/enterprise-ai-worker --tail=30
labctl get pods -o custom-columns='NAME:.metadata.name,RESTARTS:.status.containerStatuses[0].restartCount'
```

If a pod restarted, use `labctl logs POD_NAME --previous` for its prior process. If the pod never started, inspect its events and volume bindings before looking for application logs.

### Remove one worker and prove replacement

Only perform this against the dedicated Kind release. The brief worker interruption delays indexing on a single-replica cluster.

```bash
(
set -eu
[[ "$KCTX" == kind-* ]] || exit 1
old=$(labctl get pod -l instance=enterprise-ai,role=worker -o jsonpath='{.items[0].metadata.name}')
labctl delete pod "$old" --wait=true
labctl rollout status deployment/enterprise-ai-worker --timeout=180s
labctl wait --for=condition=Ready pod -l instance=enterprise-ai,role=worker --timeout=180s
labctl get pod -l instance=enterprise-ai,role=worker
)
make smoke-test
```

The Deployment controller restores the desired count via its ReplicaSet. Check for a new pod name and a ready worker. A PodDisruptionBudget limits voluntary evictions where replicas allow it. It cannot prevent a direct pod deletion or repair data loss.

### Upgrade and reverse a change

```bash
(
set -eu
[[ "$KCTX" == kind-* ]] || exit 1
labhelm upgrade enterprise-ai helm/platform --reuse-values \
  --set worker.replicas=2 --wait --timeout 3m
labctl get deployment enterprise-ai-worker
labhelm history enterprise-ai
)
make rollback
make smoke-test
labhelm history enterprise-ai
```

The local lifecycle test installed revision 1, upgraded to 2, replaced a worker, rolled back to 1 as revision 3 and upgraded again to 4. Rollbacks create new history entries. Changing the replica count demonstrates revision management. To observe a rolling pod replacement, change a pod template setting such as `worker.resources.limits.cpu`. The chart sets `maxUnavailable=0` and `maxSurge=1`. A rolling update can temporarily require capacity for one extra pod. Check quota, rollout events and readiness if it stalls.

## 5. Choose the scaling signal and read the telemetry

```bash
make load-test
# Metrics Server is an additional install on Kind. Verify it before running top.
labctl get hpa
labctl top pods
# This separate endpoint shows the Compose instance.
curl -fsS http://127.0.0.1:18080/metrics \
  | grep -E '^platform_(queue_depth|tokens_total|request_seconds_count|inference_seconds_count)'
```

[The acceptance client](scripts/check.py) checks rejection of an invalid token, duplicate ingest, indexing, the expected PostgreSQL citation, abstention and metrics. Its load mode uses six threads. Record count, concurrency, model mode, median, p95, CPU requests and the machine used. Use the same workload for comparisons. A localhost port-forward reaches a single backend pod. It cannot establish multi-node throughput.

**CPU pressure.** Read [the scaling template](helm/platform/templates/scaling.yaml). The HorizontalPodAutoscaler (HPA) compares measured CPU use with the requested CPU. A pod requesting 80 millicores and consuming 160 millicores reports 200% utilization. The limit and the request have different jobs. A request affects scheduling and the utilization denominator. A limit controls how much CPU time the container can consume.

During the local Kind autoscaling run, the API target was temporarily set to 30% with a two-replica cap. The API reached two Ready pods and the observed utilization was 600% of its request. A separate extractive check on the revised image completed 100 requests at concurrency six, with a median of 155.8 ms and p95 of 318.2 ms on the shared development machine. Removing the test settings restored the development profile. That reset is distinct from observing automatic scale-down. The normal development profile has the HPA disabled. If HPA metrics show `<unknown>`, check Metrics Server readiness and CPU requests before tuning thresholds.

To reproduce the scaling exercise in a disposable cluster with a working Metrics Server, temporarily enable the HPA and watch it while a client runs. If `labctl top pods` fails, first install and configure the approved Metrics Server release for your lab. Keep TLS verification enabled in customer environments.

```bash
(
set -eu
[[ "$KCTX" == kind-* ]] || exit 1
labctl top pods
labhelm upgrade enterprise-ai helm/platform --reuse-values \
  --set api.hpa=true,api.replicas=1,api.max=2,api.targetCPU=30 --wait
trap 'labhelm rollback enterprise-ai 0 --wait --timeout 3m' EXIT
REQUESTS=1000 make load-test &
client=$!
for i in {1..12}; do
  labctl get hpa enterprise-ai-api
  labctl get deploy enterprise-ai-api
  sleep 5
done
wait "$client"
)
```

A quick client may finish before the controller samples it. Use a longer run on the same disposable cluster if needed. The rollback trap restores only the previous namespace release. Run the drill with exclusive ownership of the lab.

**Queue pressure.** KEDA reads the Redis `index` list every ten seconds and targets 20 queued IDs per worker. A queue of 80 items suggests four workers if within the configured bounds. The generated HPA and stabilization rules control the exact timing. Keep at least one worker for redispatch of documents whose original notification was lost. Scaling to zero solely from Redis depth could strand an unnotified record. Before increasing the ceiling, check database connections, locks, and the fraction of duplicate indexing work.

**Node pressure.** HPA and KEDA request additional pods. The AKS cluster autoscaler adds eligible nodes for pods that cannot be placed. Adding nodes cannot resolve an invalid image reference, denied egress or a misspelled node selector.

### Read the right metric

Prometheus scrapes time series. Grafana visualizes queries against those series. OpenTelemetry exports request traces to a configured OTLP collector. They answer different operational questions. Use a five-minute window with traffic and a working scraper for the following PromQL.

| Question | Query |
| --- | --- |
| How long does the 95th percentile request to `/ask` take in seconds? | `histogram_quantile(0.95, sum by (le) (rate(platform_request_seconds_bucket{route="/ask"}[5m])))` |
| What fraction of requests returned a server error? | `(sum(rate(platform_request_seconds_count{status=~"5.."}[5m])) or vector(0)) / sum(rate(platform_request_seconds_count[5m]))` |
| Are workers indexing, skipping duplicates or failing? | `sum by (result) (rate(platform_jobs_total[5m]))` |
| Is the shared queue backing up? | `max(platform_queue_depth)` |
| What is the model's reported token rate? | `sum(rate(platform_tokens_total[5m]))` |
| Is inference slower than extraction? | `histogram_quantile(0.95, sum by (le,mode) (rate(platform_inference_seconds_bucket[5m])))` |

Each pod sees the **same** Redis list. Summing depth across replicas multiplies the backlog. A missing or NaN depth should trigger a scrape or connectivity check. Zero tokens can mean extractive mode or a provider that omitted usage. The API request histogram spans retrieval and answer generation. The inference timer only spans the answer operation.

Use the project’s monitoring configuration as a starting point for the deployment. For OTLP, set the collector base URL and permitted CIDR together. The application enables FastAPI instrumentation only when `OTEL_EXPORTER_OTLP_ENDPOINT` is present. Verify a trace arrives at the collector before claiming tracing coverage. Inspect structured logs for route, outcome, duration and index error type. Keep question text, source documents and authorization headers out of logs.

## 6. Run local inference and evaluate spoken questions

First record extractive behavior. Then bring up the approved local model. On a Mac with Ollama installed, use a dedicated loopback listener on port 18434. If the service is already listening, reuse it. A first-time pull needs network access and local storage. In a restricted environment, provision the approved weights offline instead.

```bash
# Terminal 1, only if a local server is needed
make model-server
```

```bash
# Terminal 2
export OLLAMA_HOST=127.0.0.1:18434
export OLLAMA_URL=http://127.0.0.1:18434
ollama pull qwen2.5:1.5b
make local-model
python3 scripts/check.py
```

`make local-model` builds `policy-writer` from [the Modelfile](models/Modelfile), recreates the API with the model endpoint and ingests the runbook. [The Compose override](compose.ollama.yaml) lets the API inside Docker Desktop reach the host endpoint. A container's `localhost` would address that container. If host access fails, verify the Docker Desktop route and model listener. Avoid exposing the unauthenticated model port to a LAN. The API sends `/v1/chat/completions` requests with a low temperature and a bounded output. Compare `mode`, answer text and citations for the same question before and after switching. If the configured model is unavailable, check the reported HTTP 502 and the inference failure metric.

### Create a reviewable question set

```bash
mkdir -p .local
trial=$(mktemp -d .local/review.XXXXXX)
python3 scripts/synthesize.py docs/operations.md "$trial/questions.jsonl" --endpoint "$OLLAMA_URL"
python3 - "$trial/questions.jsonl" <<'PY'
import hashlib, json, sys
from pathlib import Path
lines = Path("docs/operations.md").read_text().splitlines()
for raw in Path(sys.argv[1]).read_text().splitlines():
    row = json.loads(raw)
    n = int(row["source"].rsplit("#L", 1)[1])
    source = lines[n - 1].strip()
    assert source == row["answer"]
    assert hashlib.sha256(source.encode()).hexdigest() == row["sha256"]
    print(n, row["review"], row["question"])
PY
```

[The generator](scripts/synthesize.py) asks the local model to write questions. The reference answer comes directly from a line of the runbook. The script checks grounding, rejects certain answer leaks and stores provenance. A matching checksum proves that the reference still matches its source line. It cannot establish that the question is unambiguous. Review each candidate and keep held-out documents separate from training material. No fine-tuning occurs in this step.

### Separate speech errors from evidence errors

Follow the [speech prerequisites](audio/README.md) for the local Whisper checkpoint, voice and FFmpeg. Start `./audio/run.sh` in another terminal. From the shell that retains `trial`, run the following.

```bash
curl -fsS http://127.0.0.1:18765/readyz
python3 audio/demo.py "$trial/questions.jsonl" "$trial/speech" --api-port 18080
jq '.summary' "$trial/speech/report.json"
jq '.samples[] | select(.edits > 0 or .evidence_hit == false) |
    {question,transcript,edits,words,evidence_hit}' "$trial/speech/report.json"
```

In the recorded runbook trial, eight synthesized questions yielded five edits over 96 normalized words, about **5.2% word error rate**, and eight evidence hits. The trial used synthesized speech and a small, related source set. An evidence hit means the source text occurred in a retrieved passage. Score the final answer separately. Track four failure modes independently.

1. A transcription error changed an important term.
2. The transcript was accurate but the lexical projection missed the correct passage.
3. Retrieval succeeded but the model misstated the evidence.
4. The question or expected answer was ambiguous and needs human review.

## 7. Inspect a GPU deployment before spending money

```bash
helm template enterprise-ai helm/platform -n enterprise-ai \
  -f helm/platform/values-prod.yaml \
  --set inference.enabled=true,inference.offline=true \
  --set-string inference.storageClass=managed-csi-premium \
  --show-only templates/inference.yaml
```

Read [the vLLM StatefulSet](helm/platform/templates/inference.yaml) beside [the AKS GPU pool](infrastructure/terraform/modules/compute/aks.tf). Rendering the manifest does not allocate a GPU.

- **Placement.** The label `workload=inference` selects the intended pool. The toleration permits the taint `nvidia.com/gpu=present:NoSchedule`. The request reserves an actual device advertised by the NVIDIA device plugin. A toleration alone cannot reserve hardware.
- **Memory.** The 8 GiB container memory request is host RAM. Device VRAM must also fit model weights, runtime, concurrent sequences and attention cache. The chart bounds context to 4,096 tokens and ties tensor parallelism to GPUs per replica. Asking for two GPUs cannot be satisfied by one single-GPU node.
- **Storage.** Each replica has a separate ReadWriteOnce cache claim. Offline mode requires a populated cache containing the exact model and tokenizer. An empty disk with downloads disabled fails initialization. Stage and verify approved artifacts before cutover.
- **Readiness.** vLLM exposes `/health`. Its startup window allows up to 90 checks at ten-second intervals. Client deadlines, node provisioning and rollout timeouts must account for model startup. Persistent caches reduce repeated downloads but still require loading weights into device memory.
- **Isolation.** The API calls the internal inference Service on port 8000. The [network policies](helm/platform/templates/network.yaml) constrain traffic by role and destination. NetworkPolicy needs an enforcing CNI. Inspect enforcement independently before treating a Kind test as evidence of network isolation.

For an approved GPU cluster, inspect node allocatable devices, pending pod events, image pull status, PVC binding and model-server logs in that order. If device inventory is missing, check the driver and device plugin. If the model runs out of memory, reduce concurrency or context, choose a smaller approved model or change the GPU SKU. More API replicas cannot add VRAM.

## 8. Trace Terraform, AKS and Helm end to end

Run the infrastructure checks from the root without a cloud login. The final command starts and removes a local isolated PostgreSQL container.

```bash
(
set -eu
cd infrastructure/terraform
terraform fmt -check -recursive
terraform init -backend=false -lockfile=readonly
terraform validate
for stage in dev staging prod; do
  terraform test -var-file="environments/$stage/terraform.tfvars"
done
trivy config --severity HIGH,CRITICAL --exit-code 1 .
./tests/bootstrap.sh
)
```

`terraform init` installs the locked provider. `validate` checks the input and resource schema. Mocked plans evaluate the real Terraform expressions and control assertions without contacting Azure. Seven test runs passed for each environment. The bootstrap drill creates an application role, reruns safely, rejects a different principal with the same name and inserts a vector as that restricted role. The test simulates the Entra database functions. Only a live tenant can prove actual token exchange.

### Read the dependency graph

| Read in order | What the files establish | What to change for another customer |
| --- | --- | --- |
| [Root and inputs](infrastructure/terraform/main.tf) | One environment and subscription-specific resource group, common tags and module inputs | Confirm owner, region, network plan, billing tags and node quotas. |
| [Network module](infrastructure/terraform/modules/network/main.tf) | Node, private endpoint and PostgreSQL subnets. Optional hub peering and firewall routes. | Reserve three non-overlapping /16 ranges. Prod requires a hub, routes and permitted egress. |
| [Private services](infrastructure/terraform/modules/data/private.tf) | ACR image storage, Key Vault, private endpoints and DNS links | Verify the build runner and cluster resolve the same private addresses. |
| [Database](infrastructure/terraform/modules/data/postgres.tf) | Managed PostgreSQL with TLS, Entra-only authentication, allowed vector extension and environment-specific backup policy | Check versions, region, capacity and recovery objectives. Run the [bootstrap](infrastructure/terraform/bootstrap-postgres.sh) from the private network. |
| [Compute and federation](infrastructure/terraform/modules/compute/) | Private AKS with Cilium, KEDA, CSI, CPU and optional GPU pools, separate managed identities | Match the service-account subject and protect administrator group membership. |
| [Terraform outputs](infrastructure/terraform/outputs.tf) and [Helm settings](helm/platform/templates/config.yaml) | Cluster and registry names, tenant, application client ID, database host, user and CIDR | Match deployment environment variables to the selected state. Keep application secrets in the private vault. |

A Terraform plan compares desired infrastructure with managed state and provider observations. The actual cloud backend uses an Azure Blob lease. Separate environments need separate state keys and access grants. Losing the state can cause Terraform to propose duplicate infrastructure. Protect the backend with versioning, private access and a tested recovery procedure. The generated Helm manifests have their own revision history, so a rollback changes Kubernetes resources without mutating the AKS network or PostgreSQL tier.

**Trace the credentials.** GitHub Actions obtains a short-lived OIDC token scoped to the chosen protected environment. Entra exchanges it for a plan or release identity. The release identity can push the image and update the namespace. A kubelet uses its own identity to pull the image. Inside the pod, the workload identity webhook projects a token for the trusted service account. The Azure SDK obtains a PostgreSQL access token, and the Key Vault CSI integration supplies the application secrets.

The managed identity's client ID selects the workload identity. Its principal ID identifies the service principal mapped to the database role. Swapping them can produce a valid-looking configuration that fails at connection time. Verify the issuer, audience, namespace, service-account spelling, actual database role mapping, certificate chain and DNS before changing permissions.

### Make a real configuration change without a cloud bill

1. Read [the dev capacity limits](infrastructure/terraform/environments/dev/terraform.tfvars) and [the pool validation rule](infrastructure/terraform/variables.tf). Predict what will happen if the GPU ceiling becomes five.
2. Run `terraform -chdir=infrastructure/terraform test -var-file=environments/dev/terraform.tfvars -filter=tests/platform.tftest.hcl`. The negative test succeeds only when Terraform rejects the out-of-bounds pools.
3. In a development branch, change the dev CPU maximum from three to four and rerun validation. Use [the cost model](infrastructure/terraform/COSTS.md) to distinguish a higher ceiling from a higher floor. The maximum monthly exposure grows by roughly $160 for that additional continuously occupied node. Baseline capacity is unchanged.
4. Revert only your edit when done. Explain why an additional worker replica may raise queue throughput without adding a node, and what would cause an additional node to appear.

### Review the release like an on-call engineer

[The infrastructure workflow](.github/workflows/terraform.yml) verifies changes without Azure on pull requests. A separate main-only dispatch obtains a real plan through OIDC in a protected environment. No workflow applies Terraform. [The release workflow](.github/workflows/release.yml) requires an approved main commit, an enabled environment, a private runner and an explicitly selected action. Configure required reviewers in GitHub before enabling it. YAML naming an environment alone cannot enforce approval.

Trace the image from Docker build to Trivy scan, ACR publication, digest comparison and Helm installation. A tag can move. A digest identifies the exact content. The pull request scanner fails on fixable high or critical issues. The stricter release scanner stops on every high or critical finding, including those without a published fix. When a base-image vulnerability has no upstream fix, keep the block visible and assess vendor remediation or an alternative supported base. Retest actual application behavior on the new base.

Helm waits for resource readiness during upgrade. The in-cluster smoke test runs afterward. If that later check fails, select a known good release revision and request a rollback. Confirm that its image digest is still present, its data schema is compatible and its secrets remain valid. The [operator runbook](infrastructure/terraform/README.md) covers provisioning dependencies, protected environments, manual release and recovery. No AKS, live OIDC, real GPU workload or production deployment was exercised by the local checks.

## 9. Prepare a customer deployment

Before a site visit, ask who owns data access, which traffic may leave the site, whether GPU capacity is reserved, how updates arrive, and how quickly service and data must recover. Turn the answers into acceptance checks.

| Constraint | Delivery check |
| --- | --- |
| No outbound internet | Mirror base images, application images, Redis, pgvector, vLLM, device plugins and model artifacts. Transfer verified digests and approved licenses. Use local DNS and an internal registry. Run the document workflow with external egress denied. |
| On-premises Kubernetes | Replace Azure-specific identity, secret, storage and database integrations with the site's supported equivalents. Verify CSI provisioning, policy enforcement and backup restoration. Keep the Helm service boundaries. |
| Restricted user data | Test authorization before retrieval. Verify diagnostics omit document text and tokens. Keep evaluation output and speech recordings in a controlled workspace. |
| CPU-first pilot | Use extraction first. Measure retrieval quality and latency on reviewed documents. Enable optional local generation only after the baseline is understood. |
| Slow private network | Test image pulls and cold model loads independently. Cache model artifacts close to the nodes and account for larger rollout windows. |
| Interrupted rollout | Reproduce a worker replacement, an unready dependency and a Helm rollback. Demonstrate a restored query against a fresh database. |

The local speech adapter and operator console are workstation tools. Leave them on loopback. The cluster API and worker are the deployable data path. For a new agent, give it scoped access to the API, preserve source references in its output and add a permission check before any external action. A successful document request does not grant authority to send messages, edit records or trigger purchases.

### Transfer the design across two existing services

- [Humanize's card service](https://github.com/0xArx/Humanize/pull/1) isolates CPU-intensive rendering from a host dashboard that can execute commands. Compare its bounded rendering concurrency and HPA with this platform's queue consumers. Explain why the host dashboard remains local and why the renderer needs no database here.
- [Jevegis's guardrail service](https://github.com/0xArx/jevegis/pull/1) wraps a provider-specific contract and shared database limits. Compare its local fixture outage, readiness response and rate-limit behavior with the document worker recovery drill. Explain why its deployment retains the existing provider contract instead of substituting this project's model server.

## 10. Build independent operating skill

| Week | Work to complete | Evidence to keep |
| --- | --- | --- |
| 1 · Application | From a clean checkout, ingest the runbook and trace one answer from HTTP to PostgreSQL. Compare extractive and model-backed responses. | The source passage, mode and why an unrelated query abstained. |
| 2 · Reliability | Repeat the stopped-worker and database restore drill. Explain the commit boundary, notification gap and duplicate protection. | Queue length and row counts before and after recovery, restored dimensions and elapsed time. |
| 3 · Kubernetes | Deploy to Kind, inspect endpoints and PVCs, replace a worker, change the pod template, reverse the release. | Revision history, pod identities and acceptance test after rollback. |
| 4 · Scaling | Compare requests with CPU use. Run the same load before and after one controlled resource change. Trace the Redis trigger separately. | Count, latency distribution, CPU, observed replica counts and port-forward limitations. |
| 5 · Enterprise infrastructure | Run every Terraform test, inspect the Azure network path and explain which identity does each job. Calculate a customer budget with and without a GPU. | A reviewed diagram, test log, unresolved scan findings and explicit cost assumptions. |
| 6 · Customer handover | Run the system end to end without reading this guide. Ask another engineer to choose one dependency failure. Diagnose, recover and explain the result. | A short incident timeline, evidence of recovery, a preventive change and clearly stated cloud validation gaps. |

Before stopping the lab, save the evidence you need and restore-test any data you care about. `docker compose down` retains the normal named database volume. `make cluster-down` deletes the disposable Kind cluster and its node-local storage. Stop the console and speech processes in their own terminals. Leave shared cluster contexts and unrelated Docker projects untouched.
