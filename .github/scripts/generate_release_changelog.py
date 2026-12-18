#!/usr/bin/env python3
"""Generate per-release notes for qvantum-client in the integration's format.

Writes ``docs/releases/<tag>.md`` and updates ``docs/releases/README.md``, and
optionally a GitHub Release body (``--body-out``) with the overview marker block
and a link to the full file. The release job in ``publish-lib.yml`` runs it
after a successful PyPI upload.

GitHub access is isolated in :func:`_gh`; the rendering helpers are pure and
covered by ``tests/test_release_changelog.py``.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import urllib.error
import urllib.request
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_INDEX = REPO_ROOT / "docs" / "releases" / "README.md"

ALL_RELEASES_URL = "https://github.com/{repo}/tree/main/docs/releases"
COMPARE_URL = "https://github.com/{repo}/compare/{base}...{head}"
BLOB_URL = "https://github.com/{repo}/blob/main/docs/releases/{tag}.md"

OVERVIEW_MARKER_START = "<!-- changelog-overview:start -->"
OVERVIEW_MARKER_END = "<!-- changelog-overview:end -->"

NEW_FEATURES = "New features"
BUG_FIXES = "Bug fixes"
INTERNAL_NOTE = "_Internal changes (refactor / tests / CI / docs), not described in detail: {numbers}._"

INDEX_HEADER = """\
# Release notes

One file per release, named after the tag. Each file summarizes every merged PR,
grouped into end-user themes, and is the source of truth for the overview and
link added to the GitHub release body.

| Version | Released | Highlights |
| --- | --- | --- |
"""

_TITLE_PREFIX_CATEGORY = {
    "feat": NEW_FEATURES,
    "feature": NEW_FEATURES,
    "perf": NEW_FEATURES,
    "fix": BUG_FIXES,
}
_TITLE_PREFIX_RE = re.compile(
    r"^(feat|fix|perf|chore|docs|refactor|test|ci)(\([^)]*\))?:\s*", re.IGNORECASE
)
_SUMMARY_RE = re.compile(r"^##+\s*Summary\s*$", re.IGNORECASE | re.MULTILINE)
_NEXT_HEADING_RE = re.compile(r"^##+\s", re.MULTILINE)
_BULLET_RE = re.compile(r"^[-*+]\s+(.*)$")
_INDEX_ROW_RE = re.compile(r"^\|\s*\[(.*?)\]\(.*?\)\s*\|\s*(.*?)\s*\|\s*(.*?)\s*\|")

OPENROUTER_URL = "https://openrouter.ai/api/v1/chat/completions"
POLISH_MODEL = "~openai/gpt-luna-latest"
POLISH_MAX_TOKENS = 4096
POLISH_TIMEOUT = 120
POLISH_PROMPT = (
    "Below is a generated release-notes document for qvantum-client, a Python client "
    "library for Qvantum heat pumps. Rewrite ONLY the overview paragraph (the first "
    'paragraph after the metadata line, starting with "Highlights:") into a short, '
    "friendly, non-technical introduction for users: 2-4 sentences, plain language. "
    "Summarize the main themes of the new features AND of the bug fixes in the "
    "document; keep every fact, do not invent anything and do not drop a major theme. "
    "State plainly what changed; avoid marketing words. Do not mention pull requests, "
    "file names, code or internal terms. Output only the new paragraph, as a single "
    "paragraph."
)
THEME_MODEL = POLISH_MODEL
THEMED_MAX_TOKENS = 8000
THEMED_PROMPT = (
    "Below are the merged pull requests of a release for qvantum-client, a Python "
    "client library for Qvantum heat pumps, each with a short factual summary. Group "
    "them into 1-6 themes for users; merge related features and fixes into the same "
    "theme when they belong together. For each theme return a short user-facing "
    "title, 1-3 plain-language sentences for users (no file names or internal terms), "
    'and the list of PR numbers that belong to it. Use every PR number exactly once. '
    'Do not invent anything and do not drop any PR. Respond with JSON only: '
    '{"themes": [{"title": "...", "body": "...", "prs": [123, 124]}]}'
)
_THEMES_COMMENT_RE = re.compile(r"<!-- changelog-themes: (.*?) -->")


@dataclass(frozen=True)
class PullRequest:
    number: int
    title: str
    body: str
    url: str
    merged_at: str
    labels: tuple[str, ...] = ()
    author: str = ""


# --------------------------------------------------------------------------- #
# GitHub access
# --------------------------------------------------------------------------- #
def _gh(args: list[str]) -> str:
    result = subprocess.run(["gh", *args], capture_output=True, text=True, check=True)
    return result.stdout


def list_releases(repo: str) -> list[dict]:
    out = _gh(
        [
            "release",
            "list",
            "--repo",
            repo,
            "--limit",
            "100",
            "--json",
            "tagName,publishedAt,isPrerelease,isDraft",
        ]
    )
    return json.loads(out)


def release_info(repo: str, tag: str) -> dict | None:
    try:
        out = _gh(
            [
                "release",
                "view",
                tag,
                "--repo",
                repo,
                "--json",
                "tagName,publishedAt,isPrerelease,isDraft",
            ]
        )
    except subprocess.CalledProcessError:
        return None
    return json.loads(out)


def previous_stable_release(
    repo: str, tag: str, before_iso: str | None = None
) -> dict | None:
    candidates = []
    for release in list_releases(repo):
        if release.get("isDraft") or release.get("isPrerelease"):
            continue
        if release.get("tagName") == tag:
            continue
        published = release.get("publishedAt") or ""
        if not published or published.startswith("0001-"):
            continue
        if before_iso and published >= before_iso:
            continue
        candidates.append(release)
    if not candidates:
        return None
    return max(candidates, key=lambda release: release["publishedAt"])


def tag_commit_date(repo: str, tag: str) -> str:
    out = _gh(["api", f"repos/{repo}/commits/{tag}", "--jq", ".commit.committer.date"])
    return out.strip()


def fetch_merged_prs(
    repo: str, since_iso: str | None, until_iso: str | None
) -> list[PullRequest]:
    out = _gh(
        [
            "pr",
            "list",
            "--repo",
            repo,
            "--state",
            "merged",
            "--base",
            "main",
            "--limit",
            "200",
            "--json",
            "number,title,body,labels,mergedAt,url,author",
        ]
    )
    pull_requests = []
    for item in json.loads(out):
        merged_at = item.get("mergedAt") or ""
        if since_iso and merged_at <= since_iso:
            continue
        if until_iso and merged_at > until_iso:
            continue
        pull_requests.append(
            PullRequest(
                number=item["number"],
                title=item["title"],
                body=item.get("body") or "",
                url=item.get("url") or f"https://github.com/{repo}/pull/{item['number']}",
                merged_at=merged_at,
                labels=tuple(label["name"] for label in item.get("labels", [])),
                author=(item.get("author") or {}).get("login", ""),
            )
        )
    pull_requests.sort(key=lambda pull_request: pull_request.number)
    return pull_requests


# --------------------------------------------------------------------------- #
# Rendering helpers (pure)
# --------------------------------------------------------------------------- #
def parse_summary(body: str) -> str | None:
    if not body:
        return None
    match = _SUMMARY_RE.search(body)
    if not match:
        return None
    rest = body[match.end() :]
    next_heading = _NEXT_HEADING_RE.search(rest)
    section = rest[: next_heading.start()] if next_heading else rest
    section = section.strip()
    return section or None


def summary_to_prose(summary: str) -> str:
    paragraph: list[str] = []
    nested: list[str] = []
    last_target: list[str] | None = None

    def _continue(target: list[str], text: str) -> None:
        if target:
            target[-1] = f"{target[-1]} {text}"
        else:
            target.append(text)

    for raw in summary.splitlines():
        line = raw.rstrip()
        if not line.strip():
            continue
        indent = len(line) - len(line.lstrip())
        text = line.strip()
        bullet = _BULLET_RE.match(text)
        if bullet:
            text = bullet.group(1).strip()
            if indent > 0:
                nested.append(text)
                last_target = nested
            else:
                paragraph.append(text)
                last_target = paragraph
            continue
        _continue(last_target if last_target is not None else paragraph, text)

    if not paragraph and nested:
        paragraph, nested = nested, []
    sentences = []
    for item in paragraph:
        item = item.strip()
        if item and item[-1] not in ".!?:;":
            item += "."
        sentences.append(item)
    prose = re.sub(r"\s+", " ", " ".join(sentences)).strip()
    if nested:
        prose += "\n\n" + "\n".join(f"- {item}" for item in nested)
    return prose


def display_title(title: str) -> str:
    return _TITLE_PREFIX_RE.sub("", title, count=1).strip() or title


def category_for(pull_request: PullRequest) -> str | None:
    labels = {label.lower() for label in pull_request.labels}
    if "bug" in labels:
        return BUG_FIXES
    if "enhancement" in labels:
        return NEW_FEATURES
    if "chore" in labels:
        return None
    match = _TITLE_PREFIX_RE.match(pull_request.title)
    prefix = match.group(1).lower() if match else ""
    scope = match.group(2) if match and match.group(2) else ""
    if scope:
        scopes = [part.strip().lower() for part in scope.strip("()").split(",") if part.strip()]
        if scopes and all(part == "ci" for part in scopes):
            return None
    return _TITLE_PREFIX_CATEGORY.get(prefix)


def render_themes(themes: list[dict], pull_requests: list[PullRequest]) -> str:
    by_number = {pull_request.number: pull_request for pull_request in pull_requests}
    parts = []
    for theme in themes:
        parts.extend([f"## {theme['title']}", "", theme["body"], ""])
        links = [
            f"[#{number}]({by_number[number].url})"
            for number in theme["prs"]
            if number in by_number
        ]
        if links:
            parts.extend([f"_Related: {', '.join(links)}_", ""])
    return "\n".join(parts).rstrip()


def render_release(
    *,
    repo: str,
    tag: str,
    previous_tag: str,
    published_at: str | None,
    pull_requests: list[PullRequest],
    overview: str | None,
    themes: list[dict] | None = None,
) -> str:
    features = [pr for pr in pull_requests if category_for(pr) == NEW_FEATURES]
    fixes = [pr for pr in pull_requests if category_for(pr) == BUG_FIXES]
    internal = [pr for pr in pull_requests if category_for(pr) is None]

    date = (published_at or "")[:10] or None
    if date and date.startswith("0001-"):
        date = None
    comparison = COMPARE_URL.format(repo=repo, base=previous_tag, head=tag)
    metadata = (
        f"_Released {date} · [compare {previous_tag}…{tag}]({comparison})"
        f" · [all releases]({ALL_RELEASES_URL.format(repo=repo)})_"
    )

    parts = [f"# {tag}", "", metadata, ""]
    if overview:
        parts.extend([overview, ""])

    if themes:
        parts.extend([render_themes(themes, pull_requests), ""])
    else:
        for heading, items in ((NEW_FEATURES, features), (BUG_FIXES, fixes)):
            if not items:
                continue
            parts.extend([f"## {heading}", ""])
            for pull_request in items:
                parts.extend(
                    [
                        f"### {display_title(pull_request.title)}"
                        f" ([#{pull_request.number}]({pull_request.url}))",
                        "",
                        summary_to_prose(parse_summary(pull_request.body) or pull_request.title),
                        "",
                    ]
                )

    if internal:
        numbers = ", ".join(f"#{pr.number}" for pr in internal)
        parts.extend(["---", "", INTERNAL_NOTE.format(numbers=numbers), ""])

    return "\n".join(parts).rstrip() + "\n"


def render_release_body(
    *,
    repo: str,
    tag: str,
    pull_requests: list[PullRequest],
    overview: str | None,
) -> str:
    """The GitHub Release body: overview marker block, full-notes link, PR lists."""
    features = [pr for pr in pull_requests if category_for(pr) == NEW_FEATURES]
    fixes = [pr for pr in pull_requests if category_for(pr) == BUG_FIXES]
    parts = ["# What's Changed", ""]
    if overview:
        parts.extend([OVERVIEW_MARKER_START, overview, OVERVIEW_MARKER_END, ""])
    link = BLOB_URL.format(repo=repo, tag=tag)
    parts.extend([f"📄 **Full release notes:** [docs/releases/{tag}.md]({link})", ""])
    for heading, items in ((NEW_FEATURES, features), (BUG_FIXES, fixes)):
        if not items:
            continue
        parts.extend([f"## {heading}", ""])
        for pull_request in items:
            author = f" @{pull_request.author}" if pull_request.author else ""
            parts.append(f"- #{pull_request.number} {pull_request.title}{author}")
        parts.append("")
    return "\n".join(parts).rstrip() + "\n"


def generated_overview(features: list[PullRequest]) -> str:
    if not features:
        return "Maintenance release."
    titles = [display_title(pr.title) for pr in features[:3]]
    text = "Highlights: " + ", ".join(titles) + "."
    if len(features) > 3:
        text += f" Plus {len(features) - 3} more."
    return text


def highlights_for(pull_requests: list[PullRequest]) -> str:
    for category in (NEW_FEATURES, BUG_FIXES):
        for pull_request in pull_requests:
            if category_for(pull_request) == category:
                return display_title(pull_request.title)
    return "Maintenance"


def parse_themes(raw: str | None) -> list[dict] | None:
    if not raw:
        return None
    start = raw.find("{")
    end = raw.rfind("}")
    if start == -1 or end <= start:
        return None
    try:
        data = json.loads(raw[start : end + 1])
    except ValueError:
        return None
    raw_themes = data.get("themes")
    if not isinstance(raw_themes, list):
        return None
    themes = []
    for theme in raw_themes:
        if not isinstance(theme, dict):
            continue
        title = str(theme.get("title") or "").strip()
        body = str(theme.get("body") or "").strip()
        numbers = theme.get("prs")
        if not title or not body or not isinstance(numbers, list):
            continue
        parsed = []
        for number in numbers:
            try:
                parsed.append(int(number))
            except (TypeError, ValueError):
                continue
        if parsed:
            themes.append({"title": title, "body": body, "prs": parsed})
    return themes or None


def complete_themes(themes: list[dict], pull_requests: list[PullRequest]) -> list[dict]:
    known = {pull_request.number for pull_request in pull_requests}
    seen: set[int] = set()
    result = []
    for theme in themes:
        numbers = []
        for number in theme["prs"]:
            if number in known and number not in seen and number not in numbers:
                numbers.append(number)
        seen.update(numbers)
        if numbers:
            result.append({"title": theme["title"], "body": theme["body"], "prs": numbers})
    missing = sorted(known - seen)
    if missing:
        result.append(
            {
                "title": "More changes",
                "body": "Other fixes and improvements in this release.",
                "prs": missing,
            }
        )
    return result


def themes_cover(themes: list[dict], pull_requests: list[PullRequest]) -> bool:
    known = {pull_request.number for pull_request in pull_requests}
    covered = {
        int(number)
        for theme in themes
        for number in theme.get("prs", [])
        if str(number).lstrip("-").isdigit()
    }
    return known <= covered


def _pull_requests_digest(pull_requests: list[PullRequest]) -> str:
    blocks = []
    for pull_request in pull_requests:
        category = category_for(pull_request) or "internal"
        prose = summary_to_prose(parse_summary(pull_request.body) or pull_request.title)
        blocks.append(
            f"#{pull_request.number} [{category}] {display_title(pull_request.title)}\n{prose}"
        )
    return "\n\n".join(blocks)


def _openrouter_chat(
    model: str, prompt: str, content: str, *, max_tokens: int, timeout: int
) -> dict | None:
    api_key = os.environ.get("OPENROUTER_API_KEY")
    if not api_key:
        return None
    payload = {
        "model": model,
        "messages": [{"role": "user", "content": f"{prompt}\n\n---\n\n{content}"}],
        "max_tokens": max_tokens,
        "temperature": 0.4,
    }
    request = urllib.request.Request(
        OPENROUTER_URL,
        data=json.dumps(payload).encode(),
        headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return json.load(response)
    except (urllib.error.URLError, OSError, ValueError) as error:
        print(f"OpenRouter call skipped: {error}", file=sys.stderr)
        return None


def _first_choice(data: dict | None, label: str) -> str | None:
    if data is None:
        return None
    try:
        choice = data["choices"][0]
        content = choice["message"]["content"]
    except (KeyError, IndexError, TypeError) as error:
        print(f"{label} skipped: {error}", file=sys.stderr)
        return None
    if choice.get("finish_reason") == "length":
        print(f"{label} skipped: response truncated", file=sys.stderr)
        return None
    return (content or "").strip() or None


def polish_overview(
    text: str, *, context: str | None = None, model: str = POLISH_MODEL, timeout: int = POLISH_TIMEOUT
) -> str | None:
    data = _openrouter_chat(
        model, POLISH_PROMPT, context or text, max_tokens=POLISH_MAX_TOKENS, timeout=timeout
    )
    return _first_choice(data, "Overview polish")


def generate_themes(
    pull_requests: list[PullRequest], *, model: str = THEME_MODEL, timeout: int = POLISH_TIMEOUT
) -> list[dict] | None:
    data = _openrouter_chat(
        model,
        THEMED_PROMPT,
        _pull_requests_digest(pull_requests),
        max_tokens=THEMED_MAX_TOKENS,
        timeout=timeout,
    )
    themes = parse_themes(_first_choice(data, "Theme grouping"))
    if not themes:
        print("Theme grouping skipped: no valid themes", file=sys.stderr)
        return None
    return complete_themes(themes, pull_requests)


def existing_overview(path: Path) -> str | None:
    path = Path(path)
    if not path.exists():
        return None
    collected: list[str] = []
    started = False
    for line in path.read_text(encoding="utf-8").splitlines():
        if not started:
            if line.startswith("_Released"):
                started = True
            continue
        if line.startswith("> [") or line.startswith("## ") or line.startswith("---"):
            break
        collected.append(line)
    return "\n".join(collected).strip() or None


def existing_themes(path: Path) -> list[dict] | None:
    path = Path(path)
    if not path.exists():
        return None
    match = _THEMES_COMMENT_RE.search(path.read_text(encoding="utf-8"))
    if not match:
        return None
    try:
        data = json.loads(match.group(1))
    except ValueError:
        return None
    themes = data.get("themes")
    return themes if isinstance(themes, list) else None


def _read_index_rows(index_path: Path) -> list[tuple[str, str, str]]:
    index_path = Path(index_path)
    if not index_path.exists():
        return []
    rows = []
    for line in index_path.read_text(encoding="utf-8").splitlines():
        match = _INDEX_ROW_RE.match(line)
        if match:
            rows.append((match.group(1), match.group(2), match.group(3)))
    return rows


def _version_key(tag: str) -> tuple[int, ...]:
    key = []
    for piece in re.findall(r"\d+", tag):
        key.append(int(piece))
    return tuple(key)


def write_index(index_path: Path, tag: str, released: str, highlights: str) -> None:
    rows = [row for row in _read_index_rows(index_path) if row[0] != tag]
    rows.append((tag, released, highlights))
    rows.sort(key=lambda row: (row[1], _version_key(row[0])), reverse=True)
    lines = [INDEX_HEADER.rstrip("\n")]
    lines.extend(f"| [{row[0]}]({row[0]}.md) | {row[1]} | {row[2]} |" for row in rows)
    index_path.parent.mkdir(parents=True, exist_ok=True)
    index_path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--repo", default=os.environ.get("GITHUB_REPOSITORY", "perosb/qvantum-client"))
    parser.add_argument("--tag", required=True, help="Release tag (vX.Y.Z).")
    parser.add_argument("--previous-tag", help="Override the previous stable tag.")
    parser.add_argument("--out", help="Output file (default docs/releases/<tag>.md).")
    parser.add_argument("--index", default=str(DEFAULT_INDEX))
    parser.add_argument("--body-out", help="Write the GitHub Release body markdown here.")
    parser.add_argument("--date", help="Override the released timestamp (ISO).")
    parser.add_argument("--polish", action="store_true")
    parser.add_argument("--repolish", action="store_true")
    parser.add_argument("--themed", action="store_true")
    parser.add_argument("--retheme", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)

    repo = args.repo
    tag = args.tag
    out = Path(args.out) if args.out else REPO_ROOT / "docs" / "releases" / f"{tag}.md"

    info = release_info(repo, tag)
    published_at = args.date or (info or {}).get("publishedAt") or datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    if published_at.startswith("0001-"):
        published_at = None

    if args.previous_tag:
        previous_tag = args.previous_tag
        since_iso = None
    else:
        previous = previous_stable_release(repo, tag, before_iso=published_at)
        previous_tag = previous["tagName"] if previous else tag
        since_iso = None
        if previous:
            # Anchor the window to the previous tag's commit, not its release
            # publication time: a delayed approval would leave a silent gap of
            # PRs excluded from both releases.
            try:
                since_iso = tag_commit_date(repo, previous_tag)
            except (OSError, subprocess.CalledProcessError):
                since_iso = previous.get("publishedAt")
    try:
        until_iso = tag_commit_date(repo, tag)
    except (OSError, subprocess.CalledProcessError):
        until_iso = published_at
    pull_requests = fetch_merged_prs(repo, since_iso, until_iso)
    if not pull_requests:
        print(f"No merged PRs between {previous_tag} and {tag}; writing a minimal note.")

    features = [pr for pr in pull_requests if category_for(pr) == NEW_FEATURES]
    overview = None if args.repolish else existing_overview(out)
    if overview is None:
        overview = generated_overview(features)
        if args.polish or args.repolish:
            preview = render_release(
                repo=repo,
                tag=tag,
                previous_tag=previous_tag,
                published_at=published_at,
                pull_requests=pull_requests,
                overview=overview,
            )
            overview = polish_overview(overview, context=preview) or overview

    external = [pr for pr in pull_requests if category_for(pr) is not None]
    themes = None
    if (args.themed or args.retheme) and external:
        if not args.retheme:
            stored = existing_themes(out)
            if stored and themes_cover(stored, external):
                themes = stored
        if themes is None:
            themes = generate_themes(external)

    content = render_release(
        repo=repo,
        tag=tag,
        previous_tag=previous_tag,
        published_at=published_at,
        pull_requests=pull_requests,
        overview=overview,
        themes=themes,
    )
    if themes is not None:
        content = (
            content.rstrip()
            + "\n\n<!-- changelog-themes: "
            + json.dumps({"themes": themes}, ensure_ascii=False, separators=(",", ":"))
            + " -->\n"
        )
    body = render_release_body(
        repo=repo, tag=tag, pull_requests=pull_requests, overview=overview
    )

    if args.dry_run:
        print(content)
        if args.body_out:
            print("--- release body ---")
            print(body)
        return 0

    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(content, encoding="utf-8")
    released_date = (published_at or "")[:10]
    highlights = themes[0]["title"] if themes else highlights_for(pull_requests)
    write_index(Path(args.index), tag, released_date, highlights)
    if args.body_out:
        Path(args.body_out).write_text(body, encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
