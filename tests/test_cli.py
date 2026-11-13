import json
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from wingman_tasks.app import create_app
from support import config_for
from wingman_tasks.cli import PALETTES, board_markdown, clean, execute, main, parser


class LocalClient:
    def __init__(self, client):
        self.client = client

    def request(self, path, method="GET", data=None):
        response = self.client.request(method, path, json=data)
        if response.status_code >= 400:
            raise ValueError(str(response.json()))
        return response.json()


def command(client, *argv):
    return execute(parser().parse_args(list(argv)), client)


def test_cli_web_share_records_and_human_history(tmp_path):
    web = TestClient(create_app(config_for(tmp_path)))
    cli = LocalClient(web)
    project = command(
        cli,
        "project",
        "create",
        "--id",
        "launch",
        "--name",
        "Launch",
        "--objective",
        "Ship",
    )
    task = command(
        cli,
        "task",
        "create",
        "--id",
        "first",
        "--project",
        "launch",
        "--title",
        "First run",
        "--description",
        "A useful start",
        "--labels",
        "web, launch",
        "--priority",
        "high",
    )
    assert task["assignee"] == "human"
    task = command(cli, "task", "move", "first", "blocked")
    assert web.get("/api/tasks/first").json()["status"] == "blocked"
    web.patch(
        "/api/workspace/tasks/first",
        json={"expected_version": task["version"], "title": "A better first run"},
    )
    assert command(cli, "task", "show", "first")["title"] == "A better first run"
    command(cli, "task", "comment", "first", "Shared feedback")
    assert all(e["actor"] == "human" for e in command(cli, "task", "history", "first"))
    assert (
        len(
            command(
                cli,
                "task",
                "list",
                "--project",
                "launch",
                "--priority",
                "high",
                "--label",
                "web",
            )
        )
        == 1
    )
    assert command(cli, "task", "list", "--status", "done") == []
    with pytest.raises(ValueError, match="Stale"):
        command(cli, "task", "edit", "first", "--version", "1", "--title", "Overwrite")
    with pytest.raises(ValueError, match="evidence"):
        command(cli, "task", "move", "first", "done")
    assert "First" not in board_markdown(command(cli, "board")["board"])
    assert "A better first run" in board_markdown(command(cli, "board")["board"])


def test_cli_docs_projects_revisions_and_full_text_search(tmp_path):
    web = TestClient(create_app(config_for(tmp_path)))
    cli = LocalClient(web)
    command(
        cli,
        "project",
        "create",
        "--id",
        "launch",
        "--name",
        "Launch",
        "--objective",
        "Ship",
    )
    doc = command(
        cli,
        "doc",
        "create",
        "--id",
        "notes",
        "--project",
        "launch",
        "--title",
        "Notes",
        "--body",
        "# Original\nneedle",
    )
    command(cli, "doc", "edit", "notes", "--body", "# Updated")
    assert (
        command(cli, "doc", "revision", "notes", "1")["details"]["body"]
        == "# Original\nneedle"
    )
    restored = command(cli, "doc", "restore-revision", "notes", "1")
    assert restored["body"] == "# Original\nneedle" and restored["version"] == 3
    assert command(cli, "search", "needle")["documents"][0]["id"] == "notes"
    command(cli, "doc", "archive", "notes")
    assert command(cli, "doc", "list") == []
    command(cli, "doc", "restore", "notes")
    assert len(command(cli, "doc", "list")) == 1
    command(cli, "project", "edit", "launch", "--name", "Launch v2")
    command(cli, "project", "archive", "launch")
    assert command(cli, "project", "list") == []
    command(cli, "project", "restore", "launch")
    assert command(cli, "project", "show", "launch")["name"] == "Launch v2"


def test_cli_all_palettes_modes_config_and_terminal_escape_safety(
    tmp_path, monkeypatch, capsys
):
    monkeypatch.setenv("WINGMAN_TASKS_CONFIG", str(tmp_path / "config.json"))
    for theme, mode in PALETTES:
        assert (
            main(
                [
                    "--url",
                    "http://127.0.0.1:57262",
                    "--theme",
                    theme,
                    "--mode",
                    mode,
                    "configure",
                ]
            )
            == 0
        )
        config = json.loads((tmp_path / "config.json").read_text())
        assert (config["theme"], config["mode"]) == (theme, mode)
    assert clean("\x1b]0;bad\x07\x1b[31mhello\x00") == "]0;bad[31mhello"
    assert main(["--url", "file:///tmp", "configure"]) == 1
    assert (tmp_path / "config.json").stat().st_mode & 0o777 == 0o600


def test_cli_checklist_test_evidence_and_completion(tmp_path):
    cli = LocalClient(TestClient(create_app(config_for(tmp_path))))
    command(
        cli,
        "project",
        "create",
        "--id",
        "demo",
        "--name",
        "Demo",
        "--objective",
        "Ship",
    )
    command(
        cli,
        "task",
        "create",
        "--id",
        "work",
        "--project",
        "demo",
        "--title",
        "Work",
        "--description",
        "Deliver",
    )
    with pytest.raises(ValueError, match="range"):
        command(cli, "task", "check", "work", "0", "--evidence", "Observed")
    command(cli, "task", "check", "work", "1", "--evidence", "Observed the result")
    command(cli, "task", "uncheck", "work", "1")
    command(cli, "task", "check", "work", "1", "--evidence", "Rechecked")
    command(
        cli,
        "task",
        "test",
        "work",
        "1",
        "--result",
        "passed",
        "--evidence",
        "Independent browser observation",
    )
    value = command(cli, "task", "move", "work", "done")
    assert value["status"] == "done" and value["history"][-1]["actor"] == "human"


def test_cli_editor_is_versioned_and_failure_preserves_record(tmp_path, monkeypatch):
    import sys

    cli = LocalClient(TestClient(create_app(config_for(tmp_path))))
    command(
        cli,
        "project",
        "create",
        "--id",
        "demo",
        "--name",
        "Demo",
        "--objective",
        "Ship",
    )
    script = tmp_path / "editor.py"
    script.write_text(
        'import json,sys\np=sys.argv[1]\nv=json.load(open(p))\nv["name"]="Edited in terminal"\nopen(p,"w").write(json.dumps(v))\n'
    )
    monkeypatch.setenv("VISUAL", f"{sys.executable} {script}")
    value = command(cli, "project", "edit", "demo", "--editor")
    assert value["name"] == "Edited in terminal" and value["version"] == 2
    script.write_text("raise SystemExit(1)\n")
    with pytest.raises(ValueError, match="unsuccessfully"):
        command(cli, "project", "edit", "demo", "--editor")
    assert command(cli, "project", "show", "demo")["version"] == 2
