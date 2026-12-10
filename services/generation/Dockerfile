FROM python:3.12-slim
WORKDIR /app
ENV PYTHONUNBUFFERED=1
COPY services/generation/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY common common
COPY services/generation/app.py .
CMD ["uvicorn", "app:app", "--host", "0.0.0.0", "--port", "8000", "--no-access-log"]
