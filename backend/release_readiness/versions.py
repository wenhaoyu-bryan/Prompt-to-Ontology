"""Offline version checks shared with scripts/release_version.py. Standard library only."""

from functools import cmp_to_key
import re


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
