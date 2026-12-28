# Enterprise AI Platform

I built this service so operators can ask questions about a deployment and see the evidence behind each answer. FastAPI saves each document in PostgreSQL and sends its ID to a Redis queue. A worker splits the text into passages and indexes them with pgvector. When an operator asks a question, the console shows the retrieved passages alongside the answer so the operator can check it against the source.

The first Kubernetes install gave me a real incident to investigate. The API and worker each restarted twice because they tried to connect while PostgreSQL was still initializing. I added bounded connection retries and repeated the installation in a fresh namespace. All four pods started without a restart. I then tested worker replacement, rolled back a Helm release and watched the API scale from one replica to two during a [local load test](docs/verification.md).

I turned the [operations runbook](docs/operations.md) into a repeatable voice test. A local Qwen model wrote the questions, and I kept the original source sentences as the answer key. I generated speech for each question, transcribed it with Whisper and sent only the transcript to the search API. The correct source appeared in the top three passages for [all eight questions](docs/evidence/speech.json). That result measures retrieval on synthetic speech. Answer quality and performance with human speakers need separate evaluation.

[Listen to the incident question and answer](docs/evidence/incident.wav) · [View the test record](docs/verification.md) · [Follow the operating guide](LEARNING_GUIDE.md) · [Practice 54 interview questions](INTERVIEW_PREPARATION.md)

![The local console showing the actual database startup incident and its source](docs/evidence/console.png)

## Run the service

Use Docker with Compose v2, Python 3.11+, Make and a local checkout of this branch. The first build downloads public packages. No cloud account or model key is required.

~~~sh
make setup test
make dev
make ingest
python3 scripts/check.py
make console
~~~

Open [the local console](http://127.0.0.1:18110). The CPU baseline quotes the strongest matching passage. The console shows the associated document, passage number and service health. Keep the console on loopback. It is a single-user tool.

### Turn on local inference, synthetic data and voice

On the tested Mac, install Ollama and make the Qwen 2.5 1.5B weights available locally. Follow the [audio setup](audio/README.md) for Whisper, a local voice and FFmpeg. Run each long-lived service in its own terminal. The model server uses port 18434 so it can coexist with a default Ollama installation.

~~~sh
make model-server
~~~

~~~sh
OLLAMA_HOST=127.0.0.1:18434 ollama pull qwen2.5:1.5b
make local-model
make speech
~~~

~~~sh
make synthetic
python3 audio/demo.py "$(ls -t .local/operations-*.jsonl | head -1)" .local/voice-$(date +%s) --api-port 18080
~~~

The [question model](models/Modelfile) is a dedicated Ollama configuration of existing weights. Qwen writes questions. The generator preserves answers verbatim, records the line number and digest, filters duplicates and rejects weakly grounded questions. It never automatically promotes a pair to training data. Review the [recorded candidates](docs/evidence/questions.jsonl) and [speech results](docs/evidence/speech.json).

## Architecture

~~~mermaid
flowchart LR
    Console[Local console] --> API[FastAPI]
    Console --> Voice[Whisper and local speech]
    Console --> Writer[Qwen question writer]
    API -->|commit document| PG[(PostgreSQL and pgvector)]
    API -->|document ID| Q[(Redis)]
    Q --> W[Index worker]
    W -->|passages and vectors| PG
    PG -->|ranked evidence| API
    API -->|optional generation| LLM[Local Ollama or private vLLM]
    API --> Prom[Prometheus]
    W --> Prom
    Prom --> G[Grafana]
~~~

A submitted document returns an ID. The worker indexes it asynchronously. PostgreSQL holds durable content. If a queue notification disappears, the worker resubmits stalled IDs and locks each document while indexing. Search uses 384-dimensional hashed term frequencies, cosine distance and lexical overlap. This is a transparent baseline with limited synonym recall. The answer can cite retrieved passages and still be wrong. Review the evidence before acting.

## Operate the platform

| Path | What runs |
|---|---|
| [Local Compose](docker-compose.yml) | Non-root API and worker, Redis, persistent PostgreSQL, private service network |
| [Kubernetes](helm/platform) | A Helm release with probes, disruption budgets, CPU HPA, optional KEDA, isolated data services and optional NVIDIA inference |
| [Azure](infrastructure/terraform) | Terraform modules for AKS, ACR, networking, federated identity, Key Vault and PostgreSQL. Manual cloud actions require separate authorization |
| [Monitoring](monitoring) | Prometheus scrape configuration, three alert rules, a nine-panel Grafana dashboard and OTLP trace export |
| [Operating procedures](docs/deployment.md) | Local rollout, private cluster prerequisites, model caching and disconnected installation |
| [Incident response](docs/recovery.md) | Failure isolation, rollback, restore and security boundaries |

For local Kubernetes, use Kind, kubectl, Helm 3 and kubeconform. Run `make validate cluster-up deploy-local smoke-test load-test`. After a second release run `make rollback`. Remove only the lab with `make cluster-down`. Use `make down` to stop Compose. Keep the local environment file alongside its database volume.

This project was exercised locally and in GitHub Actions. No paid Azure resources were created. No GPU, air-gapped site or production rollout has been certified.
