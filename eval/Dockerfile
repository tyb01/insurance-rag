FROM python:3.12-slim
COPY requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir -r /tmp/requirements.txt
ENV HOME=/tmp RAGAS_DO_NOT_TRACK=true PYTHONUNBUFFERED=1
WORKDIR /eval
ENTRYPOINT ["python", "/eval/run_eval.py"]
