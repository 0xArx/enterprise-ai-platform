# Deployment guide

## Select the operating boundary

| Mode | Data plane | Model | Owner |
|---|---|---|---|
| Local Docker Compose | Local PostgreSQL volume and password-protected Redis | Extractive CPU baseline or Qwen via Docker Desktop host networking | Developer |
| Kind | Cluster-local PostgreSQL PVC and Redis, one API and one worker | CPU retrieval | Operator running an isolated lab |
| Private AKS | Private PostgreSQL Flexible Server, Key Vault, managed identities and in-cluster Redis | Optional GPU pool with pre-staged vLLM cache | Platform team |

## Local and Kind

Use [the root quick start](../README.md). Keep the same .env for the life of the volume. Only generated local values belong in that file. The optional console and speech interfaces are loopback processes. They stay outside the cluster.

~~~sh
make setup test validate
make cluster-up
make deploy-local
make smoke-test load-test
kubectl --context kind-enterprise-ai -n enterprise-ai get pods,pvc
helm --kube-context kind-enterprise-ai -n enterprise-ai history enterprise-ai
~~~

Each Make target selects the Kind context explicitly. Use a fresh image tag for local uncommitted changes, such as `make TAG=retry-v2 deploy-local`. The default tag uses the short Git commit. A second release enables `make rollback`. The local cluster is disposable. Save any needed data before `make cluster-down`.

## Customer cloud

~~~mermaid
flowchart TB
    TF[Terraform CI] -->|OIDC plan| State[(Locked Azure Blob state)]
    Operator[Authorized operator] -->|reviewed apply| VNet[Customer VNet]
    VNet --> AKS[Private AKS and Cilium]
    VNet --> DB[(Private PostgreSQL)]
    VNet --> KV[Key Vault]
    Runner[Approved private release runner] -->|push by digest| ACR[Private registry]
    Runner -->|Helm| AKS
    AKS -->|pull identity| ACR
    AKS -->|workload identity and CSI| KV
    AKS -->|Entra and TLS| DB
    AKS --> CPU[API and worker pool]
    AKS --> GPU[Optional inference pool]
~~~

1. Review [cost bounds](../infrastructure/terraform/COSTS.md), data locality, private DNS, outbound firewall, existing hub access and role separation. Create a remote state store and federated identities using the [operator procedure](../infrastructure/terraform/README.md). The repository never auto-applies.
2. An authorized operator must approve the plan and apply it from a trusted network. Bootstrap the database and vector extension as documented. The workload identity must be able to create the application schema objects in its dedicated database. Test with the exact pod identity.
3. Populate the vault with independent random values for api-token, redis-password and model-token. Verify workload identity federation for the namespace and service account, Secret Store CSI sync, and access to the vault private endpoint. Restrict who can read synced Secrets. KEDA must be able to reach Redis.
4. Configure protected GitHub environments with required reviewers, branch protection, a trusted private runner, OIDC and the specified repository variables. A manual dispatch alone does not enforce an independent reviewer. Run the [release workflow](../.github/workflows/release.yml) from approved code. It scans the image, checks the ACR digest and waits for Helm before running the service test.
5. Use one release per isolated namespace. The chart scopes access to the namespace's data and model services. No application RoleBinding is required. An external operator must configure private TLS ingress, body limits, authentication policy and rate limits. Keep the browser console private.
6. The production chart increases replica counts, enables HPA and protects multi-replica workloads from voluntary disruption. Redis is a single queue broker. A broker outage interrupts readiness. Use the recovery procedure and consider a replicated, TLS-enabled broker before accepting stricter availability requirements.

## GPU and offline installations

Starting the default chart does not request a GPU. Before enabling inference, allocate compatible nodes and install drivers, the NVIDIA device plugin and the correct runtime. Verify allocatable GPUs, labels and taints. The [inference workload](../helm/platform/templates/inference.yaml) schedules one cache PVC per ordinal. Pre-create the matching claims or stage a verified volume snapshot. The first claim follows the pattern `cache-enterprise-ai-inference-0`. Cache artifacts beneath `/cache/huggingface` with the complete snapshot and tokenizer. Check the model license, revision, checksum and ownership for UID 10001.

Set inference.enabled, inference.model, inference.image, inference.cacheSize and inference.gpu through reviewed values. Each model replica requests the same number of GPUs as the tensor parallel width. Check model memory, cache capacity and context limits. Startup probes allow a long warm-up. The API uses the private OpenAI-compatible service and a bearer token. Containers omit public model downloads by default. Run the Helm test and a cited inference query before sending traffic. The health probe alone does not exercise generation.

For an air-gapped site, export scanned platform, Redis, PostgreSQL and inference images by immutable digest to the customer's registry. Mirror the Helm chart, CRDs, drivers, model weights, Python wheels, Terraform providers and their checksums. Install any local speech model before isolation. Replace Azure-only identity and secret delivery with the site's secret controller and a pre-created Kubernetes Secret. Replace managed database configuration with site-local PostgreSQL or the isolated chart database. Set internal registry paths, storage classes, DNS, TLS and network policies. Keep public egress blocked, use internal time and certificate services and test installation and restore with the uplink disconnected. Cloud Terraform resources are specific to Azure. An on-premises cluster must supply its own compute, ingress, disks and identity.
