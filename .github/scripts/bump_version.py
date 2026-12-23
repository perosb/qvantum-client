"""Read, derive and bump ``__version__`` in the package source.

Used by ``publish-lib.yml``. When a release is published with the Release
Drafter placeholder tag ``next``, the next version is derived from the merged
PR titles since the previous ``v*`` tag: any ``feat:`` PR bumps minor, anything
else bumps patch (the 0.x policy). An explicit ``v<version>`` tag overrides the
derivation. The selected version is written into the single ``__version__``
assignment before the workflow commits the bump and retargets the tag. Pure
standard-library code so the test suite can import it by path.
"""

from __future__ import annotations

import argparse
import re
import sys
from collections.abc import Iterable
from pathlib import Path

ASSIGNMENT = re.compile(r'^__version__ = "([^"]*)"$', re.MULTILINE)
FEAT_SUBJECT = re.compile(r"^feat(?:\(([^)]*)\))?!?:", re.IGNORECASE)


def parse_version(text: str) -> tuple[int, ...]:
    """Parse a dot-separated numeric version; reject anything else."""
    if not re.fullmatch(r"\d+(?:\.\d+)*", text):
        raise ValueError(f"not a numeric version: {text!r}")
    return tuple(int(part) for part in text.split("."))


def read_version(source: str) -> str:
    """Return the one ``__version__`` literal in ``source``."""
    matches = ASSIGNMENT.findall(source)
    if len(matches) != 1:
        raise ValueError(f"expected exactly one __version__ assignment, found {len(matches)}")
    return matches[0]


def is_feature_subject(subject: str) -> bool:
    """Whether a PR title counts as a feature for the bump level.

    Mirrors ``pr-labels.yml``: a ``ci``-only scope is tooling, not product, so
    ``feat(ci): ...`` is a chore; a mixed scope that also names a product area
    (``feat(ci,modbus): ...``) keeps its type.
    """
    match = FEAT_SUBJECT.match(subject.strip())
    if not match:
        return False
    scopes = [
        scope.strip().lower()
        for scope in (match.group(1) or "").split(",")
        if scope.strip()
    ]
    return not (scopes and all(scope == "ci" for scope in scopes))


def next_version(current: str, subjects: Iterable[str]) -> str:
    """Derive the next 0.x version from merged PR subjects since the last tag."""
    parts = list(parse_version(current))
    if len(parts) == 2:
        parts.append(0)
    if len(parts) != 3:
        raise ValueError(f"expected major.minor or major.minor.patch, got {current!r}")
    if any(is_feature_subject(subject) for subject in subjects):
        return f"{parts[0]}.{parts[1] + 1}.0"
    return f"{parts[0]}.{parts[1]}.{parts[2] + 1}"


def bump_version(source: str, target: str) -> str:
    """Return ``source`` with ``__version__`` raised to ``target``."""
    current = read_version(source)
    if parse_version(target) <= parse_version(current):
        raise ValueError(f"refusing to bump {current} to {target}: target must be greater")
    return ASSIGNMENT.sub(f'__version__ = "{target}"', source, count=1)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="command", required=True)

    read = subparsers.add_parser("read", help="print the current version")
    read.add_argument("path", type=Path)

    next_parser = subparsers.add_parser(
        "next", help="derive the next version from PR subjects on stdin"
    )
    next_parser.add_argument("current")

    bump = subparsers.add_parser("bump", help="raise the version in place")
    bump.add_argument("path", type=Path)
    bump.add_argument("target")

    args = parser.parse_args(argv)
    try:
        if args.command == "read":
            print(read_version(args.path.read_text()))
            return 0
        if args.command == "next":
            print(next_version(args.current, sys.stdin.read().splitlines()))
            return 0
        source = args.path.read_text()
        updated = bump_version(source, args.target)
        args.path.write_text(updated)
        print(f"bumped __version__ {read_version(source)} -> {args.target}")
        return 0
    except ValueError as error:
        print(f"::error::{error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
