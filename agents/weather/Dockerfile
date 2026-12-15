# Example A2A weather agent (agents profile, dev only). Same pinned base as
# pgvector/Dockerfile, so the stack carries one Python base image.
FROM python:3.11-slim-bookworm@sha256:a83ba18aef0f865b1a4a611c2cf460fe446f2795673bbb9fe43be570439e3b39

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

COPY agents/weather/requirements.txt .
# Every package, direct or transitive, is pinned with its hashes.
RUN pip install --no-cache-dir --require-hashes --requirement requirements.txt \
    && pip check \
    && useradd --no-create-home --uid 65532 agent

COPY agents/weather/weather_agent.py .

USER agent

EXPOSE 9999

CMD ["python", "weather_agent.py"]
