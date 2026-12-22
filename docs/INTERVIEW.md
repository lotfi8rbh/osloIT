# Interview notes

Say only what you can show in the code. The numbers are in the README and `models/metrics.json`.

## 1. Walk me through the architecture. Why batch history plus a live poller?
They answer different questions. History teaches the model how each station behaves;
the live feed says what is in it right now. The layers are separate (ingestion, storage,
model, optimiser, API, page), so each can be tested and replaced alone.
*Show:* the diagram, `db.py`, `service.py`.

## 2. How does the OR-Tools model work? Why not go to the nearest station?
Nodes are the depot and the at-risk stations. One van. One dimension caps distance at
15 km, another keeps the load between 0 and 20. Each station is a disjunction with a huge
penalty, so the order of priorities is: serve the most stations, then drive the least.
Greedy looks one step ahead: it can zigzag, and it can fill or empty the van at the wrong
moment. *Show:* `rebalance.py`, the comparison table, the backtracking test.
At Schneider I started an OR-Tools model for operator planning and did not finish it;
this one is finished, tested and compared with a simple alternative.

**Follow-ups to expect.** Stations are served all or nothing. Stations per km is not the
solver's objective, so report stations and km separately too. The search has a time
limit, so the route is good but not proven optimal.

## 3. How do you know the forecast is good enough?
Time-based split with a 2-hour gap, so no training target overlaps the test. Error in
bikes (MAE, RMSE) against two baselines: same time last week, and always zero. MAE is
0.79 against 1.08 for last week. Against zero it is 0.79 against 0.81, a small gain,
because most station windows barely change; on RMSE it is 1.38 against 1.75. I also measure the error without live
inputs, because that is what happens after a cold start.
*Not yet measured:* how often the empty/full flag itself is right. That would be the next
metric (precision and recall). Drift: log predictions, compare with what happened each
week, retrain when the error rises.

## 4. What happens between git push and production? What does Terraform add?
Pull request, then CI (lint, format, tests, compose up, curl, terraform validate), then
merge, then CD builds an image tagged with the commit, pushes it to GHCR, updates the
Container App and checks `/health`. Terraform makes the infrastructure reproducible,
reviewable in a pull request and easy to destroy. CD changes only the image, and
Terraform is told to ignore that field.

## 5. How would you take this to a city mobility operator?
First workshops with dispatchers and drivers, as I did with finance and sales at
ProArmature: what counts as "empty", shift lengths, which stations matter, what they do
today. Then measure today's performance. Then several vans, road distances and service
times, weather, monitoring and alerts, authentication, scheduled retraining and a driver
phone view. Run it next to the current process before trusting it.

## Other likely questions
- **Why is there no trip id?** The files have none; I hash start time, end time and both
  stations. Two truly identical trips would be merged.
- **Why scikit-learn and not LightGBM?** Same family of model, one dependency fewer.
- **What breaks first at scale?** SQLite with one replica. Use PostgreSQL, run the poller
  as its own job, and compute plans in the background instead of inside a request.
