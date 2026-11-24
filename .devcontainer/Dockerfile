FROM mcr.microsoft.com/devcontainers/python:1-3.12-bookworm

# WeasyPrint draws PDFs with Pango; psql is used by the setup script.
RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        libpango-1.0-0 libpangoft2-1.0-0 fonts-dejavu-core postgresql-client \
    && rm -rf /var/lib/apt/lists/* \
    && pip install --no-cache-dir uv
