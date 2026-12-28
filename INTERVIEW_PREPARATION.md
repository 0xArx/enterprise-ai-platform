# Interview preparation for enterprise AI delivery

Use these questions for a design interview, a customer discovery call or a troubleshooting exercise. Give your answer aloud before reading the notes. Start with a requirement, point to a decision in the implementation, explain a failure mode and finish with a test that could change your mind.

The main case study is this repository. Two smaller services demonstrate different operational needs. [Jevegis](https://github.com/0xArx/jevegis/pull/1) calls an external typed judgment API and tracks usage in Supabase. [Humanize](https://github.com/0xArx/Humanize) keeps personal identity data on the workstation while a separate renderer exports approved public contact fields. These projects are independent. Their inclusion here does not imply that they exchange customer data.

| Practice session | Questions | Evidence to have open |
| --- | --- | --- |
| Customer design review | 1–6 | [Deployment operations](docs/operations.md), [HTTP handlers](src/app.py) |
| Retrieval and evaluation | 7–14 | [Retrieval code](src/retrieval.py), [acceptance checks](scripts/check.py) |
| Distributed processing | 15–21 | [Persistence and dispatch](src/store.py), [scaling](helm/platform/templates/scaling.yaml) |
| Kubernetes operations | 22–30 | [Workloads](helm/platform/templates/apps.yaml), [data services](helm/platform/templates/data.yaml) |
| Private Azure infrastructure | 31–38 | [Terraform modules and setup](infrastructure/terraform/README.md) |
| Inference and model lifecycle | 39–44 | [vLLM workload](helm/platform/templates/inference.yaml), [local model](models/Modelfile) |
| Incident response and delivery | 45–54 | [Release workflow](.github/workflows/release.yml), [cost model](infrastructure/terraform/COSTS.md) |

## Customer design review

### 1. A customer asks for a private AI assistant. What would you establish first?

Map the data flow with the customer. Establish who may read which documents, whether content may leave the site, where logs can go, expected query and ingestion traffic, evidence requirements and recovery objectives. Ask for one representative runbook, one answerable question and one question that should be refused. Turn those into an acceptance test before choosing a model or requesting GPU quota.

### 2. Walk through the business transaction from upload to answer.

A client submits a title and text to `POST /documents`. PostgreSQL retains the text and returns an ID. A worker receives an ID through Redis and writes passages and vectors in one transaction. The client polls `GET /documents/{doc}` until ready. A call to `POST /ask` ranks ready passages and returns evidence with an extract, a generated answer or an abstention. A 202 response acknowledges ingestion. Searchability is a separate milestone.

### 3. How would you demonstrate business value without a model benchmark?

Ask a support engineer to diagnose the startup incident in [the operations record](docs/operations.md). Measure the time to find the correct source, whether the response cites the relevant passage and how often reviewers override it. Compare with the existing manual procedure using the same tasks. Track correctness on unanswerable questions separately. A fast, plausible diagnosis with the wrong evidence can extend an outage.

### 4. Why have a local path, a Kind deployment and an AKS design?

Compose makes an integration defect cheap to reproduce. Kind adds scheduling, Service discovery, storage claims, probes and rollout behavior. An approved AKS pilot must also prove tenant identity, private DNS, registry access, quotas and the customer firewall. Keep the same API contract and replay an agreed acceptance suite at every transition. Record environment and image digest alongside each result.

### 5. Can several departments with different permissions share this deployment?

The current authorization boundary is one collection per deployment with a bearer credential. The retrieval query considers every ready document in that collection. For an initial rollout, isolate applications, credentials, databases and network paths. For shared tenancy, derive a tenant identifier from verified identity, enforce it in database access and retrieval, and scope deduplication, queues and quotas to that tenant. Test cross-tenant denials before importing real records.

### 6. Which parts of an existing AI product should stay off the cluster?

Choose the smallest independently useful workload. Humanize's card renderer receives a bounded contact object, renders a PDF or vCard in memory and returns it. Identity files, dashboard and keystore stay local. Jevegis benefits from replicated API pods because customers share a network endpoint and use centralized quotas. A desktop-only workflow with no concurrent users may gain little from another deployment.

## Retrieval and evaluation

### 7. What does the platform store in pgvector?

The baseline case-folds words, removes common terms and hashes each term into one of 384 buckets. Counts are normalized to unit length when possible. The result supports cosine ranking with low CPU overhead and no model downloads. It remains a lexical representation. Synonyms may share no terms, and unrelated terms can share a bucket. Demonstrate both limitations with a small labeled query set.

### 8. How do you prevent unrelated passages from becoming answers?

The SQL query considers only ready documents, orders by cosine similarity and breaks ties with document and passage identifiers. It takes five candidates. Application code requires a score above 0.13 and at least one shared retained term, then keeps at most three. An empty result produces an abstention without calling inference. Tune the threshold against labeled false positives and missed answers in the customer's vocabulary.

### 9. How would you tell a retrieval problem from a generation problem?

Inspect the returned passage references using an approved test collection. If the supporting passage is missing, check ingestion status, boundaries, vocabulary and rank before changing the model. If the evidence is present, compare the extractive answer with the generated answer for the same passages. Replay the generator with a curated evidence set to isolate prompt behavior. Report the two failure rates separately.

### 10. Why can chunking lose a correct answer?

The current splitter preserves paragraph breaks and caps long passages around 900 characters, using a nearby space where possible. A heading, exception or qualifier may fall outside the retrieved passage. Sample misses and compare section-aware chunks, repeated headings or modest overlap. Measure recall, duplicate evidence, index growth and prompt length together. Re-index under a version so the experiment can be reversed.

### 11. How would you move to a learned embedding model safely?

Choose one approved model and record the tokenizer, dimensions, normalization and version. Build a separate vector column or versioned table and backfill it without disturbing current queries. Apply the same encoder to questions. Compare retrieval recall, latency, memory and abstentions on held-out data. Retain the old path during cutover. A matching dimensionality alone gives no guarantee that two embedding spaces are comparable.

### 12. What happens as the passage table grows?

The baseline performs an exact ranking and can spend time scanning and sorting. Measure with a representative dataset and `EXPLAIN (ANALYZE, BUFFERS)` in a test database. Evaluate a pgvector index against that exact baseline. Use an index-compatible distance ordering with a limit and inspect the resulting plan. Measure recall after eligibility filters, write cost and memory before accepting approximate search.

### 13. How would you contain instructions embedded in retrieved documents?

Treat passages as untrusted evidence. The model receives a system instruction to ignore directions inside them, and the answering path has no tool-execution capability. Keep authorization and any side-effect approvals outside the model. Test documents that contain irrelevant instructions and check the cited facts. If a customer proposes a third-party guardrail, obtain permission for that additional data flow before sending any content.

### 14. How can local question generation improve evaluation without grading itself?

[The synthesis script](scripts/synthesize.py) asks a loopback Ollama model to write a question from a source line. It retains that line as the reference, stores provenance and a checksum, filters weakly grounded candidates and marks accepted rows for review. Reviewers must check ambiguity, answer leakage and source validity. Split by source document before tuning thresholds to avoid measuring memorization of nearly identical passages.

## Distributed processing

### 15. Why put only document IDs in Redis?

PostgreSQL is the durable record of document text and indexing state. Small IDs reduce queue payloads and limit duplication of sensitive content. The worker fetches the latest eligible row under a lock. The trade-off is another database dependency. Track database latency and age of the oldest pending document alongside Redis length so an empty list cannot conceal undispatched work.

### 16. A process exits between database commit and Redis notification. Is the document lost?

The committed row remains pending. A worker runs dispatch about every five seconds and can send rows with no notification or a stale notification older than 45 seconds. A database lock with `SKIP LOCKED` helps concurrent dispatchers divide eligible rows. Recovery depends on a healthy worker, a reachable database and a functioning queue. Test by interrupting Redis and verifying eventual readiness after restoration.

### 17. Could a document be processed twice?

Yes. A queue write could succeed while a transaction updating the notification timestamp fails, or an interrupted consumer could cause a retry. Indexing locks the document row and checks that it is still pending. Passage writes and the ready flag commit together. A later delivery observes the completed state and records a duplicate. Describe this as retryable delivery with idempotent database effects.

### 18. What would a duplicate document with a different title do?

The unique digest is over the text. The conflict path returns the existing ID and retains the original title. That is convenient for replays, but two documents can have identical text and different ownership or retention rules. For that use case, separate source identity and version from the content digest. Carry the source authorization through every lookup and deletion path.

### 19. Why keep a worker running when the queue is empty?

The worker also repairs missed notifications. If Redis loses its contents and every worker is scaled to zero, a Redis-only trigger may see no signal to wake up. The supplied profiles keep a positive minimum. A design that scales workers to zero would need an independent dispatcher or another trigger based on durable pending rows, along with a tested recovery path.

### 20. How does the KEDA trigger convert backlog into worker capacity?

When enabled, the Redis trigger watches the `index` list with a target length of 20 per worker. A queue of 80 suggests roughly four workers, subject to replica bounds, polling and autoscaler behavior. A 10-second polling interval and a configured cooldown do not guarantee a particular reaction time. Measure complete indexing latency and database utilization while increasing concurrency.

### 21. What would you do if one malformed document keeps returning to the queue?

Correlate the error counter with the oldest pending IDs using an authorized troubleshooting session. Do not copy the body into logs. The baseline retries incomplete work and has no dedicated quarantine queue. Add bounded attempts, a durable failure state, sanitized error categories and a reviewed replay operation. Verify that other documents continue to progress when one repeatedly fails.

## Kubernetes operations

### 22. Which workloads use Deployments, and which use StatefulSets?

The API and worker use Deployments. Their state survives pod replacement in PostgreSQL. Local PostgreSQL uses a StatefulSet with a persistent claim. Optional vLLM replicas use stable per-replica caches. Redis runs as a single StatefulSet with persistence disabled because the database can reconstruct outstanding work. The controller type alone gives neither replication nor backup coverage.

### 23. Why separate startup, readiness and liveness probes?

Startup gives the process time to initialize. Readiness checks PostgreSQL and Redis before Service traffic is routed. Liveness checks process responsiveness and detects a worker heartbeat older than 90 seconds. Restarting every pod during a temporary database outage can create a reconnection storm. In Jevegis, an upstream fixture outage produced readiness 503 and liveness 200, which is the distinction to demonstrate.

### 24. What did the first Kind installation reveal about startup ordering?

The [operations record](docs/operations.md) notes that the API and worker each restarted twice while PostgreSQL initialized. Starting all resources together does not guarantee database availability. The application retries operational errors during migration with a bounded delay and uses a transaction-scoped advisory lock to serialize schema initialization. Reproduce a cold start and inspect restart counts. Permanent configuration errors should eventually surface to the operator.

### 25. A pod is Ready, but another service cannot reach it. What do you inspect?

Start from an allowed client in the caller's namespace. Check name resolution, Service port, EndpointSlice addresses, target port, application bind address and both ingress and egress policies. A successful port forward narrows the search but can bypass the normal path. Jevegis adds a Helm test pod that calls the Service by DNS name. Test the ingress and certificate separately when enabled.

### 26. How do requests and limits change a scaling result?

Requests influence placement and form the denominator for CPU utilization. A pod averaging 100 millicores against a request of 250 millicores reports 40% utilization. The same work against a 50 millicore request reports 200%. CPU limits can add throttling. Exceeding a memory limit can cause termination. Use measured sustained load, peaks and throttling data when sizing the request and limit.

### 27. How would you explain an HPA scaling decision on a whiteboard?

Start with current replicas multiplied by observed utilization divided by the target, then round up. Three pods averaging 100% against a 65% target suggest five. The controller also considers tolerance, missing samples, readiness, stabilization and configured bounds. Check HPA conditions and actual Ready pods. When no node can fit a requested pod, cluster capacity becomes a separate problem.

### 28. Why might scaling the API make a latency incident worse?

More API replicas can open more database connections or increase concurrency against a fixed model endpoint. CPU may remain low while requests queue on network I/O. Compare request latency, database saturation, inference latency, errors and queue wait before expanding capacity. Limit concurrency or reject excess traffic predictably until the bottleneck is understood. Model serving and document indexing need independent capacity decisions.

### 29. How would you prove a rollout and rollback work?

Capture the deployed image digest and Helm revision. Change a pod-template setting, watch a new ReplicaSet become Ready, exercise the service, then roll back and verify restored behavior. Jevegis locally changed a CPU request and restored the prior release. That verifies configuration rollback. A binary rollback test also needs two distinct immutable images and compatible schema versions.

### 30. What does a PodDisruptionBudget protect?

It constrains voluntary disruptions that use the eviction API. The platform emits budgets for replicated API and worker workloads. The rolling update strategy separately sets zero unavailable replicas and allows one surge. Check headroom before a drain or upgrade. A failed node can still take multiple pods down together, so placement across machines and zones matters as much as replica count.

## Private Azure infrastructure

### 31. Where do Terraform and Helm meet?

[Terraform](infrastructure/terraform/main.tf) composes network, data and compute resources. Helm defines application objects inside the resulting cluster. A release needs the registry address, workload identity client ID, vault name, database hostname, database subnet and matching namespace and service account. Validate those inputs as a contract. Keeping cloud provisioning separate lets application releases proceed without changing the customer's network.

### 32. What does a local Terraform test actually establish?

Formatting checks consistency. Initialization with the backend disabled and a reviewed lock file installs provider schemas without opening remote state. Validation checks configuration against those schemas. Mock-provider tests exercise decisions such as production high availability and invalid capacity limits. A live plan still needs correct subscription access and state. Even a successful plan cannot prove runtime DNS, quotas or application permissions.

### 33. How do you keep two environments from corrupting each other's state?

Use separate backend containers or scoped state paths with distinct permissions and separate initialization caches. The Azure Blob backend uses a lease to serialize writers to the same state. Environment input files alone do not isolate state. On lock contention, identify the owning run and check for active operations before recovery. Preserve state versions and restrict both plans and state like sensitive material.

### 34. Which identities need access to which resources?

The AKS control plane manages the configured network scope. The kubelet identity pulls from ACR. The federated workload identity reads the dedicated Key Vault and has a separately established PostgreSQL role. A deployment runner needs limited release and image publishing permissions. A planning identity needs cloud read access and access to its state container. Keep bootstrap administrator privileges out of each routine workload.

### 35. The pod starts, but the vault volume will not mount. Where do you look?

Read sanitized mount events and check the CSI driver and Azure provider pods. Compare the AKS issuer, federated subject, tenant and client ID with the deployed namespace, service account annotation and workload identity label. Then check vault permissions, secret names, DNS and private connectivity. A valid token can still be denied by resource permissions or blocked by a firewall.

### 36. How does the application connect to PostgreSQL without a stored Azure password?

In Azure mode the application requests a PostgreSQL access token through the Azure credential chain and passes it to psycopg. The chart supplies the service hostname and verifies the TLS certificate and hostname. Bootstrap must bind the correct Entra principal to a SQL role and enable the vector extension. A cloud role assignment alone cannot establish table privileges. Check token acquisition, TLS and SQL authorization independently.

### 37. A private registry and database work from a node, but the release runner fails. Why?

The runner may have a different resolver or route table. Verify private AKS, ACR, vault and state endpoints from the actual runner. The database uses a delegated subnet and a private DNS zone. ACR and the vault use private endpoints. Peering enables network paths but does not configure DNS forwarding. Check both routing directions and use the original database hostname for TLS verification.

### 38. Is a private AKS control plane enough for a restricted site?

The control plane restricts API access. Egress needs its own design. The production network module routes node default traffic through an existing hub appliance. The customer must approve the peering, DNS, forwarding and firewall rules. The cluster uses Azure CNI Overlay with Cilium policies for workload traffic. Test approved destinations and expected denials from representative pods. Review token exchange, model downloads, updates and telemetry one by one.

## Inference and model lifecycle

### 39. What are the three answer paths, and when should each be used?

If no passage passes retrieval filters, the API abstains. If evidence exists and no model URL is configured, it returns the first passage in extractive mode. With a configured OpenAI-compatible endpoint, it sends the selected evidence and question for a generated answer. A provider failure returns 502. An explicit failure lets the customer distinguish unavailable inference from insufficient evidence.

### 40. Can Ollama and vLLM be exchanged just by changing a URL?

The application's client expects a chat-completions endpoint, a configured model name and a compatible JSON response. The local Ollama override targets Qwen2.5 1.5B. The Helm option routes to an internal vLLM service. Test authentication, prompt formatting, context limits, token reporting, timeout behavior and the exact served model name. Matching HTTP schemas do not guarantee matching answers or performance.

### 41. An inference pod stays Pending. What would you check before changing application code?

Read scheduler events and the PVC state. The chart selects nodes labeled `workload=inference`, tolerates the GPU taint and requests an integer number of `nvidia.com/gpu` devices. Check node pool limits, regional quota, driver health, device plugin registration, allocatable devices and volume zone constraints. A running GPU VM must also advertise the requested Kubernetes resource before the scheduler can place the pod.

### 42. How does the chart handle model weights in an offline environment?

Each inference replica has a persistent cache claim under `/cache`. Offline mode expects a compatible model snapshot and tokenizer to be available there. Review licenses, record checksums and preload every required claim through the customer's approved process. A larger replica count can require more copies of the weights. Test recovery onto a replacement node without public download access.

### 43. Why can an inference server run out of GPU memory after loading the model?

Weights consume only part of accelerator memory. Concurrent sequences require attention state, and runtime workspaces and temporary buffers need headroom. Measure peak usage with representative prompt lengths and concurrency. Bound context, response size and admissions before increasing replicas. The chart ties tensor parallelism to GPU count per replica. Check hardware and model compatibility before changing that setting.

### 44. How would you evaluate local speech and training data workflows?

The [speech service](audio/service.py) loads Whisper on CPU from a local file and protects its endpoints with a local token. Use consented audio, measure word error rate, inspect domain terms and compare processing time with recording length. For training candidates, separately review whether a generated question has an unambiguous source answer. A successful transcription does not establish the quality of a downstream question or answer.

## Incident response and delivery

### 45. A customer reports rising latency. What do you do in the first ten minutes?

Establish the affected route, region, start time, release revision and customer impact. Compare median and tail latency with traffic, errors, restart events and saturation. Separate retrieval time from inference time and inspect PostgreSQL waits and Redis latency. Freeze unrelated changes, pick the safest reversible mitigation and name the person responsible for the next update. Preserve only sanitized evidence.

### 46. How would you detect a healthy-looking API with a broken indexer?

The API can serve existing answers while new documents remain pending. Check the worker heartbeat, index outcomes, the oldest unready document and queue depth. A zero queue with many overdue rows points toward dispatch or Redis loss. A rising queue with busy workers suggests a processing bottleneck. Add a periodic synthetic ingest-to-answer check in an isolated collection to cover the entire path.

### 47. How would you construct a useful dashboard?

Plot request rate, 5xx fraction and latency percentiles by bounded route labels. Add worker outcomes, oldest pending age, queue depth, inference duration by mode, tokens, resource pressure and current versus desired replicas. The current code exposes many of these measurements. Oldest pending age would need an additional collector. The Redis depth gauge is repeated by each scraper target, so use a maximum per queue instead of summing replica readings.

For example, this PromQL expression estimates p95 latency for each API route. Scope the query to one environment and job in a shared Prometheus installation.

```promql
histogram_quantile(
  0.95,
  sum by (le, route) (rate(platform_request_seconds_bucket[5m]))
)
```

### 48. What can OpenTelemetry add beyond Prometheus?

Prometheus aggregates repeated observations. Traces can connect one slow request with work in its downstream dependencies. The optional FastAPI instrumentation exports through OTLP when configured and excludes health and metrics endpoints. Explicit worker spans and queue correlation would improve coverage of asynchronous work. Review sample rates, attribute redaction, collector access and retention before enabling traces with customer data.

### 49. How do you distinguish deployment credentials from workload credentials?

The release workflow uses a protected GitHub environment and a private runner. A short-lived GitHub OIDC identity authorizes a release operation. Inside AKS, a separate federated service account identity authenticates application access. Check the issuer, subject and granted scope for each. Configure required reviewers and branch restrictions in GitHub settings. Naming an environment in YAML does not create those approvals.

### 50. What if an approved release breaks downstream compatibility?

Stop further promotions. Compare deployment digest, configuration and dependency versions with the last healthy revision. Roll back the release if the old code can still read the current schema and secrets. For incompatible changes, prefer a tested forward fix or an approved restore into an isolated environment. Use additive schema changes first, migrate data, verify both versions and remove old fields only after the rollback window closes.

### 51. How would you explain the cost of an idle GPU deployment?

A zero minimum on the GPU node pool permits scale-down only after GPU workloads stop requiring capacity. An always-running model replica can keep a node allocated overnight. Estimate GPU hours, cache volumes, storage transactions, logs and network charges separately. Compare warm capacity with the measured cost of cold starts and the customer's first-response objective. Reprice the [cost worksheet](infrastructure/terraform/COSTS.md) for the actual region and contract.

### 52. Does a passing container scan make a release safe?

A scan is evidence about a particular image, vulnerability database and time. The Jevegis build initially inherited vulnerable Alpine packages and global npm dependencies even after the application's dependency audit passed. Updating the runtime packages and removing unused tooling changed the image scan result. Also verify the image digest, base-image provenance, secrets, privileges, network policy and application behavior. Repeat scanning as advisories change.

### 53. How would you communicate a benchmark in a senior interview?

State the endpoint, model mode, machine, client concurrency, duration, sample count and error count. The Jevegis load driver contacts a single pod's liveness endpoint through a port forward. It demonstrates an HPA response under local traffic. It cannot establish model throughput, multi-pod balancing or a customer SLA. For inference, measure first-token latency, end-to-end latency, tokens per second, answer quality and cost under representative prompts.

### 54. What can you honestly claim to have delivered?

Point to the code, tests and recorded outcomes for each claim. Demonstrate a local document ingest, a cited answer, an abstention and a restart or rollback. Show the Terraform module and Helm manifest for the proposed Azure and GPU path, then identify what still requires a private runner, tenant approval, a GPU node and an end-to-end pilot. Keep personal ownership, lab results and production experience distinct.

## Run a 35-minute mock interview

1. **Five minutes for discovery.** Pick a customer with restricted egress and two departments. State the data boundary and define one measurable acceptance test.
2. **Ten minutes for design.** Draw submission, durable commit, notification, indexing, retrieval and inference. Mark the precise point at which each failure is recoverable.
3. **Ten minutes for incident response.** Have a colleague choose a healthy API with stale results, a stalled GPU pod or a broken Key Vault mount. Name the first three observations that would distinguish plausible causes.
4. **Five minutes for a release decision.** Describe what you can safely roll back, which evidence you would retain and the conditions that would stop the rollout.
5. **Five minutes for evidence.** Open the relevant code, name one tested limitation and explain the smallest experiment that would reduce uncertainty.

Score each segment from zero to two. Award one point for a technically correct answer and another for a specific observation or reproducible test that would support it. Revisit any segment where you could describe the architecture but could not explain how to verify it.
