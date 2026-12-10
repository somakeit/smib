#!/usr/bin/env python3
"""Start a built SMIB image against a throwaway MongoDB and check that it comes up.

A successful `docker build` only proves the image assembled; this proves the app in it
actually boots, connects to the database, serves its web server and reports the version
it was built as. Publishing runs this before anything is pushed to the registry.

    python3 scripts/smoke_test.py --image smib:local
    python3 scripts/smoke_test.py --image smib:local --expect-version 2.4.0

Slack is deliberately not exercised. The tokens below are format-valid but fake, so
socket mode logs `invalid_auth` and retries; that does not stop the app from starting,
and talking to the real Slack API from CI is neither possible nor desirable.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
import uuid
from pathlib import Path

# Format-valid but fake: SlackSettings only checks the prefixes, and nothing here
# contacts Slack. See src/smib/config/slack.py.
SLACK_BOT_TOKEN = "xoxb-smoke-test-not-a-real-token"
SLACK_APP_TOKEN = "xapp-smoke-test-not-a-real-token"

# The app's own healthcheck already polls /api/ping; waiting for Docker to report the
# container healthy reuses that definition instead of duplicating it here.
HEALTH_TIMEOUT_SECONDS = 180


def run(*args: str, check: bool = True) -> str:
    """Run a command and return its stdout."""
    result = subprocess.run(args, capture_output=True, text=True, check=False)
    if check and result.returncode != 0:
        raise RuntimeError(f"{' '.join(args)} failed ({result.returncode}): {result.stderr.strip()}")
    return result.stdout.strip()


def logs(name: str, tail: str = "all") -> str:
    """Return a container's logs, both streams combined.

    Python's logging writes to stderr, so the app's own output arrives there rather than
    on stdout; reading only one stream would miss it.
    """
    result = subprocess.run(
        ("docker", "logs", "--tail", tail, name),
        capture_output=True, text=True, check=False,
    )
    return result.stdout + result.stderr


def container_state(name: str) -> tuple[str, str]:
    """Return the container's (status, health), with health "" when it has no check yet."""
    raw = run(
        "docker", "inspect", "-f",
        "{{.State.Status}}|{{if .State.Health}}{{.State.Health.Status}}{{end}}",
        name,
    )
    status, _, health = raw.partition("|")
    return status, health


def wait_for_health(name: str, timeout: int) -> None:
    """Block until the container reports healthy, or raise with its logs."""
    deadline = time.monotonic() + timeout
    last = ""
    while time.monotonic() < deadline:
        status, health = container_state(name)
        if (status, health) != last:
            print(f"  {name}: status={status} health={health or 'n/a'}", flush=True)
            last = (status, health)
        if health == "healthy":
            return
        # A clean exit is still a failure here: the app is supposed to stay up.
        if status == "exited":
            raise RuntimeError(f"{name} exited before becoming healthy")
        if health == "unhealthy":
            raise RuntimeError(f"{name} reported unhealthy")
        time.sleep(1)
    raise RuntimeError(f"{name} did not become healthy within {timeout}s")


def mongo_is_usable(image: str) -> bool:
    """Whether this host can run the MongoDB image at all.

    MongoDB 8.3 refuses to start on Linux 6.19+ kernels (SERVER-121912). CI's runners are
    older than that, but a developer's machine may not be, and failing the smoke test for
    that would be misleading.
    """
    name = f"smoke-mongo-probe-{uuid.uuid4().hex[:8]}"
    try:
        run("docker", "run", "--rm", "--name", name, "--entrypoint", "mongod", image, "--version")
        return True
    except RuntimeError as error:
        print(f"note: {image} will not run here: {error}", file=sys.stderr)
        return False


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--image", default="smib:local", help="the SMIB image to test")
    parser.add_argument(
        "--mongo-image",
        default="mongo:8.3.13",
        help="the MongoDB image to test against (keep in step with compose.yml)",
    )
    parser.add_argument(
        "--expect-version",
        default=None,
        help="fail unless the image reports this version (for a release build)",
    )
    parser.add_argument("--report", type=Path, default=None, help="write a markdown report here")
    parser.add_argument(
        "--timeout", type=int, default=HEALTH_TIMEOUT_SECONDS, help="seconds to wait for health"
    )
    args = parser.parse_args()

    run_id = uuid.uuid4().hex[:8]
    network = f"smib-smoke-{run_id}"
    mongo = f"smib-smoke-mongo-{run_id}"
    smib = f"smib-smoke-app-{run_id}"

    if not mongo_is_usable(args.mongo_image):
        print(f"SKIP: cannot run {args.mongo_image} on this host", file=sys.stderr)
        return 0

    created: list[tuple[str, str]] = []
    try:
        print(f"Creating network {network}", flush=True)
        run("docker", "network", "create", network)
        created.append(("network", network))

        print(f"Starting {args.mongo_image}", flush=True)
        run("docker", "run", "-d", "--name", mongo, "--network", network, args.mongo_image)
        created.append(("container", mongo))

        print(f"Starting {args.image}", flush=True)
        run(
            "docker", "run", "-d", "--name", smib, "--network", network,
            "-e", f"SMIB_SLACK_BOT_TOKEN={SLACK_BOT_TOKEN}",
            "-e", f"SMIB_SLACK_APP_TOKEN={SLACK_APP_TOKEN}",
            "-e", f"SMIB_DB_MONGO_DB_HOST={mongo}",
            args.image,
        )
        created.append(("container", smib))

        wait_for_health(smib, args.timeout)
        print("Container is healthy", flush=True)

        # The database is the part most likely to be silently broken, and the app logs
        # explicitly when it has initialised it.
        app_logs = logs(smib)
        if "Failed to initialise database" in app_logs:
            raise RuntimeError("the app failed to initialise the database")
        if "Initializing database" not in app_logs:
            raise RuntimeError("the app never reported initialising the database")

        version = run(
            "docker", "exec", smib,
            "python", "-c", "from importlib.metadata import version; print(version('smib'))",
        )
        print(f"Reported version: {version}", flush=True)
        if args.expect_version and version != args.expect_version:
            raise RuntimeError(f"image reports version {version}, expected {args.expect_version}")

        if args.report:
            args.report.write_text(
                "<!-- smoke-test -->\n"
                "### Smoke test\n\n"
                f"`{args.image}` started against `{args.mongo_image}`, "
                "became healthy and initialised its database.\n\n"
                f"- Reported version: `{version}`\n"
                f"- Web server and `/api/ping` healthcheck: responding\n"
                "- Slack: not exercised (fake tokens)\n"
            )
            print(f"Wrote report to {args.report}", flush=True)

        print("\nSmoke test passed", flush=True)
        return 0

    except Exception as error:  # noqa: BLE001 - report, dump logs and fail
        print(f"\nSmoke test FAILED: {error}", file=sys.stderr)
        for kind, name in created:
            if kind != "container":
                continue
            print(f"\n--- {name} logs (last 60 lines) ---", file=sys.stderr)
            print(logs(name, tail="60"), file=sys.stderr)
        return 1

    finally:
        for kind, name in reversed(created):
            if kind == "container":
                run("docker", "rm", "-f", name, check=False)
            else:
                run("docker", "network", "rm", name, check=False)


if __name__ == "__main__":
    sys.exit(main())
