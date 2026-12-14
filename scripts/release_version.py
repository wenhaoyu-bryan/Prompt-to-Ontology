"""Validate a proposed GitHub release against this repository's version files."""

import argparse
import json
import subprocess
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
from release_readiness.versions import (  # noqa: E402
    RESET_VERSION, TAG_PREFIX, active_versions, compare_versions, parse_version, previous_tag,
    require_archives, tag_status, validate_tag,
)


def release_tags():
    """Read exact tag objects so a republished version can differ from its archive."""
    refs = subprocess.check_output(
        [
            "git", "for-each-ref", "--format=%(refname) %(objectname)",
            "refs/tags/v*", "refs/tags/archive/v*",
        ],
        cwd=ROOT,
        text=True,
    )
    return {
        ref.removeprefix("refs/tags/"): sha
        for ref, sha in (line.split() for line in refs.splitlines())
    }


def legacy_release_tags():
    path = ROOT / "scripts/legacy-release-tags.json"
    return json.loads(path.read_text())


def validate(version, prerelease, files_only=False):
    _, identifiers = parse_version(version)
    if not files_only and bool(identifiers) != prerelease:
        raise ValueError("Prerelease checkbox must match the version suffix (e.g. -alpha.1)")

    product_version = (ROOT / "VERSION").read_text().strip()
    package = json.loads((ROOT / "frontend/package.json").read_text())
    lock = json.loads((ROOT / "frontend/package-lock.json").read_text())
    found = {
        "VERSION": product_version,
        "frontend/package.json": package["version"],
        "frontend/package-lock.json": lock["version"],
        "frontend/package-lock.json packages root": lock["packages"][""]["version"],
    }
    for path, value in found.items():
        if value != version:
            raise ValueError(f"{path} contains {value!r}; expected {version!r}")

    if files_only:
        print(f"Version files agree on {version}")
        return

    validate_tag(version, release_tags(), legacy_release_tags())
    print(f"Release version {TAG_PREFIX}{version} is valid")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("version", help="SemVer without the v prefix")
    parser.add_argument("--prerelease", action="store_true")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--files-only", action="store_true", help="Check version files without requiring an unissued tag")
    mode.add_argument("--tag-status", action="store_true", help="Print legacy, active, or missing for the exact tag")
    mode.add_argument("--previous-tag", action="store_true", help="Print the previous active release tag, if any")
    args = parser.parse_args()
    if args.tag_status:
        print(tag_status(args.version, release_tags(), legacy_release_tags()))
    elif args.previous_tag:
        print(previous_tag(args.version, release_tags(), legacy_release_tags()))
    else:
        validate(args.version, args.prerelease, files_only=args.files_only)
