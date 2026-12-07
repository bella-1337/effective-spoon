# Strands Decider server for the remote GPU host. Upstream publishes no
# container image, so this installs the strands-decider package and its CUDA
# PyTorch stack from the hash-locked requirements.txt (regenerate it from
# requirements.in; see gpu-host/README.md). No model weights are baked in:
# the decider-download service fetches the checkpoint at DECIDER_MODEL_REVISION
# into state/decider/hf, and the decider service serves it offline.
FROM python:3.11-slim-bookworm@sha256:a83ba18aef0f865b1a4a611c2cf460fe446f2795673bbb9fe43be570439e3b39

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    HF_HOME=/hf \
    HOME=/tmp

COPY requirements.txt /tmp/requirements.txt
# Every file is checked against the lock's hashes, only wheels are accepted (no
# compiler runs or stays in the image), and --no-deps installs exactly the
# locked set. The CUDA torch wheels come from the PyTorch index; the hashes stop
# either index from substituting a different file.
RUN pip install --no-deps --require-hashes --only-binary=:all: \
        --index-url https://pypi.org/simple \
        --extra-index-url https://download.pytorch.org/whl/cu128 \
        -r /tmp/requirements.txt \
    && rm /tmp/requirements.txt \
    && strands-decider --help > /dev/null \
    && hf --help > /dev/null

# Compose runs it as the deploying user; this is the fallback for plain docker run.
USER 65532:65532
ENTRYPOINT ["strands-decider"]
CMD ["--help"]
