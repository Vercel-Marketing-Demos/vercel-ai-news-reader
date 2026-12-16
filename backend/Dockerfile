FROM python:3.12-slim
WORKDIR /app
# ffmpeg cuts podcast episodes into small parts for transcription.
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg && rm -rf /var/lib/apt/lists/*

# requirements.txt is shared with the Python API; only the scorer needs the embedding model.
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt fastembed

# Bake the embedding model into the image so new instances start without downloading it.
ENV FASTEMBED_CACHE_PATH=/models
RUN python -c "from fastembed import TextEmbedding; TextEmbedding('BAAI/bge-small-en-v1.5')"

COPY worker.py sources.py articles.py scoring.py db.py podcasts.py ./
CMD ["python", "-u", "worker.py"]
