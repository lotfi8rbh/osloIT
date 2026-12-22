# Oslo Bike Rebalancer

Predicts which Oslo City Bike stations will be empty or full within 2 hours, and plans a
route for one rebalancing van.

**Public URL:** not deployed yet (see [Deploy](#deploy)).

## Problem

An empty station means no bike for the rider; a full one means nowhere to return it. The
operator moves bikes by van, and every kilometre costs money. The question is which
stations to visit, in which order, and how many bikes to move.

## Approach

```mermaid
flowchart LR
  subgraph sources[Oslo Bysykkel open data]
    H[Monthly trip files]
    G[GBFS live feeds]
  end
  H --> I[ingest_history]
  G --> P[poll_gbfs, every 10 min]
  I --> DB[(PostgreSQL / SQLite<br/>star schema)]
  P --> DB
  DB --> M[Forecast: net flow per station, next 2 h]
  M --> R[Risk: empty / full]
  R --> O[OR-Tools route, one van]
  O --> API[FastAPI]
  API --> MAP[Leaflet map]
```

Delivery pipeline:

```mermaid
flowchart LR
  PR[Pull request] --> CI[CI: ruff, pytest, docker compose, terraform validate]
  CI --> Merge[Merge to main] --> CD[CD: build image] --> GHCR[(GitHub Container Registry)]
  GHCR --> ACA[Azure Container Apps] --> Check[curl /health]
  TF[Terraform in infra/] -. creates .-> ACA
```

**Star schema:** `fact_trip` and `fact_station_status_snapshot`, with `dim_station` and
`dim_date_time`.

**Forecast:** gradient-boosted trees on hour, weekday, recent net flow, the same window
yesterday / last week / two weeks ago, and the station's usual flow at that hour. The
split is by time: the test days come after all training days.

**Risk:** predicted bikes = bikes now + predicted net flow. "Empty" is fewer than 2
bikes, "full" is fewer than 2 free docks.

**Route:** one van, 20 bikes, starting half full at a central station, at most 15 km.
OR-Tools serves as many at-risk stations as possible, then makes the route short. It
starts from the greedy route, so it never serves fewer stations than greedy.

## Results

> **These numbers come from SYNTHETIC data** (invented stations and trips). They show
> that the pipeline works, not how well it does in Oslo. Real results are still to be
> produced with `ingest_history` and `train`.

Forecast error, in bikes per station over 2 hours (91,880 test rows):

| Method | MAE | RMSE |
|---|---|---|
| Model | 0.97 | 1.61 |
| Model without any live or recent input | 0.98 | 1.62 |
| Baseline: same time last week | 1.31 | 2.19 |
| Baseline: always zero | 1.19 | 2.22 |

Route planning, average of 50 scenarios (predictions from unseen days, **simulated**
starting inventory):

| Planner | At-risk stations fixed | km driven | Stations per km |
|---|---|---|---|
| OR-Tools | 12.8 | 12.3 | 1.04 |
| Greedy, nearest first | 12.1 | 13.0 | 0.93 |

![Map with station risk and van route, synthetic data](docs/screenshot.png)

*Synthetic sample data. Street tiles were unavailable where the screenshot was taken.*

## How to run

```bash
docker compose up --build                     # live data, then open http://localhost:8000
DATA_MODE=sample docker compose up --build    # offline, synthetic sample
```

Without a committed model, the build trains a demo model on synthetic data (a few minutes).

To train on real data:

```bash
python -m venv .venv && . .venv/bin/activate && pip install -r requirements-dev.txt -e .
python -m bikerebalancer.ingest_history --months 12
python -m bikerebalancer.poll_gbfs && python -m bikerebalancer.train
```

Commit `models/model.joblib` and `models/metrics.json`, then rebuild.

Tests: `pytest`. Lint: `ruff check .`

## API

| Endpoint | Returns |
|---|---|
| `GET /health` | status |
| `GET /stations` | stations with predicted risk |
| `GET /plan` | optimised route and loads, plus the greedy route |
| `GET /metrics` | model vs baselines, optimiser vs greedy |
| `GET /plan/explain` | short plain-language brief (off by default) |
| `GET /docs` | OpenAPI documentation |

`/plan/explain` needs `EXPLAIN_ENABLED=true` and `ANTHROPIC_API_KEY`. It makes at most one
paid call per 10 minutes. The model is set with `EXPLAIN_MODEL`.

## Deploy

One-time setup, with the Azure CLI signed in and Terraform installed:

1. Merge to `main` once, so CD publishes the image. In GitHub, set the package to public.
2. Create the resources:
   ```bash
   cd infra && cp terraform.tfvars.example terraform.tfvars   # edit the two values
   terraform init && terraform plan -out=tf.tfplan && terraform apply tf.tfplan
   ```
3. Let GitHub Actions sign in to Azure without a password (OIDC): create an app
   registration, add a federated credential for `repo:<owner>/<repo>:ref:refs/heads/main`,
   give it the Contributor role on `oslo-bikes-rg`, and set the repository **variables**
   `AZURE_CLIENT_ID`, `AZURE_TENANT_ID` and `AZURE_SUBSCRIPTION_ID`.
4. Each later merge to `main` updates the app and checks `/health`.

Remove everything with `terraform destroy`.

**Cost:** the app scales to zero. SQLite is the default, so there is no database bill.
`use_postgres = true` creates a flexible server, which is billed even when idle.
Terraform state is kept locally and is not committed; a team would use a remote backend.

## Data and licence

[Oslo Bysykkel open data](https://oslobysykkel.no/en/open-data), Norwegian Licence for
Open Government Data (NLOD). Requests send a `Client-Identifier` header as the API asks.
Leaflet (BSD-2) is included in `src/bikerebalancer/static/vendor/`. Map tiles are from
OpenStreetMap.

## Limits

- Weather, holidays and events are not inputs.
- Distances are straight lines, so real driving is longer.
- The van serves each station once, with a fixed number of bikes; travel and loading
  time are ignored.
- Trip files are published with a delay. Live "recent flow" comes from differences between
  snapshots, which also include bikes moved by the operator.
- In the cloud with SQLite, snapshot history is lost when the app scales to zero, so
  predictions then rely mostly on time and station habits.

## Next steps

Several vans, road distances, weather data, drift monitoring with scheduled retraining,
authentication on the API, and a phone view for the driver.

More: [concepts explained](docs/CONCEPTS.md), [interview notes](docs/INTERVIEW.md).
