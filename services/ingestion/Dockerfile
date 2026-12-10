FROM python:3.12-slim
WORKDIR /app
ENV PYTHONUNBUFFERED=1 TESSDATA_PREFIX=/usr/share/tesseract-ocr/5/tessdata
RUN apt-get update && apt-get install -y --no-install-recommends tesseract-ocr tesseract-ocr-eng \
    && rm -rf /var/lib/apt/lists/*
COPY services/ingestion/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
# Same tokenizer as the embedding model, so chunk sizes are measured correctly.
RUN python -c "from huggingface_hub import hf_hub_download as d; import shutil; shutil.copy(d('nomic-ai/nomic-embed-text-v1.5','tokenizer.json'),'/app/tokenizer.json')"
COPY common common
COPY services/ingestion/*.py ./
CMD ["python", "worker.py"]
