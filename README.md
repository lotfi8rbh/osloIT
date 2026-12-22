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

Real Oslo Bysykkel data: 1,162,517 trips, December 2025 to November 2026. Trained on the
earlier months, tested on 2 October to 30 November 2026 (500,000 sampled rows). Error is
in bikes per station over 2 hours; lower is better.

| Method | MAE | RMSE |
|---|---|---|
| **Model** | **0.79** | **1.38** |
| Model without any live or recent input | 0.81 | 1.43 |
| Baseline: same time last week | 1.08 | 1.92 |
| Baseline: always zero | 0.81 | 1.75 |

The model's MAE is 27% lower than "same time last week". Against "always zero" it is only
3% lower on MAE, because most station windows see almost no net change. The gain shows on
RMSE (21% lower), which weighs the large swings that matter for rebalancing.

Route planning, average of 50 scenarios:

| Planner | At-risk stations fixed | km driven | Stations per km |
|---|---|---|---|
| **OR-Tools** | **38.4** | **14.7** | **2.61** |
| Greedy, nearest first | 36.6 | 14.8 | 2.47 |

Station positions and predictions are real; **the starting number of bikes in each station
is simulated**, because trip files do not record it. The counts are optimistic: loading
time is ignored, and a van would not make 38 stops in 2 hours.

![Map with station risk and van route](docs/screenshot.png)

*Live data, 22 December 2026. Only 194 bikes were in stations, so nearly all were at risk
of being empty and the van could serve just three. Street tiles were unavailable where the
screenshot was taken.*

## How to run

```bash
docker compose up --build                     # live data, then open http://localhost:8000
DATA_MODE=sample docker compose up --build    # offline, synthetic sample
```

The committed model is trained on real data. To retrain it:

```bash
python -m venv .venv && . .venv/bin/activate && pip install -r requirements-dev.txt -e .
python -m bikerebalancer.ingest_history --months 12
python -m bikerebalancer.poll_gbfs && python -m bikerebalancer.train
```

Commit `models/model.joblib` and `models/metrics.json`, then rebuild. Ingestion takes about
2 minutes and training about 2 minutes.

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
  time are ignored, and only the 15 km limit bounds the route.
- The van only collects from stations close to full. When there are none, it can deliver
  just the bikes it starts with.
- Trip files are published with a delay. Live "recent flow" comes from differences between
  snapshots, which also include bikes moved by the operator.
- In the cloud with SQLite, snapshot history is lost when the app scales to zero, so
  predictions then rely mostly on time and station habits.

## Next steps

Several vans, road distances, weather data, drift monitoring with scheduled retraining,
authentication on the API, and a phone view for the driver.

More: [concepts explained](docs/CONCEPTS.md), [interview notes](docs/INTERVIEW.md).
