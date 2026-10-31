FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

# libpq for psycopg2. Nothing else is needed: there is no OMR reader here, so no
# opencv and no GUI libraries, and no Chromium because nothing renders a PDF.
RUN apt-get update \
 && apt-get install -y --no-install-recommends libpq5 \
 && rm -rf /var/lib/apt/lists/*

# Dependencies first, so a source change does not reinstall them.
COPY requirements.txt requirements-dev.txt ./

# DEV_DEPS=true installs pytest and ruff. docker-compose.yml sets it; a
# production build does not, so test tooling never ships.
ARG DEV_DEPS=false
RUN if [ "$DEV_DEPS" = "true" ]; then pip install -r requirements-dev.txt; \
    else pip install -r requirements.txt; fi

COPY . .

ENV FLASK_APP=main.py PORT=5000
EXPOSE 5000
CMD ["python", "main.py"]
