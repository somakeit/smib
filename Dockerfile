## ------------------------------- Builder Stage ------------------------------ ##
# Debian plus the uv binary, rather than a python:* image: the Python version then comes
# from .python-version alone, which is the project's single source of truth for it. uv
# reads that file to install the interpreter, the same way it does for a dev environment,
# so the image cannot end up on a different Python to the one developers run. Renovate
# bumps .python-version, and requires-python in pyproject.toml tracks the same major.minor.
FROM debian:trixie-slim AS builder

RUN apt-get update && apt-get install --no-install-recommends -y \
        build-essential \
        ca-certificates \
        git && \
    apt-get clean && rm -rf /var/lib/apt/lists/*

COPY --from=ghcr.io/astral-sh/uv:0.13.14 /uv /uvx /bin/

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_INSTALL_DIR=/opt/python \
    UV_PYTHON_PREFERENCE=only-managed

WORKDIR /app

# The one place the Python version is written down. uv installs exactly this.
COPY .python-version ./
RUN --mount=type=cache,target=/root/.cache/uv \
    uv python install

# Copy bare minimum for requirements install
COPY pyproject.toml uv.lock README.md ./

# Override to dummy version when installing dependencies only
ENV SETUPTOOLS_SCM_PRETEND_VERSION=0.0.0
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --locked --no-install-project --no-install-workspace

# Copy entire context - so we can calculate the git revision when VERSION is not given
COPY . .

# CI passes the version it worked out from the release tag, so the build does not need
# the git history. Left empty for a local build, where hatch-vcs reads .git instead.
ARG VERSION=""
ENV SETUPTOOLS_SCM_PRETEND_VERSION=${VERSION}
RUN --mount=type=cache,target=/root/.cache/uv \
    uv pip install -e .

# The interpreter is copied into the runtime stage whole, so drop the parts a server
# image never uses: the GUI and demo modules, the bundled pip (uv installs packages at
# build time, not at run time) and the documentation data. Saves roughly 20MB.
RUN STDLIB="$(find /opt/python -mindepth 3 -maxdepth 3 -type d -path '*/lib/python3.*' -print -quit)" && \
    [ -d "${STDLIB}/encodings" ] || { echo "'${STDLIB}' is not the Python stdlib" >&2; exit 1; } && \
    rm -rf \
        "${STDLIB}/idlelib" \
        "${STDLIB}/ensurepip" \
        "${STDLIB}/pydoc_data" \
        "${STDLIB}/tkinter" \
        "${STDLIB}/turtledemo" \
        "${STDLIB}/test" \
        "${STDLIB}/site-packages/pip" \
        "${STDLIB}"/site-packages/pip-*.dist-info && \
    find "${STDLIB}" -name '__pycache__' -type d -prune -exec rm -rf {} + && \
    .venv/bin/python -c "import smib, ssl, sqlite3, asyncio, importlib.metadata"

## ------------------------------- Production Stage ------------------------------ ##
# Debian again, with no system Python: the interpreter copied in below is the uv-managed
# one the venv was built against, so there is only ever one Python in the image.
FROM debian:trixie-slim AS runtime

RUN apt-get update && apt-get install --no-install-recommends -y \
        ca-certificates && \
    apt-get clean && rm -rf /var/lib/apt/lists/* && \
    useradd smibuser

WORKDIR /app

# The uv-managed interpreter the virtual environment points at.
COPY --from=builder /opt/python /opt/python

# Copy the entire source directory and virtual environment
COPY --from=builder /app/src ./src
COPY --from=builder /app/.venv ./.venv
COPY --from=builder /app/pyproject.toml ./pyproject.toml

USER smibuser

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
