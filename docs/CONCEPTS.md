# Concepts in plain words

**GBFS.** A standard JSON format for live bike-share data. `station_information` says
where stations are and how big they are; `station_status` says how many bikes and free
docks each has right now.

**Star schema.** Fact tables hold events (a trip, a snapshot); dimension tables hold the
things they refer to (station, time slot). Queries join a fact to a few small dimensions.

**Idempotent load.** Running a load twice leaves the same data, because rows that already
exist are skipped. A failed job can simply be run again.

**OR-Tools routing model.** You give it places, a vehicle and rules; it searches for the
cheapest route that obeys them. A *dimension* is something that adds up along the route
(metres, bikes on board) and can be capped.

**Disjunction.** It makes a visit optional at a penalty. With a very large penalty the
solver skips a station only when the rules leave no way to serve it.

**Guided local search.** After building a first route, the solver keeps trying small
changes, and penalises features of routes it keeps getting stuck in.

**Time-based split.** Train on earlier days, test on later ones. A random split would let
the model learn from the future.

**Leaflet.** A small JavaScript library for maps: a background of image tiles, with our
circles and lines drawn on top.

**Docker and compose.** An image packages the app with its dependencies. Compose starts
several containers (database, API, poller) together.

**Terraform state.** Terraform's record of what it has created, so that it can work out
the difference between your files and the cloud. It may contain secrets.

**Container Apps.** Azure runs your container without you managing servers, and can stop
all copies when nobody is using it (scale to zero). The next request starts one again.

**OIDC sign-in.** GitHub gives the workflow a short-lived signed token that Azure trusts,
so no Azure password is stored anywhere.
