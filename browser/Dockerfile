# Browser MCP server (browser profile, dev only): reads public web pages with
# the Obscura headless browser. Same pinned Python base as pgvector/Dockerfile;
# Obscura's own image is distroless, so only its binary is copied from it.
FROM h4ckf0r0day/obscura:0.2.9@sha256:75d13c945fd13596575cc26ac256944650834d7dea343a1a0b4f94d2098afe0d AS obscura

FROM python:3.11-slim-bookworm@sha256:a83ba18aef0f865b1a4a611c2cf460fe446f2795673bbb9fe43be570439e3b39

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

COPY browser/requirements.txt .
# Every package, direct or transitive, is pinned with its hashes.
RUN pip install --no-cache-dir --require-hashes --requirement requirements.txt \
    && pip check \
    && useradd --no-create-home --uid 65532 browser

COPY --from=obscura /obscura /usr/local/bin/obscura
COPY browser/browser_server.py .

USER browser

EXPOSE 8002

CMD ["python", "browser_server.py"]
