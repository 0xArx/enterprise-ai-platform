# Deployment operations

During the first cluster installation the API and worker each restarted twice because PostgreSQL refused connections while initializing the database.

The readiness probe checks PostgreSQL and Redis connections before accepting traffic.

The liveness probe detects a stalled worker when the heartbeat stops for more than 90 seconds.

The indexing worker checks for pending documents every five seconds.

The dispatch process retries stalled documents after 45 seconds without a completed index.

PostgreSQL stores the original document and its passages on persistent storage. Redis carries only document identifiers.

Duplicate submissions return the existing document identifier when the text has the same digest.

The retrieval service ranks passages by cosine distance and rejects matches without shared search terms.

The local speech service transcribes English audio using Whisper on the CPU.

The training pipeline records the original source line and its checksum for every accepted question.

Kubernetes Metrics Server supplies CPU measurements to the horizontal pod autoscaler.

The first Kubernetes load test completed 100 requests at concurrency six with a measured median latency of 107.9 milliseconds.
