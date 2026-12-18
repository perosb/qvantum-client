"""Unit tests for the release-notes generator.

The script is CI tooling loaded by path; GitHub/OpenRouter calls are
monkeypatched and the rendering helpers are pure.
"""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import pytest

SCRIPT = (
    Path(__file__).resolve().parent.parent
    / ".github"
    / "scripts"
    / "generate_release_changelog.py"
)


def _load_module():
    spec = importlib.util.spec_from_file_location("generate_release_changelog", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture()
def changelog():
    return _load_module()


def _pr(module, number=1, title="feat: Add thing", labels=("enhancement",), body="## Summary\n- Adds a thing.\n", author="perosb"):
    return module.PullRequest(
        number=number,
        title=title,
        body=body,
        url=f"https://github.com/perosb/qvantum-client/pull/{number}",
        merged_at="2026-12-18T10:00:00Z",
        labels=labels,
        author=author,
    )


def test_parse_summary_and_summary_to_prose_keep_nested_bullets(changelog):
    body = "## Summary\n- First item\n  - detail\n\n## Test plan\n- [x] done\n"
    summary = changelog.parse_summary(body)
    assert summary.startswith("- First item")
    prose = changelog.summary_to_prose(summary)
    assert prose.startswith("First item.")
    assert prose.endswith("- detail")


def test_category_for_prefers_labels_then_title_prefix(changelog):
    assert changelog.category_for(_pr(changelog, labels=("bug",))) == "Bug fixes"
    assert changelog.category_for(_pr(changelog, labels=("enhancement",))) == "New features"
    assert changelog.category_for(_pr(changelog, title="fix: crash", labels=())) == "Bug fixes"
    assert changelog.category_for(_pr(changelog, title="chore: tidy", labels=())) is None


def test_render_release_matches_the_integration_format(changelog):
    prs = [
        _pr(changelog, 1, title="feat: Add thing", body="## Summary\n- Adds a thing.\n"),
        _pr(changelog, 2, title="fix: Stop crash", labels=("bug",), body="## Summary\n- Stops the crash.\n"),
        _pr(changelog, 3, title="chore: tidy", labels=(), body="## Summary\n- Internal tidy.\n"),
    ]
    doc = changelog.render_release(
        repo="perosb/qvantum-client",
        tag="v0.1.3",
        previous_tag="lib-v0.1.2",
        published_at="2026-12-18T12:00:00Z",
        pull_requests=prs,
        overview="Highlights: Add thing.",
    )
    assert doc.startswith("# v0.1.3\n")
    assert "_Released 2026-12-18 · [compare lib-v0.1.2…v0.1.3]" in doc
    assert "Highlights: Add thing." in doc
    assert "## New features" in doc and "### Add thing ([#1]" in doc
    assert "## Bug fixes" in doc and "### Stop crash ([#2]" in doc
    assert "_Internal changes (refactor / tests / CI / docs), not described in detail: #3._" in doc


def test_render_release_with_themes_links_related_prs(changelog):
    prs = [_pr(changelog, 4, title="feat: Something")]
    doc = changelog.render_release(
        repo="perosb/qvantum-client",
        tag="v0.1.3",
        previous_tag="v0.1.2",
        published_at="2026-12-18T12:00:00Z",
        pull_requests=prs,
        overview="Highlights: Something.",
        themes=[{"title": "Cool headline", "body": "Plain words.", "prs": [4]}],
    )
    assert "## Cool headline" in doc
    assert "_Related: [#4](https://github.com/perosb/qvantum-client/pull/4)_" in doc
    assert "## New features" not in doc


def test_render_release_body_has_markers_link_and_categories(changelog):
    prs = [
        _pr(changelog, 1, title="feat: Add thing"),
        _pr(changelog, 2, title="fix: Stop crash", labels=("bug",)),
    ]
    body = changelog.render_release_body(
        repo="perosb/qvantum-client", tag="v0.1.3", pull_requests=prs, overview="Highlights: X."
    )
    assert body.startswith("# What's Changed\n")
    assert "<!-- changelog-overview:start -->\nHighlights: X.\n<!-- changelog-overview:end -->" in body
    assert "Full release notes:** [docs/releases/v0.1.3.md]" in body
    assert "## New features\n\n- #1 feat: Add thing @perosb" in body
    assert "## Bug fixes\n\n- #2 fix: Stop crash @perosb" in body


def test_themes_parsing_and_completion(changelog):
    prs = [_pr(changelog, 1), _pr(changelog, 2), _pr(changelog, 3)]
    raw = json.dumps({"themes": [{"title": "T", "body": "B", "prs": [1, 99, 1]}]})
    themes = changelog.parse_themes(raw)
    assert themes == [{"title": "T", "body": "B", "prs": [1, 99, 1]}]
    completed = changelog.complete_themes(themes, prs)
    assert completed[0]["prs"] == [1]
    assert completed[1]["title"] == "More changes"
    assert completed[1]["prs"] == [2, 3]
    assert changelog.themes_cover(completed, prs)
    assert changelog.parse_themes("not json") is None


def test_generated_overview_and_highlights(changelog):
    features = [_pr(changelog, i, title=f"feat: Feature {i}") for i in range(1, 5)]
    assert changelog.generated_overview(features) == (
        "Highlights: Feature 1, Feature 2, Feature 3. Plus 1 more."
    )
    assert changelog.generated_overview([]) == "Maintenance release."
    assert changelog.highlights_for(features) == "Feature 1"
    assert changelog.highlights_for([]) == "Maintenance"


def test_write_index_sorts_newest_first_and_links_files(changelog, tmp_path):
    index = tmp_path / "README.md"
    changelog.write_index(index, "v0.1.3", "2026-12-18", "Add thing")
    changelog.write_index(index, "v0.1.4", "2026-12-19", "Next thing")
    changelog.write_index(index, "v0.1.3", "2026-12-18", "Updated thing")
    rows = changelog._read_index_rows(index)
    assert rows[0] == ("v0.1.4", "2026-12-19", "Next thing")
    assert rows[1] == ("v0.1.3", "2026-12-18", "Updated thing")
    assert "| [v0.1.4](v0.1.4.md) |" in index.read_text()


def test_fetch_merged_prs_filters_by_window_and_keeps_author(changelog, monkeypatch):
    payload = [
        {
            "number": 2,
            "title": "fix: Two",
            "body": "",
            "labels": [{"name": "bug"}],
            "mergedAt": "2026-12-18T10:00:00Z",
            "url": "u2",
            "author": {"login": "perosb"},
        },
        {
            "number": 1,
            "title": "feat: Old",
            "body": "",
            "labels": [],
            "mergedAt": "2026-12-17T10:00:00Z",
            "url": "u1",
            "author": {"login": "perosb"},
        },
        {
            "number": 3,
            "title": "feat: Future",
            "body": "",
            "labels": [],
            "mergedAt": "2026-12-19T10:00:00Z",
            "url": "u3",
            "author": {"login": "perosb"},
        },
    ]
    monkeypatch.setattr(changelog, "_gh", lambda args: json.dumps(payload))
    prs = changelog.fetch_merged_prs("repo", "2026-12-17T12:00:00Z", "2026-12-18T12:00:00Z")
    assert [pr.number for pr in prs] == [2]
    assert prs[0].author == "perosb"
    assert prs[0].labels == ("bug",)


def test_main_dry_run_renders_without_writing(changelog, monkeypatch, capsys):
    monkeypatch.setattr(changelog, "release_info", lambda repo, tag: None)
    monkeypatch.setattr(
        changelog,
        "previous_stable_release",
        lambda repo, tag, before_iso=None: {"tagName": "v0.1.2", "publishedAt": "2026-12-18T00:00:00Z"},
    )
    monkeypatch.setattr(changelog, "tag_commit_date", lambda repo, tag: "2026-12-19T00:00:00Z")
    monkeypatch.setattr(
        changelog,
        "fetch_merged_prs",
        lambda repo, since_iso, until_iso: [_pr(changelog, 5, title="feat: New thing")],
    )
    assert (
        changelog.main(
            ["--tag", "v0.1.3", "--date", "2026-12-19T12:00:00Z", "--dry-run"]
        )
        == 0
    )
    out = capsys.readouterr().out
    assert "# v0.1.3" in out
    assert "## New features" in out
    assert "New thing" in out


def test_chore_label_and_ci_scope_never_reach_release_sections(changelog):
    # pr-labels maps a ci scope to chore; the generator must respect that even
    # when the title starts with feat(ci): or fix(ci):.
    assert changelog.category_for(_pr(changelog, title="feat(ci): tooling", labels=("chore",))) is None
    assert changelog.category_for(_pr(changelog, title="fix(ci): tooling", labels=("chore",))) is None
    # Without the label fallback, a ci-only scope is still internal.
    assert changelog.category_for(_pr(changelog, title="feat(ci): tooling", labels=())) is None
    assert changelog.category_for(_pr(changelog, title="fix(ci): tooling", labels=())) is None
    # A mixed scope touches the product and keeps its type.
    assert changelog.category_for(_pr(changelog, title="feat(ci,modbus): thing", labels=())) == "New features"
