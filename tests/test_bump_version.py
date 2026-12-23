"""Unit tests for the release version bump helper loaded by path."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

SCRIPT = (
    Path(__file__).resolve().parent.parent
    / ".github"
    / "scripts"
    / "bump_version.py"
)


def _load_module():
    spec = importlib.util.spec_from_file_location("bump_version", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture()
def bump():
    return _load_module()


SOURCE = '''"""Module."""

__version__ = "0.1.3"

__all__ = ["__version__"]
'''


def test_parse_version_orders_numeric_segments(bump):
    assert bump.parse_version("0.1.3") == (0, 1, 3)
    assert bump.parse_version("0.10.0") > bump.parse_version("0.9.9")
    with pytest.raises(ValueError, match="not a numeric version"):
        bump.parse_version("0.2.0-rc1")


def test_read_version_requires_exactly_one_assignment(bump):
    assert bump.read_version(SOURCE) == "0.1.3"
    with pytest.raises(ValueError, match="exactly one"):
        bump.read_version('"""No version."""\n')
    with pytest.raises(ValueError, match="exactly one"):
        bump.read_version('__version__ = "0.1.0"\n__version__ = "0.1.1"\n')


def test_bump_version_replaces_only_the_version_line(bump):
    updated = bump.bump_version(SOURCE, "0.2.0")
    assert updated == SOURCE.replace('__version__ = "0.1.3"', '__version__ = "0.2.0"')
    assert bump.read_version(updated) == "0.2.0"


@pytest.mark.parametrize(
    "subject",
    [
        "feat: add thing (#1)",
        "feat(cloud): add thing (#2)",
        "feat!: drop old API (#3)",
        "  feat(modbus)!: drop old API (#4)",
    ],
)
def test_next_version_bumps_minor_for_a_feat_title(bump, subject):
    assert bump.next_version("0.1.3", ["fix: other (#0)", subject]) == "0.2.0"


def test_next_version_bumps_patch_without_a_feat_title(bump):
    subjects = [
        "fix(cloud): classify 401 (#18)",
        "docs: refresh README (#12)",
        "chore(ci): update review pi (#11)",
        "feature: not a conventional feat",
        "fix: mention feat: in the body",
        "refactor: feat: nested after type",
        "feat(ci): tooling only, chore per pr-labels.yml (#606)",
        "feat(ci)!: tooling only with breaking mark (#607)",
        "feat(ci, ci): ci scope list only (#608)",
    ]
    assert bump.next_version("0.1.3", subjects) == "0.1.4"
    assert bump.next_version("0.1.3", []) == "0.1.4"


def test_cli_next_reads_subjects_from_stdin(bump, monkeypatch, capsys):
    monkeypatch.setattr("sys.stdin", __import__("io").StringIO("chore: x\nfeat: y\n"))
    assert bump.main(["next", "0.1.3"]) == 0
    assert capsys.readouterr().out.strip() == "0.2.0"


@pytest.mark.parametrize("target", ["0.1.3", "0.1.2", "0.0.9"])
def test_bump_version_refuses_non_increasing_targets(bump, target):
    with pytest.raises(ValueError, match="target must be greater"):
        bump.bump_version(SOURCE, target)


def test_cli_read_and_bump_in_place(bump, tmp_path, capsys):
    path = tmp_path / "__init__.py"
    path.write_text(SOURCE)

    assert bump.main(["read", str(path)]) == 0
    assert capsys.readouterr().out.strip() == "0.1.3"

    assert bump.main(["bump", str(path), "0.2.0"]) == 0
    assert bump.read_version(path.read_text()) == "0.2.0"

    assert bump.main(["bump", str(path), "0.1.3"]) == 1
    assert "target must be greater" in capsys.readouterr().err
