FROM python:3.11-slim

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY video_server.py .

ENV PYTHONUNBUFFERED=1

CMD ["python", "video_server.py"]