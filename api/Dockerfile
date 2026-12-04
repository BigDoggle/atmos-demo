FROM python:3.12-slim
LABEL org.opencontainers.image.source="https://github.com/BigDoggle/atmos-demo"
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt && useradd --uid 10001 --create-home atmos && install -d -o atmos -g atmos /data
COPY main.py .
USER atmos
CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000", "--no-access-log"]
