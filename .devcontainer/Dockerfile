FROM mcr.microsoft.com/devcontainers/python:1-3.12-bookworm

# WeasyPrint draws PDFs with Pango; psql is used by the setup script.
# The base image ships a yarn apt source whose signing key has expired; apt-get update fails on it.
RUN rm -f /etc/apt/sources.list.d/yarn.list \
    && apt-get update \
    && apt-get install -y --no-install-recommends \
        libpango-1.0-0 libpangoft2-1.0-0 fonts-dejavu-core postgresql-client \
    && rm -rf /var/lib/apt/lists/* \
    && pip install --no-cache-dir uv

# Codespaces containers can resolve IPv6 addresses they cannot reach; prefer IPv4 so downloads
# (uv, pip, Playwright) do not time out.
RUN echo 'precedence ::ffff:0:0/96 100' >> /etc/gai.conf
