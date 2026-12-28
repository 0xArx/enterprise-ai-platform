#!/usr/bin/env bash
set -euo pipefail
mkdir -p .local/schema
for tier in dev staging prod; do
  args=(-f "helm/platform/values-$tier.yaml")
  helm lint helm/platform "${args[@]}"
  helm template enterprise-ai helm/platform "${args[@]}" |
    kubeconform -cache .local/schema -strict -summary -kubernetes-version 1.34.0
done
helm template enterprise-ai helm/platform -f helm/platform/values-prod.yaml \
  --set azure.enabled=true,azure.clientId=schema,azure.tenantId=schema,azure.vaultName=schema \
  --set database.host=db.internal,database.cidr=10.80.17.0/24,worker.keda=true \
  --set ingress.enabled=true,ingress.host=policy.internal,ingress.tlsSecret=internal-tls,inference.enabled=true |
  kubeconform -cache .local/schema -strict -summary -kubernetes-version 1.34.0 \
  -skip SecretProviderClass,TriggerAuthentication,ScaledObject
