#!/usr/bin/env bash
# Smoke-test the bootstrap SQL and retry guard against disposable PostgreSQL.
# The mock helpers model Azure's mapping interface. They do not test Entra.
set -euo pipefail
cd "$(dirname "$0")/.."
tmp=$(mktemp -d)
container=$(docker run -d --rm --network none --tmpfs /var/lib/postgresql/data \
  -e POSTGRES_HOST_AUTH_METHOD=trust -e POSTGRES_DB=documents pgvector/pgvector:pg16)
export container
trap 'docker rm -f "$container" >/dev/null 2>&1 || true; rm -rf "$tmp"' EXIT

cat > "$tmp/terraform" <<'STUB'
#!/usr/bin/env bash
case "$3" in
  postgres_env) echo '{"PGHOST":"simulated.postgres.database.azure.com","PGUSER":"test-app","PGDATABASE":"documents"}' ;;
  workload_principal_id) echo "${TEST_OID:-simulated-app}" ;;
  postgres_admin_group) echo simulated-group ;;
  tenant_id) echo simulated-tenant ;;
  *) exit 1 ;;
esac
STUB
cat > "$tmp/az" <<'STUB'
#!/usr/bin/env bash
echo simulated-tenant
STUB
cat > "$tmp/psql" <<'STUB'
#!/usr/bin/env bash
exec docker exec -i "$container" psql -U postgres "$@"
STUB
chmod +x "$tmp/"*
export PATH="$tmp:$PATH"
for i in {1..60}; do
  if docker exec "$container" pg_isready -h 127.0.0.1 -U postgres >/dev/null; then break; fi
  sleep 1
done
psql -X -d postgres -v ON_ERROR_STOP=1 <<'SQL'
CREATE TABLE mappings (rolename text, principaltype text, objectid text, tenantid text, ismfa int, isadmin int);
CREATE FUNCTION pg_catalog.pgaadauth_create_principal_with_oid(text, text, text, boolean, boolean)
RETURNS text LANGUAGE plpgsql AS $$
BEGIN
  EXECUTE format('CREATE ROLE %I LOGIN', $1);
  INSERT INTO mappings VALUES ($1, $3, $2, 'simulated-tenant', $5::integer, $4::integer);
  RETURN 'Created';
END;
$$;
CREATE FUNCTION pg_catalog.pgaadauth_list_principals(boolean)
RETURNS SETOF mappings LANGUAGE sql AS $$ SELECT * FROM mappings $$;
SQL
./bootstrap-postgres.sh
./bootstrap-postgres.sh
if TEST_OID=other-identity ./bootstrap-postgres.sh > "$tmp/mismatch" 2>&1; then
  echo 'Unexpectedly accepted the wrong Entra identity' >&2
  exit 1
fi
grep -q 'Entra role mismatch' "$tmp/mismatch"
psql -X -d documents -v ON_ERROR_STOP=1 <<'SQL'
SET ROLE "test-app";
CREATE TABLE passage_test (id integer PRIMARY KEY, embedding vector(384));
INSERT INTO passage_test VALUES (1, array_fill(0::real, ARRAY[384])::vector);
SELECT vector_dims(embedding) FROM passage_test;
SQL
