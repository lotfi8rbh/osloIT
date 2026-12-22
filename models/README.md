# Model files

`python -m bikerebalancer.train` writes `model.joblib` and `metrics.json` here.
The committed files are trained on real Oslo Bysykkel data (NLOD). If there is no model
file, the Docker build trains a demo model on **synthetic** data.
