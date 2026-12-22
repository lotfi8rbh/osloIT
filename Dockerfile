FROM python:3.11-slim

WORKDIR /app
ENV PYTHONPATH=/app/src APP_ROOT=/app PYTHONUNBUFFERED=1

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY src/ src/
COPY data/sample/ data/sample/
COPY models/ models/
# Without a committed model, train a demo one on synthetic data so the image works.
RUN test -f models/model.joblib || python -m bikerebalancer.train --synthetic --seconds 1

# Run as an ordinary user, not root.
RUN useradd --create-home app && mkdir -p data && chown app data
USER app

EXPOSE 8000
CMD ["uvicorn", "bikerebalancer.api:app", "--host", "0.0.0.0", "--port", "8000"]
