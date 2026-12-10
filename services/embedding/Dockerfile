FROM python:3.12-slim
WORKDIR /app
ENV PYTHONUNBUFFERED=1 FASTEMBED_CACHE_PATH=/models
COPY services/embedding/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
# Download the model at build time so replicas start fast and need no network.
ARG EMBEDDING_MODEL=nomic-ai/nomic-embed-text-v1.5
RUN python -c "from fastembed import TextEmbedding; TextEmbedding('${EMBEDDING_MODEL}')"
COPY common common
COPY services/embedding/app.py .
EXPOSE 8000
CMD ["uvicorn", "app:app", "--host", "0.0.0.0", "--port", "8000", "--no-access-log"]
