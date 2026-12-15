FROM python:3.15.2-slim

WORKDIR /app

ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1

COPY requirements.txt .
RUN python -m pip install --no-cache-dir -r requirements.txt \
    && python -m pip uninstall --yes pip

COPY main.py alembic.ini ./
COPY app ./app
COPY config ./config
COPY docs/api/error-registry.json ./docs/api/error-registry.json
COPY migrations ./migrations
COPY seed/catalogs ./seed/catalogs
COPY seed/app_configs ./seed/app_configs
COPY seed/legal_documents ./seed/legal_documents
COPY seed/reports ./seed/reports
COPY seed/auth/common_passwords.txt ./seed/auth/common_passwords.txt
COPY seed/auth/breached_passwords.txt ./seed/auth/breached_passwords.txt

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD ["python", "-c", "from urllib.request import urlopen; urlopen('http://127.0.0.1:8000/health/ready', timeout=3)"]

CMD ["python", "-m", "uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000"]
