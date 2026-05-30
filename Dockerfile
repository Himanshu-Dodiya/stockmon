FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

# DATA_DIR is mounted as a volume so the database survives container restarts.
ENV DATA_DIR=/data
VOLUME ["/data"]

CMD ["python", "-m", "bsewatch"]
