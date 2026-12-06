FROM python:3.12-slim
LABEL org.opencontainers.image.source="https://github.com/BigDoggle/atoms-demo"
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY api/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt && useradd --uid 10001 --create-home atoms && install -d -o atoms -g atoms /data
COPY api/*.py ./
COPY web/src/StarterApp.tsx web/src/preview.css ./starter/
USER atoms
CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000", "--no-access-log"]
