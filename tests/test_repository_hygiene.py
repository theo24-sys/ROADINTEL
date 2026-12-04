from __future__ import annotations

import re
import subprocess
import unittest
from pathlib import Path, PurePosixPath


ROOT = Path(__file__).resolve().parents[1]
LICENSED_SOURCE_FILES = {
    "ma3route_crashes_algorithmcode.csv",
    "ma3route_crashes_manualcode.csv",
}


class RepositoryHygieneTests(unittest.TestCase):
    def test_restricted_data_and_secret_files_are_not_tracked(self) -> None:
        try:
            result = subprocess.run(
                ["git", "ls-files", "-z"],
                cwd=ROOT,
                check=True,
                capture_output=True,
            )
        except (FileNotFoundError, subprocess.CalledProcessError):
            self.skipTest("Git tracking information is unavailable")

        tracked = [
            PurePosixPath(path.decode("utf-8"))
            for path in result.stdout.split(b"\0")
            if path
        ]
        prohibited = []
        for path in tracked:
            parts = tuple(part.casefold() for part in path.parts)
            name = path.name.casefold()
            if (
                parts[:2] in {
                    ("data", "raw"),
                    ("data", "staging"),
                    ("data", "processed"),
                }
                or name in LICENSED_SOURCE_FILES
                or path.as_posix().casefold() == ".streamlit/secrets.toml"
                or name == ".env"
                or (name.startswith(".env.") and name != ".env.example")
                or path.suffix.casefold() in {".pem", ".key"}
                or name in {"credentials.json", "service-account.json"}
            ):
                prohibited.append(path.as_posix())

        self.assertEqual(
            prohibited,
            [],
            "Restricted data or deployment secrets must not be Git-tracked.",
        )

    def test_production_code_has_no_embedded_database_url_credentials(self) -> None:
        credential_url = re.compile(
            r"(?i)postgres(?:ql)?://[^/\s:@]+:[^@\s/]+@"
        )
        violations = []
        for source_file in (ROOT / "src").rglob("*.py"):
            if credential_url.search(source_file.read_text(encoding="utf-8")):
                violations.append(source_file.relative_to(ROOT).as_posix())

        self.assertEqual(
            violations,
            [],
            "Database URL credentials must be provided outside production code.",
        )

    def test_gitignore_excludes_private_data_and_deployment_secrets(self) -> None:
        ignored_paths = {
            line.strip()
            for line in (ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()
            if line.strip() and not line.lstrip().startswith("#")
        }

        self.assertTrue(
            {
                ".env",
                ".streamlit/secrets.toml",
                "data/raw/",
                "data/staging/",
                "data/processed/",
            }.issubset(ignored_paths)
        )

    def test_devcontainer_keeps_streamlit_cors_and_xsrf_protection_enabled(self) -> None:
        config = (ROOT / ".devcontainer" / "devcontainer.json").read_text(
            encoding="utf-8"
        )
        disabled_protection = re.search(
            r"--server\.enable(?:CORS|XsrfProtection)[=\s]+false",
            config,
            flags=re.IGNORECASE,
        )

        self.assertIsNone(
            disabled_protection,
            "The dev container must not disable Streamlit browser protections.",
        )


if __name__ == "__main__":
    unittest.main()
