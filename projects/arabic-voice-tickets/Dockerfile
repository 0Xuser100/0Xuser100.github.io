FROM python:3.11-slim
WORKDIR /app
RUN apt-get update && apt-get install -y --no-install-recommends libgomp1 && rm -rf /var/lib/apt/lists/* \
    && useradd --uid 10001 --create-home voice && mkdir /data && chown voice /data
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY app.py routing.py training.json ./
USER voice
EXPOSE 8000
CMD ["uvicorn","app:app","--host","0.0.0.0","--port","8000"]
