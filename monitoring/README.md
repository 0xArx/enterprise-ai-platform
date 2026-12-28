# Local monitoring

With the application running, start the two observers without recreating an API that uses a local model.

~~~sh
docker compose -f docker-compose.yml -f compose.monitoring.yaml up -d --no-deps prometheus grafana
docker compose -f docker-compose.yml -f compose.monitoring.yaml exec -T prometheus promtool check config /etc/prometheus/prometheus.yml
docker compose exec -T api python - < scripts/check_trace.py
~~~

Check [scrape targets](http://127.0.0.1:19090/targets) and [Grafana](http://127.0.0.1:13000/d/local-evidence). The local dashboard allows anonymous viewing on loopback. Keep that port private. Give production users SSO and restrict datasource access. Stop just the two observers with `docker compose -f docker-compose.yml -f compose.monitoring.yaml stop prometheus grafana`.

The worker and API report the same queue, so use the maximum depth. CPU panels use process counters. Model tokens depend on provider usage reporting. Counters reset after replacement. The three alerts cover a backlog, failed scrapes and elevated error rate. No paging service is connected.

In Kubernetes, discover annotated pods from a Prometheus installation in the monitoring namespace. For traces, configure otel.endpoint and otel.cidr for a private HTTP collector on port 4318. The executable trace check receives and decodes real spans on loopback and exits. Persistent trace storage is an operator choice.
