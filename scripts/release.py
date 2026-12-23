# /// script
# requires-python = ">=3.11"
# dependencies = ["python-dotenv>=1.0"]
# ///
"""Build the Docker image, push it to the private registry and tag the release in git.

    uv run scripts/release.py              # v0.0.1 first, then bump the patch version
    uv run scripts/release.py --minor      # v0.1.0
    uv run scripts/release.py --major      # v1.0.0
    uv run scripts/release.py --dry-run    # only show what would happen

The registry comes from DOCKER_REGISTRY in .env (see .env.example).
"""

import argparse
import os
import re
import subprocess
import sys
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
IMAGE = "computerlogger"
BRANCH = "main"
FIRST_VERSION = (0, 0, 1)


def run(*cmd: str) -> None:
    print(f"\n> {' '.join(cmd)}", flush=True)
    subprocess.run(cmd, cwd=ROOT, check=True)


def output(*cmd: str) -> str:
    return subprocess.run(
        cmd, cwd=ROOT, check=True, stdout=subprocess.PIPE, text=True
    ).stdout.strip()


def next_version(tags: list[str], bump: str) -> str:
    matches = (re.fullmatch(r"v(\d+)\.(\d+)\.(\d+)", tag) for tag in tags)
    versions = [tuple(map(int, m.groups())) for m in matches if m]
    if not versions:
        version = FIRST_VERSION
    else:
        major, minor, patch = max(versions)
        version = {
            "major": (major + 1, 0, 0),
            "minor": (major, minor + 1, 0),
            "patch": (major, minor, patch + 1),
        }[bump]
    return "v{}.{}.{}".format(*version)


def check_git_state() -> None:
    """The tag must describe exactly what is in the image and on the remote."""
    if output("git", "branch", "--show-current") != BRANCH:
        sys.exit(f"Releases are made from '{BRANCH}'.")
    if output("git", "status", "--porcelain"):
        sys.exit("Working tree is not clean. Commit or stash your changes first.")
    if output("git", "rev-parse", "HEAD") != output("git", "rev-parse", f"origin/{BRANCH}"):
        sys.exit(f"'{BRANCH}' is not in sync with origin/{BRANCH}. Push or pull first.")


def main() -> None:
    parser = argparse.ArgumentParser(description="Release the ComputerLogger Docker image.")
    group = parser.add_mutually_exclusive_group()
    for part in ("major", "minor", "patch"):
        group.add_argument(
            f"--{part}", dest="bump", action="store_const", const=part, help=f"bump the {part} version"
        )
    parser.set_defaults(bump="patch")
    parser.add_argument("--dry-run", action="store_true", help="show the release without making it")
    args = parser.parse_args()

    load_dotenv(ROOT / ".env")
    registry = os.environ.get("DOCKER_REGISTRY", "").strip().rstrip("/")
    if not registry:
        sys.exit("DOCKER_REGISTRY is not set. Copy .env.example to .env and fill it in.")

    run("git", "fetch", "--tags", "origin")
    version = next_version(output("git", "tag", "--list", "v*").splitlines(), args.bump)
    image = f"{registry}/{IMAGE}"
    print(f"\nRelease {version} -> {image}:{version} and {image}:latest")
    if args.dry_run:
        return

    check_git_state()

    # --pull: always build on the newest .NET patch release instead of a cached base image.
    run("docker", "build", "--pull", "-t", f"{image}:{version}", "-t", f"{image}:latest", ".")

    # Tag git only once the image is in the registry, so a failed push leaves no tag behind.
    run("docker", "push", f"{image}:{version}")
    run("git", "tag", "-a", version, "-m", f"Release {version}")
    try:
        run("git", "push", "origin", f"refs/tags/{version}")
    except subprocess.CalledProcessError:
        run("git", "tag", "-d", version)
        raise
    run("docker", "push", f"{image}:latest")

    print(f"\nReleased {version}")


if __name__ == "__main__":
    try:
        main()
    except subprocess.CalledProcessError as error:
        sys.exit(f"\nFailed (exit code {error.returncode}): {' '.join(error.cmd)}")
