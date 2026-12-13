"""Validate a proposed GitHub release against this repository's version files."""

import argparse
import json
import re
import subprocess
from functools import cmp_to_key
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
TAG_PREFIX = "v"
RESET_VERSION = "0.4.0"
SEMVER = re.compile(
    r"^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)"
    r"(?:-([0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*))?$"
)


def parse_version(value):
    match = SEMVER.fullmatch(value)
    if not match:
        raise ValueError(f"Invalid SemVer version: {value!r}")
    core = tuple(int(part) for part in match.group(1, 2, 3))
    prerelease = match.group(4)
    identifiers = prerelease.split(".") if prerelease else None
    if identifiers and any(part.isdigit() and len(part) > 1 and part[0] == "0" for part in identifiers):
        raise ValueError(f"Numeric prerelease identifiers cannot have leading zeroes: {value!r}")
    return core, identifiers


def compare_versions(left, right):
    left_core, left_pre = parse_version(left)
    right_core, right_pre = parse_version(right)
    if left_core != right_core:
        return (left_core > right_core) - (left_core < right_core)
    if left_pre is None or right_pre is None:
        return (left_pre is None) - (right_pre is None)
    for a, b in zip(left_pre, right_pre):
        a_numeric, b_numeric = a.isdigit(), b.isdigit()
        if a_numeric != b_numeric:
            return -1 if a_numeric else 1
        if a != b:
            if a_numeric:
                return (int(a) > int(b)) - (int(a) < int(b))
            return (a > b) - (a < b)
    return (len(left_pre) > len(right_pre)) - (len(left_pre) < len(right_pre))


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


def tag_status(version, tags, legacy_tags):
    parse_version(version)
    tag = f"{TAG_PREFIX}{version}"
    if tag not in tags:
        return "missing"
    return "legacy" if tags[tag] == legacy_tags.get(tag) else "active"


def active_versions(tags, legacy_tags):
    for tag in tags:
        if not tag.startswith(TAG_PREFIX):
            continue
        version = tag[len(TAG_PREFIX):]
        try:
            status = tag_status(version, tags, legacy_tags)
        except ValueError:
            continue
        if status == "active":
            yield version


def previous_tag(version, tags, legacy_tags):
    parse_version(version)
    earlier = (
        candidate for candidate in active_versions(tags, legacy_tags)
        if compare_versions(candidate, version) < 0
    )
    previous = max(earlier, key=cmp_to_key(compare_versions), default=None)
    return f"{TAG_PREFIX}{previous}" if previous is not None else ""


def require_archives(tags, legacy_tags):
    missing = [tag for tag, sha in legacy_tags.items() if tags.get(f"archive/{tag}") != sha]
    if missing:
        raise ValueError(f"Missing or mismatched archive tags: {', '.join(missing)}")


def validate_tag(version, tags, legacy_tags):
    tag = f"{TAG_PREFIX}{version}"
    status = tag_status(version, tags, legacy_tags)
    if status != "missing":
        raise ValueError(f"Release tag {tag} already exists ({status})")

    reset_tag = f"{TAG_PREFIX}{RESET_VERSION}"
    if reset_tag not in legacy_tags:
        raise ValueError(f"Legacy release manifest is missing {reset_tag}")

    latest = max(active_versions(tags, legacy_tags), key=cmp_to_key(compare_versions), default=None)
    if latest is None and version == RESET_VERSION:
        require_archives(tags, legacy_tags)
        return

    if tag_status(RESET_VERSION, tags, legacy_tags) != "active":
        raise ValueError(f"Publish the reset release {reset_tag} before any other version")
    if compare_versions(version, latest) <= 0:
        raise ValueError(f"{tag} must be newer than existing tag {TAG_PREFIX}{latest}")
    if tag in legacy_tags:
        require_archives(tags, {tag: legacy_tags[tag]})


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
