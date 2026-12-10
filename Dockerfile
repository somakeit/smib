## ------------------------------- Builder Stage ------------------------------ ##
FROM python:3.14.7-bookworm AS builder

RUN apt-get update && apt-get install --no-install-recommends -y \
        build-essential && \
    apt-get clean && rm -rf /var/lib/apt/lists/*

# Download the latest installer, install it and then remove it
ADD https://astral.sh/uv/install.sh /install.sh
ENV UV_VERSION=0.13.5
RUN chmod -R 755 /install.sh && /install.sh && rm /install.sh

# Set up the UV environment path correctly
ENV PATH="/root/.local/bin:${PATH}"

WORKDIR /app

# Copy bare minimum for requirements install
COPY pyproject.toml README.md ./

# Override to dummy version when installing dependencies only
ENV SETUPTOOLS_SCM_PRETEND_VERSION=0.0.0
RUN uv sync --no-install-project --no-install-workspace

# Copy entire context - so we can calculate the git revision when VERSION is not given
COPY . .

# CI passes the version it worked out from the release tag, so the build does not need
# the git history. Left empty for a local build, where hatch-vcs reads .git instead.
ARG VERSION=""
ENV SETUPTOOLS_SCM_PRETEND_VERSION=${VERSION}
RUN uv pip install -e .

## ------------------------------- Production Stage ------------------------------ ##
FROM python:3.14.7-slim-bookworm AS runtime

RUN useradd smibuser
USER smibuser

WORKDIR /app

# Copy the entire source directory and virtual environment
COPY --from=builder /app/src ./src
COPY --from=builder /app/.venv ./.venv
COPY --from=builder /app/pyproject.toml ./pyproject.toml

# Set up environment variables for production
ENV PATH="/app/.venv/bin:$PATH"
ENV PYTHONPATH="/app/src"

COPY docker/healthcheck.py ./healthcheck.py

HEALTHCHECK --interval=10s --timeout=10s --start-period=8s --retries=3 \
 CMD ["python", "/app/healthcheck.py"]

# GHCR reads the package description and repository link from these. Declared after the
# build steps so a change of version or commit does not invalidate the layers above.
ARG VERSION=""
ARG COMMIT_SHA=""
ARG BUILD_TIMESTAMP=""
ARG REPOSITORY_URL="https://github.com/somakeit/smib"
LABEL org.opencontainers.image.title="S.M.I.B." \
      org.opencontainers.image.description="The SoMakeIt Bot" \
      org.opencontainers.image.source="${REPOSITORY_URL}" \
      org.opencontainers.image.url="${REPOSITORY_URL}" \
      org.opencontainers.image.documentation="${REPOSITORY_URL}/blob/master/README.md" \
      org.opencontainers.image.licenses="MIT" \
      org.opencontainers.image.version="${VERSION}" \
      org.opencontainers.image.revision="${COMMIT_SHA}" \
      org.opencontainers.image.created="${BUILD_TIMESTAMP}"

CMD ["python", "-m", "smib"]
