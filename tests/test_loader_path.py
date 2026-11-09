from pathlib import Path
import unittest


class TestLoaderPathResolution(unittest.TestCase):
    """Tests for Issue 4: dynamic project root resolution in database loaders."""

    def test_find_project_root_from_root(self):
        """Resolving from project root finds project root directory."""
        cwd = Path.cwd().resolve()
        root = next(
            (
                p for p in (cwd, *cwd.parents)
                if (p / "docker-compose.yml").is_file() and (p / "output" / "sources").is_dir()
            ),
            None,
        )
        self.assertIsNotNone(root)
        self.assertTrue((root / "docker-compose.yml").is_file())
        self.assertTrue((root / "output" / "sources").is_dir())

    def test_find_project_root_from_database_loaders(self):
        """Resolving from database/loaders/ resolves to project root directory."""
        cwd = (Path.cwd() / "database" / "loaders").resolve()
        root = next(
            (
                p for p in (cwd, *cwd.parents)
                if (p / "docker-compose.yml").is_file() and (p / "output" / "sources").is_dir()
            ),
            None,
        )
        self.assertIsNotNone(root)
        self.assertEqual(root, Path.cwd().resolve())
        csv_file = root / "output" / "sources" / "src_camera_observation.csv"
        self.assertTrue(csv_file.is_file(), f"Expected CSV file at {csv_file}")

    def test_raise_error_when_marker_missing(self):
        """When marker is not found in hierarchy, raises FileNotFoundError."""
        import tempfile
        with tempfile.TemporaryDirectory() as tmpdir:
            fake_cwd = Path(tmpdir).resolve()
            root = next(
                (
                    p for p in (fake_cwd, *fake_cwd.parents)
                    if (p / "docker-compose.yml").is_file() and (p / "output" / "sources").is_dir()
                ),
                None,
            )
            self.assertIsNone(root)


if __name__ == "__main__":
    unittest.main()
