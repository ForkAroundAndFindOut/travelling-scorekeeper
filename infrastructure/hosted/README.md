# Hosted Scorekeeper

The v1 checkout tracks `main`, and the v2 checkout tracks `ui-v2`. The hosted stack builds a frontend and API from each checkout. It uses one database, one v2 worker and one OSRM graph. The local development entry point remains in [Local runtime](../README.md).

Run the hosted stack on Linux amd64 with Docker Engine 28 or later and Docker Compose v2. Put the deployment environment file and the NGINX includes in a restricted directory outside both checkouts. Use `.env.example` as the variable list. Set the checkout commit IDs, the restored data owner and the graph version. Set a generated URL-safe database password and a separate random internal gateway credential. Mount the verified graph directory and preserve the dedicated `db-data` volume.

The config directory contains `identities.conf` (one quoted Tailscale login followed by `1;` per line), `origin.conf` (the quoted HTTPS origin followed by `1;`) and `upstream-auth.conf` (the `proxy_set_header Authorization` directive using the internal bearer credential). Permit only the expected Tailscale account identities. Keep the gateway's published port on loopback and give it only to Tailscale Serve. Serve publishes v1 at `/travellingscorekeeper/` and v2 at `/travellingscorekeeper/v2/`. The browser uses its Tailscale identity. The gateway alone supplies the credential to the APIs.

From the v1 checkout, with `HOSTED_ENV` pointing to the server-side environment file:

```sh
docker compose --env-file "$HOSTED_ENV" -f infrastructure/hosted/compose.yaml config --quiet
docker compose --env-file "$HOSTED_ENV" -f infrastructure/hosted/compose.yaml build api-v1 api-v2 gateway
docker compose --env-file "$HOSTED_ENV" -f infrastructure/hosted/compose.yaml up -d
```

For an initial data restore, start just `db`, restore the verified logical backup into the dedicated volume, and check its schema before starting the other services. For later updates, back up the database before migrations, fast-forward each checkout, set both release IDs in the server environment, rebuild and check both URLs. Confirm a stored item is visible through both interfaces and the worker still processes jobs. Keep a record of the deployed Git revisions, database schema and routing fingerprint.
