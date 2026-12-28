"""Tests for the scripts around releasing.

`next_version.py` says which version to publish next, and the increment logic is
the kind that breaks quietly — a lexical comparison would put `2026.8.10` before
`2026.8.2` and reuse a tag.

`stamp_version.py` writes that version into the manifest at release time. The
repository carries a `0000.0.0` placeholder, because `hacs.json` sets
`zip_release` and HACS installs the zip the workflow attaches rather than the
source tree. A stamp that silently did nothing would ship that placeholder to
everyone.

`friendly_notes.py` has Claude rewrite the drafted notes. The request itself is
not tested here, only what goes into it and what is built from the answer.
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

SCRIPTS = Path(__file__).parent.parent / "scripts"
sys.path.insert(0, str(SCRIPTS))

import friendly_notes  # noqa: E402
import stamp_version  # noqa: E402
from next_version import next_version  # noqa: E402

CALVER = re.compile(r"^\d{4}\.(1[0-2]|[1-9])\.(0|[1-9]\d*)$")


@pytest.mark.parametrize(
    ("year", "month", "tags", "expected"),
    [
        # The first release of a month starts at 0, and N resets each month.
        (2027, 1, [], "2027.1.0"),
        (2026, 9, ["v2026.8.0", "v2026.8.2"], "2026.9.0"),
        (2026, 8, ["v2026.8.0", "v2026.8.1", "v2026.8.2"], "2026.8.3"),
        # Numeric, not lexical: "2026.8.10" > "2026.8.2".
        (2026, 8, ["v2026.8.2", "v2026.8.10"], "2026.8.11"),
        # Gaps do not renumber; the highest wins.
        (2026, 8, ["v2026.8.5"], "2026.8.6"),
        # A padded month is not the format we write, so it does not count.
        (2026, 8, ["v2026.08.1"], "2026.8.0"),
        # Neither does anything else in the tag namespace.
        (2026, 8, ["v1.2.3", "not-a-tag", "v2026.8"], "2026.8.0"),
    ],
)
def test_next_version(year: int, month: int, tags: list[str], expected: str) -> None:
    """The next point release for a month, from the tags already published."""
    assert next_version(year, month, tags) == expected


def test_next_version_runs_end_to_end() -> None:
    """The script itself works, whatever tags happen to be present.

    It deliberately does not assert a particular answer from the repository's
    own tags: CI checks out shallow, so there are none, and the script rightly
    says `2026.8.0`. The release workflow uses `fetch-depth: 0` for that reason,
    and refuses to reuse an existing tag if it ever gets it wrong.
    """
    result = subprocess.run(
        [
            sys.executable,
            str(SCRIPTS / "next_version.py"),
            "--date",
            "2026-08-20",
            "--tags",
            "v2026.8.0,v2026.8.2",
        ],
        capture_output=True,
        text=True,
        check=True,
    )

    assert result.stdout.strip() == "2026.8.3"


def test_next_version_reads_git_when_no_tags_are_given() -> None:
    """Without `--tags` it asks git, which must at least not blow up."""
    result = subprocess.run(
        [sys.executable, str(SCRIPTS / "next_version.py"), "--date", "2026-08-20"],
        capture_output=True,
        text=True,
        check=True,
    )

    assert CALVER.match(result.stdout.strip())


def test_next_version_reads_this_repository_wherever_it_is_run(tmp_path: Path) -> None:
    """The tags come from the script's own repository, not the working directory.

    Run from a sibling checkout it used to answer `2026.8.0`, because no tag
    there matches `vYYYY.M.N` — a number that looks like a fresh month and would
    be published over a tag that already exists.
    """
    from_repo = subprocess.run(
        [sys.executable, str(SCRIPTS / "next_version.py"), "--date", "2026-08-20"],
        capture_output=True,
        text=True,
        check=True,
        cwd=SCRIPTS.parent,
    )
    from_elsewhere = subprocess.run(
        [sys.executable, str(SCRIPTS / "next_version.py"), "--date", "2026-08-20"],
        capture_output=True,
        text=True,
        check=True,
        cwd=tmp_path,
    )

    assert from_elsewhere.stdout == from_repo.stdout


def _manifest(tmp_path: Path, version: str) -> Path:
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps({"domain": "skylight", "version": version}) + "\n")
    return manifest


def test_stamp_version_replaces_the_placeholder(tmp_path: Path) -> None:
    """The released version reaches the manifest that gets zipped."""
    manifest = _manifest(tmp_path, stamp_version.PLACEHOLDER)

    stamp_version.stamp(manifest, "2026.9.0")

    assert json.loads(manifest.read_text())["version"] == "2026.9.0"


def test_stamp_version_keeps_the_rest_of_the_manifest(tmp_path: Path) -> None:
    """hassfest validates every other key, so none of them may be disturbed."""
    manifest = _manifest(tmp_path, stamp_version.PLACEHOLDER)

    stamp_version.stamp(manifest, "2026.9.0")

    assert json.loads(manifest.read_text())["domain"] == "skylight"


def test_stamp_version_refuses_a_stamped_manifest(tmp_path: Path) -> None:
    """Running twice means the checkout is not what this expects."""
    manifest = _manifest(tmp_path, "2026.8.4")

    with pytest.raises(SystemExit, match=r"expected the 0000\.0\.0 placeholder"):
        stamp_version.stamp(manifest, "2026.9.0")


@pytest.mark.parametrize("version", ["1.2.3", "v2026.9.0", "2026.13.0", "2026.9", "", "latest"])
def test_stamp_version_rejects_a_non_calver(tmp_path: Path, version: str) -> None:
    """A tag of the wrong shape would be shipped verbatim to everyone."""
    manifest = _manifest(tmp_path, stamp_version.PLACEHOLDER)

    with pytest.raises(SystemExit, match=r"not a YYYY\.M\.N version"):
        stamp_version.stamp(manifest, version)

    # Nothing is written on the way to refusing.
    assert json.loads(manifest.read_text())["version"] == stamp_version.PLACEHOLDER


def test_the_repository_carries_the_placeholder() -> None:
    """The whole scheme rests on this, and a stray edit would break it quietly."""
    manifest = Path(__file__).parent.parent / "custom_components" / "skylight" / "manifest.json"

    assert json.loads(manifest.read_text())["version"] == stamp_version.PLACEHOLDER


RAW_NOTES = """\
* feat: add a thing (#92) @someone
* chore(deps): bump another (#97) @dependabot

**Full Changelog**: https://github.com/dknowles2/ha-skylight/compare/v2026.8.14...v2026.12.0
"""


def test_friendly_notes_finds_each_pull_request_once() -> None:
    """In the drafted order, without asking about the same one twice."""
    assert friendly_notes.pull_request_numbers(RAW_NOTES + "* revert (#92)") == [92, 97]
    assert friendly_notes.pull_request_numbers("* No changes") == []


def test_friendly_notes_keeps_the_original_list_and_link() -> None:
    """The rewrite adds to the drafted notes; credits and the link survive it."""
    body = friendly_notes.assemble("## New\n\n- **A thing.** (#92)\n", RAW_NOTES)

    assert body.startswith("## New\n")
    details = body[body.index("<details>") : body.index("</details>")]
    assert "(#92) @someone" in details
    assert "(#97) @dependabot" in details
    assert body.endswith("\n\n" + RAW_NOTES.splitlines()[-1] + "\n")


@pytest.mark.parametrize(("is_bot", "description"), [(True, ""), (False, "Why and what.")])
def test_friendly_notes_drops_bot_descriptions(
    monkeypatch: pytest.MonkeyPatch, is_bot: bool, description: str
) -> None:
    """Dependabot's are other projects' changelogs, and enormous."""
    pull = {"number": 97, "title": "t", "body": "Why and what.", "author": {"is_bot": is_bot}}
    monkeypatch.setattr(
        friendly_notes.subprocess,
        "run",
        lambda *args, **_: subprocess.CompletedProcess(args, 0, stdout=json.dumps(pull)),
    )

    assert friendly_notes.fetch_pull_request(97)["description"] == description


def test_friendly_notes_does_not_ask_about_an_empty_list(monkeypatch: pytest.MonkeyPatch) -> None:
    """The daily run often has nothing merged, and should cost nothing."""
    monkeypatch.setattr(friendly_notes, "ask_claude", lambda _: pytest.fail("asked Claude"))

    assert friendly_notes.write_notes("* No changes", "") == "* No changes"


def test_friendly_notes_are_kept_while_the_list_is_unchanged() -> None:
    """The daily run should not reword the notes, or undo edits, for nothing."""
    draft = friendly_notes.assemble("Edited by hand.", RAW_NOTES)

    # The version in the link rolls over on the 1st; the changes are the same.
    rolled_over = RAW_NOTES.replace("v2026.12.0", "v2027.1.0")
    assert friendly_notes.still_current(draft, rolled_over) == "Edited by hand."

    # Something new merged, the last rewrite failed, or there was no draft.
    assert friendly_notes.still_current(draft, "* fix: more (#99)\n" + RAW_NOTES) is None
    assert friendly_notes.still_current(RAW_NOTES, RAW_NOTES) is None
    assert friendly_notes.still_current("", RAW_NOTES) is None


@pytest.mark.parametrize(
    ("returncode", "stdout"),
    [
        (1, ""),
        (0, "not json"),
        (0, '{"is_error": true, "result": "Credit balance is too low"}'),
        (0, '{"is_error": false, "result": ""}'),
    ],
)
def test_friendly_notes_never_publishes_a_failure(
    monkeypatch: pytest.MonkeyPatch, returncode: int, stdout: str
) -> None:
    """An error message must not end up as the release notes."""
    monkeypatch.setattr(
        friendly_notes.subprocess,
        "run",
        lambda *args, **_: subprocess.CompletedProcess(args, returncode, stdout, "stderr"),
    )

    with pytest.raises(friendly_notes.NotesError, match="Claude"):
        friendly_notes.ask_claude([])


class _GitHub:
    """Stands in for `gh`: the releases there are, and what was saved."""

    def __init__(self, *releases: dict[str, Any]) -> None:
        self.releases = list(releases)
        self.saved: list[tuple[str, str, dict[str, Any]]] = []

    def run(self, command: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        if "--input" in command:
            path = command[command.index("--input") - 1]
            method = command[command.index("--method") + 1]
            self.saved.append((method, path, json.loads(kwargs["input"])))
            return subprocess.CompletedProcess(command, 0, "")
        return subprocess.CompletedProcess(command, 0, json.dumps(self.releases))


def _release(body: str, **changes: Any) -> dict[str, Any]:
    release = {"id": 7, "draft": True, "tag_name": "v2026.12.0", "name": "v2026.12.0"}
    return {**release, "body": body, **changes}


@pytest.fixture(name="github")
def _github(monkeypatch: pytest.MonkeyPatch) -> _GitHub:
    github = _GitHub()
    monkeypatch.setattr(friendly_notes.subprocess, "run", github.run)
    monkeypatch.setattr(friendly_notes, "fetch_pull_request", lambda number: {"number": number})
    monkeypatch.setattr(friendly_notes, "ask_claude", lambda _: "Fresh notes.")
    monkeypatch.setenv("RAW_NOTES", RAW_NOTES)
    monkeypatch.setenv("RELEASE_NAME", "v2027.1.0")
    monkeypatch.setenv("RELEASE_TAG", "v2027.1.0")
    return github


def _claude_fails(_: object) -> str:
    raise friendly_notes.NotesError("Claude did not write the notes: not logged in")


FRESH = friendly_notes.assemble("Fresh notes.", RAW_NOTES)
OLDER = friendly_notes.assemble("Older notes.", "* fix: something (#90) @someone\n")


@pytest.mark.parametrize("tag", ["v2026.12.0", "untagged-a35a5e0d286d3ae09539"])
def test_friendly_notes_updates_the_draft_in_one_write(github: _GitHub, tag: str) -> None:
    """With the tag, which GitHub drops from a draft updated without one."""
    github.releases = [_release(OLDER, tag_name=tag)]

    assert friendly_notes.main([]) == 0
    [(method, path, payload)] = github.saved
    assert (method, path.endswith("/releases/7")) == ("PATCH", True)
    # No `draft`: sending it could unpublish a release published this instant.
    assert payload == {"tag_name": "v2027.1.0", "name": "v2027.1.0", "body": FRESH}


@pytest.mark.parametrize(
    "releases",
    [[], [_release("", draft=False)], [_release("", tag_name="untagged-1", name="My own draft")]],
)
def test_friendly_notes_creates_a_draft_when_there_is_none(
    github: _GitHub, releases: list[dict[str, Any]]
) -> None:
    """Published releases and somebody's own drafts are not it."""
    github.releases = releases

    assert friendly_notes.main([]) == 0
    [(method, path, payload)] = github.saved
    assert (method, path.endswith("/releases")) == ("POST", True)
    assert payload["draft"] is True


@pytest.mark.parametrize("change", [{"draft": False}, {"body": "Edited."}, {"name": "v2026.12.1"}])
def test_friendly_notes_gives_way_to_a_person(
    github: _GitHub, monkeypatch: pytest.MonkeyPatch, change: dict[str, Any]
) -> None:
    """Publishing or editing while Claude is writing must not be undone."""
    github.releases = [_release(OLDER)]

    def ask(_: object) -> str:
        github.releases = [_release(OLDER) | change]
        return "Fresh notes."

    monkeypatch.setattr(friendly_notes, "ask_claude", ask)

    assert friendly_notes.main([]) == 0
    assert github.saved == []


def test_friendly_notes_keeps_good_notes_when_claude_fails(
    github: _GitHub, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The run fails, but the draft is no worse than it was."""
    github.releases = [_release(OLDER)]
    monkeypatch.setattr(friendly_notes, "ask_claude", _claude_fails)

    assert friendly_notes.main([]) == 1
    assert github.saved == []


@pytest.mark.parametrize("releases", [[], [_release("* fix: something (#90)")]])
def test_friendly_notes_falls_back_to_the_plain_list(
    github: _GitHub, monkeypatch: pytest.MonkeyPatch, releases: list[dict[str, Any]]
) -> None:
    """A failure with no good notes to protect still leaves a usable draft."""
    github.releases = releases
    monkeypatch.setattr(friendly_notes, "ask_claude", _claude_fails)

    assert friendly_notes.main([]) == 1
    [(_, _, payload)] = github.saved
    assert payload["body"] == RAW_NOTES


def test_friendly_notes_fresh_rewrites_unchanged_notes(github: _GitHub) -> None:
    """Running the workflow by hand asks for this; the daily run does not."""
    github.releases = [_release(friendly_notes.assemble("Kept.", RAW_NOTES))]

    assert friendly_notes.main([]) == 0
    assert friendly_notes.main(["--fresh"]) == 0
    kept, fresh = (payload["body"] for _, _, payload in github.saved)
    assert kept.startswith("Kept.")
    assert fresh == FRESH
