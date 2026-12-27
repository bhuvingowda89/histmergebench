import io
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock

from histmergebench.model import ValidationError
from histmergebench.provenance import (PinnedFile, TrustedExploratoryRoot, authorize_train_ticket,
                                       git_blob_sha1, open_exploratory)


class ProvenanceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(dir="/private/tmp")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        self.data = b"synthetic fixture only\n"
        (self.root / "000.csv").write_bytes(self.data)
        self.trusted = TrustedExploratoryRoot(self.root, "synthetic-manifest-v1",
                                             (PinnedFile("000", len(self.data), git_blob_sha1(self.data)),))

    def test_pre_io_rejection(self):
        opener = Mock(side_effect=AssertionError("opener must not be called"))
        for file_id, role in [("012", "exploratory"), ("279", "exploratory"),
                              ("280", "exploratory"), ("001", "reserved"),
                              ("1", "exploratory"), ("001.csv", "exploratory"),
                              ("001", "unknown")]:
            with self.subTest(file_id=file_id, role=role), self.assertRaises(ValidationError):
                open_exploratory(self.root / f"{file_id}.csv", file_id, role, self.trusted, opener)
        opener.assert_not_called()

    def test_explicit_allowlist_and_path_binding(self):
        for i in range(12):
            authorize_train_ticket(f"{i:03d}", "exploratory")
        self.assertEqual(open_exploratory(self.root / "000.csv", "000", "exploratory", self.trusted), self.data)
        opener = Mock(side_effect=AssertionError("opener must not be called"))
        for path in (self.root / "other.csv", Path("000.csv"), self.root / "sub/../000.csv"):
            with self.subTest(path=path), self.assertRaises(ValidationError):
                open_exploratory(path, "000", "exploratory", self.trusted, opener)
        opener.assert_not_called()

    def test_symlink_and_root_rejection_before_opener(self):
        other = self.root / "other-synthetic.bin"
        other.write_bytes(self.data)
        (self.root / "000.csv").unlink()
        (self.root / "000.csv").symlink_to(other)
        opener = Mock(side_effect=AssertionError("opener must not be called"))
        with self.assertRaises(ValidationError):
            open_exploratory(self.root / "000.csv", "000", "exploratory", self.trusted, opener)
        opener.assert_not_called()
        alias = self.root.parent / (self.root.name + "-alias")
        alias.symlink_to(self.root)
        self.addCleanup(alias.unlink)
        with self.assertRaises(ValidationError):
            TrustedExploratoryRoot(alias, "synthetic", self.trusted.files)

    def test_pinned_byte_size_and_hash(self):
        bad_size = TrustedExploratoryRoot(self.root, "synthetic", (PinnedFile("000", len(self.data) + 1, git_blob_sha1(self.data)),))
        with self.assertRaisesRegex(ValidationError, "pinned"):
            open_exploratory(self.root / "000.csv", "000", "exploratory", bad_size)
        bad_hash = TrustedExploratoryRoot(self.root, "synthetic", (PinnedFile("000", len(self.data), "0" * 40),))
        with self.assertRaisesRegex(ValidationError, "pinned"):
            open_exploratory(self.root / "000.csv", "000", "exploratory", bad_hash)
        opener = Mock(return_value=io.BytesIO(self.data))
        self.assertEqual(open_exploratory(self.root / "000.csv", "000", "exploratory", self.trusted, opener), self.data)
        opener.assert_called_once()
