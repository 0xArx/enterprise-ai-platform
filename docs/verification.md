# Verification record

Local runs on 28 December 2026 used an Apple Silicon Mac, Docker Desktop, Kind 0.33.0 with Kubernetes 1.34.11, Helm 3.22.2, Terraform 1.17.3 and Trivy 0.77.0. Tests used isolated data. Numbers below describe these runs only.

| Check | Observation |
|---|---|
| Unit tests | 5 retrieval and generation checks, 6 audio checks, 3 console checks passed. |
| Compose | Built API and worker, waited for PostgreSQL and Redis, verified bearer rejection, duplicate submit, asynchronous indexing, cited answer, abstention and metrics. Both extractive and local Qwen paths exercised. |
| Local training-data preparation | 12 operational statements yielded 8 candidates using the [policy writer](../models/Modelfile). Questions remain unapproved. |
| [Voice round trip](evidence/speech.json) | 8 generated questions, 96 reference words, 5 edits, corpus word error rate 5.21%. All 8 returned their source within the top three passages. The speaker was synthesized. This measures retrieval on known statements. Independent field speech and answer accuracy remain unmeasured. |
| Cold start | The API and worker initially each restarted twice before PostgreSQL was ready. Added bounded retries. A fresh namespace reached four Ready pods with zero restarts and passed the in-cluster Helm check. |
| Kind lifecycle | Installed, upgraded, deleted a worker, observed a new Ready pod, rolled back to revision 1, then upgraded again and reran the service checks. |
| API autoscaling | Metrics Server, target 30% of requested CPU, maximum 2. The controller changed 1 to 2 replicas during a 72-second loop with 3,840 successful calls. One port-forwarded endpoint received the requests. This measures the scale signal, not balanced throughput. |
| Local query latency | Initial Compose run, 100 requests at concurrency 6, median 26.9 ms and p95 59.0 ms. Initial Kind run, 107.9 and 294.4 ms. Final Alpine build with the actual runbook, Kind, 100/100, 155.8 and 318.2 ms. All three runs used extractive mode. Corpora and machine load differed. |
| Recovery | With no worker, duplicate POSTs left one pending document and one queued ID. Starting the worker drained the queue. A logical dump and restore recovered all 13 runbook passages and their vectors. |
| Monitoring | Validated three Prometheus rules with promtool. Both targets were up. Grafana returned all nine dashboard panels. Decoded OTLP HTTP spans for POST /ask and checked metrics exclusion using the embedded loopback receiver. |
| Image scan | The first Debian image produced 58 high findings including bundled installer components. The final updated Alpine runtime without pip had zero high or critical matches in the local Trivy database. Re-scan every build. |
| Helm | Default values produced 15 valid objects. The Azure, GPU, KEDA and ingress render produced 22 schema-validated native objects. Three custom resources rendered but require their controllers and CRD validation. |
| Terraform | Formatting, validation, 21 mocked assertions across three tiers, local SQL bootstrap and infrastructure scans. Zero high or critical Terraform findings, two medium and one low in each tier. The first Linux runner needed an additional signed provider checksum. [Corrected hosted run](https://github.com/0xArx/enterprise-ai-platform/actions/runs/52287049191). |
| Browser | Console verified on desktop and narrow screens. The live API returned a cited Qwen answer. Audio transcription and read-aloud playback were exercised. |

## Unverified paths

No Azure plan with live credentials, apply, cloud deployment, live Entra token exchange, Azure firewall, CSI sync, TLS ingress, GPU allocation, vLLM serving, KEDA activation or fully disconnected installation was performed. Kind verified service connectivity. It did not establish policy isolation with an enforcing enterprise CNI. Azure plans and releases remain manual. The managed database bootstrap test substituted local role operations for Entra.

## Reproduce

Run the [local setup](../README.md), then `python3 scripts/check.py`, `docker compose exec -T api python - < scripts/check_trace.py`, then `make load-test` and `make rollback` on the Kind cluster. Only exercise load checks on an isolated lab. The [continuous verification workflow](../.github/workflows/verify.yml) covers a clean build and Kind lifecycle.
