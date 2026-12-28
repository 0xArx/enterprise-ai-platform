# Operating and recovery procedures

## Triage

| Symptom | Inspect | Response |
|---|---|---|
| Database initialization race | Previous API logs and PostgreSQL events | The startup retry is bounded. Check storage, DNS and permissions if retries continue. Do not disable readiness. |
| Indexing stays pending | Worker logs, queue depth and pending document age | Restore worker availability. Reconciliation runs every five seconds and revisits stalled documents after 45 seconds. Avoid repeated submissions. |
| HTTP 401 | Caller credential and Secret version | Rotate the authorized client and restart pods consuming environment variables. Never print credentials to a ticket. |
| HTTP 502 | Model logs, readiness, token alignment, GPU availability and cache | Drain the failing model. Return to a reviewed extraction-only release if acceptable to the customer. |
| CPU scaling inactive | Metrics API, CPU requests and HPA conditions | Confirm metrics are current. A fresh pod can have missing metrics. Inspect the KEDA operator and Redis access independently for worker scaling. |
| Query returns wrong evidence | Retrieved passages, document boundaries, word overlap | Correct the source, evaluate with reviewed questions and reindex under a new version. A larger generator cannot recover missing evidence. |

## Restore under an isolated identity

1. Preserve timestamps, pod events and sanitized logs. Freeze new ingestion while confirming the recovery point. Keep backups encrypted and outside the failure domain.
2. Restore PostgreSQL to a **different database** with the vector extension and the same schema. Validate row counts, ownership, vector dimensions, hashes and a reviewed query. The [hands-on guide](../LEARNING_GUIDE.md) contains the local dump and restore drill.
3. Start one worker against a dedicated queue. Confirm pending records reconcile, queue depth drains and ready records stay idempotent. Reconnect clients only after verifying source citations and authorization.
4. Restore weights from the approved artifact inventory. Never rely on the model cache as the only copy. Reissue credentials if the incident involved exposure.
5. Record actual data loss and elapsed recovery time, then negotiate future objectives. The local trial did not establish a production RTO or RPO.

A Helm rollback restores workload specifications. It does not restore a volume, database or credential. Keep schema changes compatible across the rollback window. Test irreversibly changed schemas in isolation.

## Trust boundaries

Deploy one collection per trusted operator group. A shared bearer token authorizes ingestion and retrieval within that collection. There is no per-document ACL, individual identity audit or public self-service signup. Add a customer identity gateway, role checks, tenant-scoped queries and retention controls before shared use. The console can access local data as the current user. Keep it off public networks.

Treat uploaded text and generated answers as untrusted. The model receives evidence and has no write tools. Avoid sensitive documents in training exports. Keep runtime tokens, local media, registry credentials, kubeconfigs and Terraform state outside version control. Enforce network policies using an appropriate CNI. Restrict the broad Entra HTTPS allowance at the customer firewall. Require an approved internal transport boundary for Redis and inference, which do not provide service-to-service TLS in the lab.
