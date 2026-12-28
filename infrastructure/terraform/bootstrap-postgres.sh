#!/usr/bin/env bash
# Run once per environment as an Entra administrator on the private network.
set +x
set -euo pipefail
cd "$(dirname "$0")"

pg=$(terraform output -json postgres_env)
app_role=$(jq -er '.PGUSER' <<<"$pg")
app_id=$(terraform output -raw workload_principal_id)
database=$(jq -er '.PGDATABASE' <<<"$pg")
PGHOST=$(jq -er '.PGHOST' <<<"$pg")
PGUSER=$(terraform output -raw postgres_admin_group)
export PGHOST PGUSER PGPORT=5432 PGSSLMODE=verify-full PGCONNECT_TIMEOUT=10
export PGSSLROOTCERT="${PGSSLROOTCERT:-/etc/ssl/certs/ca-certificates.crt}"
[[ "$PGHOST" == *.postgres.database.azure.com && -n "$app_id" && -n "$PGUSER" ]] || exit 1
[[ "$(az account show --query tenantId -o tsv)" == "$(terraform output -raw tenant_id)" ]] || exit 1
PGPASSWORD=$(az account get-access-token --resource-type oss-rdbms --query accessToken -o tsv)
export PGPASSWORD
trap 'unset PGPASSWORD' EXIT

# Only create roles missing by name. Verify the actual Entra binding before
# granting anything, including on retries after a partial bootstrap.
psql -X -w -v ON_ERROR_STOP=1 -d postgres -v role="$app_role" -v oid="$app_id" <<'SQL'
SELECT * FROM pg_catalog.pgaadauth_create_principal_with_oid(:'role', :'oid', 'service', false, false)
WHERE NOT EXISTS (SELECT FROM pg_roles WHERE rolname = :'role');
SQL
mapped=$(psql -X -w -At -v ON_ERROR_STOP=1 -d postgres -v role="$app_role" -v oid="$app_id" <<'SQL'
SELECT count(*)
FROM pg_catalog.pgaadauth_list_principals(false) AS p(role_name, kind, object_id, tenant, mfa, is_admin)
WHERE role_name = :'role' AND kind = 'service' AND object_id = :'oid' AND is_admin = 0;
SQL
)
if [[ "$mapped" != 1 ]]; then
  echo 'Entra role mismatch. Check the managed identity principal ID before granting access.' >&2
  exit 1
fi
psql -X -w -v ON_ERROR_STOP=1 -d "$database" -v role="$app_role" -v db="$database" <<'SQL'
BEGIN;
CREATE EXTENSION IF NOT EXISTS vector;
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
GRANT CONNECT ON DATABASE :"db" TO :"role";
GRANT USAGE, CREATE ON SCHEMA public TO :"role";
COMMIT;
SQL
