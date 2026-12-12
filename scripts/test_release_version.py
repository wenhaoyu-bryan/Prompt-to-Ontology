import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import release_version
from release_version import compare_versions, parse_version


class ReleaseVersionTests(unittest.TestCase):
    def test_semver_precedence(self):
        ordered = ["1.0.4", "1.1.0-alpha.1", "1.1.0-alpha.2", "1.1.0-beta.1", "1.1.0"]
        for older, newer in zip(ordered, ordered[1:]):
            self.assertLess(compare_versions(older, newer), 0)
            self.assertGreater(compare_versions(newer, older), 0)

    def test_rejects_invalid_versions(self):
        for value in ("v1.0.5", "1.0", "01.0.0", "1.0.0-alpha.01", "1.0.0+build"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                parse_version(value)

    def test_version_files_without_reading_tags_or_archive_manifest(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            frontend = root / "frontend"
            frontend.mkdir()
            (root / "VERSION").write_text("0.4.0\n")
            (frontend / "package.json").write_text(json.dumps({"version": "0.4.0"}))
            lock = {"version": "0.4.0", "packages": {"": {"version": "0.4.0"}}}
            (frontend / "package-lock.json").write_text(json.dumps(lock))
            with patch.object(release_version, "ROOT", root), patch.object(
                release_version, "release_tags", side_effect=AssertionError("Unexpected Git lookup")
            ):
                release_version.validate("0.4.0", False, files_only=True)
                (frontend / "package.json").write_text(json.dumps({"version": "0.1.1"}))
                with self.assertRaisesRegex(ValueError, "frontend/package.json"):
                    release_version.validate("0.4.0", False, files_only=True)
                with self.assertRaisesRegex(ValueError, "checkbox"):
                    release_version.validate("0.4.0-alpha.1", False)

    def test_ref_lookup_reads_unpeeled_objects(self):
        refs = "refs/tags/v0.4.0 first\nrefs/tags/archive/v0.4.0 second\n"
        with patch.object(release_version.subprocess, "check_output", return_value=refs) as git:
            self.assertEqual(
                release_version.release_tags(),
                {"v0.4.0": "first", "archive/v0.4.0": "second"},
            )
        self.assertIn("--format=%(refname) %(objectname)", git.call_args.args[0])

    def setUp(self):
        self.legacy_tags = {
            "v0.4.0": "old-pet-food",
            "v0.5.0": "old-assisted-build",
            "v0.11.0": "old-retail",
        }
        self.tags = {**self.legacy_tags}
        self.tags.update({f"archive/{tag}": sha for tag, sha in self.legacy_tags.items()})

    def test_status_distinguishes_untouched_tags_and_reused_names(self):
        self.assertEqual(release_version.tag_status("0.4.0", self.tags, self.legacy_tags), "legacy")
        self.assertEqual(release_version.tag_status("0.4.1", self.tags, self.legacy_tags), "missing")
        self.tags["v0.4.0"] = "new-reset"
        self.assertEqual(release_version.tag_status("0.4.0", self.tags, self.legacy_tags), "active")

    def test_reset_ignores_archived_higher_numbers_but_requires_vacant_tag(self):
        with self.assertRaisesRegex(ValueError, r"v0.4.0 already exists \(legacy\)"):
            release_version.validate_tag("0.4.0", self.tags, self.legacy_tags)
        del self.tags["v0.4.0"]
        release_version.validate_tag("0.4.0", self.tags, self.legacy_tags)

    def test_reset_rejects_missing_or_mismatched_backups(self):
        del self.tags["v0.4.0"]
        del self.tags["archive/v0.5.0"]
        self.tags["archive/v0.11.0"] = "different-object"
        with self.assertRaisesRegex(ValueError, "archive tags: v0.5.0, v0.11.0"):
            release_version.validate_tag("0.4.0", self.tags, self.legacy_tags)

    def test_other_versions_require_the_reset_first(self):
        del self.tags["v0.4.0"]
        with self.assertRaisesRegex(ValueError, "Publish the reset release v0.4.0"):
            release_version.validate_tag("0.4.1", self.tags, self.legacy_tags)
        self.tags["v0.11.0"] = "unexpected-unarchived-release"
        with self.assertRaisesRegex(ValueError, "Publish the reset release v0.4.0"):
            release_version.validate_tag("0.4.0", self.tags, self.legacy_tags)

    def test_future_release_order_and_reuse_of_archive_names(self):
        self.tags["v0.4.0"] = "new-reset"
        release_version.validate_tag("0.4.1", self.tags, self.legacy_tags)
        self.tags["v0.4.2"] = "later-patch"
        with self.assertRaisesRegex(ValueError, "newer than existing tag v0.4.2"):
            release_version.validate_tag("0.4.1", self.tags, self.legacy_tags)
        with self.assertRaisesRegex(ValueError, r"v0.5.0 already exists \(legacy\)"):
            release_version.validate_tag("0.5.0", self.tags, self.legacy_tags)
        del self.tags["v0.5.0"]
        release_version.validate_tag("0.5.0", self.tags, self.legacy_tags)
        del self.tags["archive/v0.5.0"]
        with self.assertRaisesRegex(ValueError, "archive tags: v0.5.0"):
            release_version.validate_tag("0.5.0", self.tags, self.legacy_tags)

    def test_previous_tag_skips_original_release_numbers_and_invalid_tags(self):
        self.assertEqual(release_version.previous_tag("0.4.0", self.tags, self.legacy_tags), "")
        self.tags.update({
            "v0.4.0": "new-reset",
            "v0.4.1-beta.2": "beta",
            "v0.4.1": "new-patch",
            "v0.4.2": "future-patch",
            "v-not-a-version": "ignored",
        })
        self.assertEqual(release_version.previous_tag("0.4.1", self.tags, self.legacy_tags), "v0.4.1-beta.2")
        self.assertEqual(release_version.previous_tag("0.4.2", self.tags, self.legacy_tags), "v0.4.1")


if __name__ == "__main__":
    unittest.main()
