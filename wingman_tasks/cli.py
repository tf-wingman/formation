"""Project, task and document CLI. All workspace writes use the human API."""

import argparse
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import urllib.error
import urllib.parse
import urllib.request
import uuid


STATUSES = ["todo", "in_progress", "blocked", "review", "done", "canceled"]
PALETTES = {
    ("normal", "light"): ("#faf9f6", "#24252a", "#6456ca", "#73747e"),
    ("normal", "dark"): ("#17181c", "#e4e4e9", "#aa9cf6", "#999aa7"),
    ("solarized", "light"): ("#fdf6e3", "#586e75", "#268bd2", "#657b83"),
    ("solarized", "dark"): ("#002b36", "#93a1a1", "#2aa5e8", "#839496"),
    ("monokai", "light"): ("#faf8ef", "#383830", "#b82060", "#706f61"),
    ("monokai", "dark"): ("#272822", "#f8f8f2", "#f92672", "#a7a797"),
}


def config_path():
    filename = os.environ.get("WINGMAN_TASKS_CONFIG")
    if not filename:
        raise ValueError("Set WINGMAN_TASKS_CONFIG to save CLI preferences")
    return Path(filename).expanduser()


def read_config():
    if not os.environ.get("WINGMAN_TASKS_CONFIG"):
        return {}
    try:
        return json.loads(config_path().read_text())
    except FileNotFoundError:
        return {}


def clean(text):
    # Stored/user content may never emit terminal control sequences.
    return re.sub(r"[\x00-\x08\x0b-\x1f\x7f-\x9f]", "", str(text))


class Client:
    def __init__(self, url):
        self.url = url.rstrip("/")
        if urllib.parse.urlsplit(self.url).scheme not in {"http", "https"}:
            raise ValueError("Service URL must use http or https")
        self.opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    def request(self, path, method="GET", data=None):
        request = urllib.request.Request(
            self.url + path,
            method=method,
            data=json.dumps(data).encode() if data is not None else None,
            headers={"Content-Type": "application/json"} if data is not None else {},
        )
        try:
            with self.opener.open(request, timeout=20) as response:
                return json.load(response)
        except urllib.error.HTTPError as exc:
            detail = json.load(exc).get("detail", str(exc))
            raise ValueError(f"HTTP {exc.code}: {detail}") from None


def identifier(prefix):
    return prefix + "-" + uuid.uuid4().hex[:12]


def read_body(args):
    if getattr(args, "body_file", None):
        return (
            Path(args.body_file).read_text()
            if args.body_file != "-"
            else sys.stdin.read()
        )
    return getattr(args, "body", None)


def parser():
    p = argparse.ArgumentParser(prog="wingman-tasks", description=__doc__)
    p.add_argument("--url", help="Task service URL (or WINGMAN_TASKS_URL)")
    p.add_argument("--json", action="store_true", help="Machine-readable output")
    p.add_argument("--theme", choices=["normal", "solarized", "monokai"])
    p.add_argument("--mode", choices=["light", "dark"])
    p.add_argument("--no-color", action="store_true")
    commands = p.add_subparsers(dest="command", required=True)
    commands.add_parser(
        "configure", help="Save URL, palette and mode from global options"
    )
    for name in ["project", "task", "doc"]:
        entity = commands.add_parser(name)
        actions = entity.add_subparsers(dest="action", required=True)
        listing = actions.add_parser("list")
        listing.add_argument("--project") if name != "project" else None
        listing.add_argument("--search", default="")
        listing.add_argument(
            "--archived", action="store_true"
        ) if name != "task" else None
        if name == "task":
            listing.add_argument("--status", choices=STATUSES)
            listing.add_argument("--owner")
            listing.add_argument(
                "--priority", choices=["urgent", "high", "medium", "low"]
            )
            listing.add_argument("--label")
        get = actions.add_parser("show")
        get.add_argument("id")
        new = actions.add_parser("create")
        edit = actions.add_parser("edit")
        edit.add_argument("id")
        edit.add_argument(
            "--version",
            type=int,
            help="Expected version; otherwise uses the fetched version",
        )
        edit.add_argument(
            "--editor",
            action="store_true",
            help="Edit all mutable fields in $VISUAL/$EDITOR as JSON",
        )
        new.add_argument("--id")
        for sub in [new, edit]:
            if name == "project":
                sub.add_argument("--name", required=sub is new)
                sub.add_argument("--objective", required=sub is new)
                sub.add_argument("--repository-url")
                sub.add_argument("--default-branch")
            elif name == "task":
                if sub is new:
                    sub.add_argument("--project", required=True)
                sub.add_argument("--title", required=sub is new)
                sub.add_argument("--description", required=sub is new)
                sub.add_argument("--status", choices=STATUSES)
                sub.add_argument(
                    "--priority", choices=["urgent", "high", "medium", "low"]
                )
                sub.add_argument("--owner", help="human (default), or an agent@host")
                sub.add_argument(
                    "--role", choices=["Worker", "TechMaster", "ProductMaster"]
                )
                sub.add_argument("--reviewer", help="agent@host; empty string clears")
                sub.add_argument(
                    "--labels", help="Comma-separated labels; empty clears"
                )
                sub.add_argument("--due", help="YYYY-MM-DD; empty clears")
                sub.add_argument("--parent", help="Parent ticket ID; empty clears")
                sub.add_argument(
                    "--depends-on", help="Comma-separated ticket IDs; empty clears"
                )
                sub.add_argument("--progress")
                sub.add_argument(
                    "--criterion",
                    action="append",
                    help="Acceptance criterion; repeat to replace the checklist",
                )
                sub.add_argument(
                    "--test",
                    action="append",
                    help="JSON test object (name, steps, expected); repeat",
                )
                edit.add_argument(
                    "--criteria-json", help="JSON criteria with met/evidence"
                ) if sub is edit else None
                edit.add_argument(
                    "--tests-json", help="JSON tests with result/evidence"
                ) if sub is edit else None
            else:
                if sub is new:
                    sub.add_argument("--project", help="Omit for shared workspace docs")
                sub.add_argument("--title", required=sub is new)
                body = sub.add_mutually_exclusive_group()
                body.add_argument("--body")
                body.add_argument("--body-file")
        if name != "task":
            for action in ["archive", "restore"]:
                command = actions.add_parser(action)
                command.add_argument("id")
                command.add_argument("--version", type=int)
        if name == "task":
            for action in ["check", "uncheck", "test"]:
                command = actions.add_parser(action)
                command.add_argument("id")
                command.add_argument(
                    "index", type=int, help="One-based checklist/test index"
                )
                command.add_argument("--version", type=int)
                if action != "uncheck":
                    command.add_argument("--evidence", required=True)
                if action == "test":
                    command.add_argument(
                        "--result",
                        choices=["pending", "passed", "failed"],
                        required=True,
                    )
            comment = actions.add_parser("comment")
            comment.add_argument("id")
            comment.add_argument("body")
            comment.add_argument("--version", type=int)
            move = actions.add_parser("move")
            move.add_argument("id")
            move.add_argument("status", choices=STATUSES)
            move.add_argument("--version", type=int)
            history = actions.add_parser("history")
            history.add_argument("id")
        if name == "doc":
            history = actions.add_parser("history")
            history.add_argument("id")
            revision = actions.add_parser("revision")
            revision.add_argument("id")
            revision.add_argument("revision", type=int)
            restore = actions.add_parser("restore-revision")
            restore.add_argument("id")
            restore.add_argument("revision", type=int)
            restore.add_argument("--version", type=int)
    for name in ["board", "search", "ui"]:
        command = commands.add_parser(name)
        command.add_argument("--project")
        if name == "search":
            command.add_argument("query")
        if name == "board":
            command.add_argument(
                "--export", metavar="FILE", help="Export the board as Markdown"
            )
    return p


def edited_json(value):
    editor = os.environ.get("VISUAL") or os.environ.get("EDITOR")
    if not editor:
        raise ValueError("Set VISUAL or EDITOR, or use field flags. No changes saved.")
    with tempfile.TemporaryDirectory(prefix="wingman-edit-") as directory:
        path = Path(directory) / "draft.json"
        path.write_text(json.dumps(value, indent=2, ensure_ascii=False) + "\n")
        result = subprocess.run([*shlex.split(editor), str(path)], check=False)
        if result.returncode:
            raise ValueError("Editor exited unsuccessfully; no changes saved")
        draft = json.loads(path.read_text())
        if not isinstance(draft, dict):
            raise ValueError("The edited draft must be a JSON object")
        return draft


def execute(args, client):
    kind = {"project": "projects", "task": "tasks", "doc": "documents"}.get(
        args.command
    )
    if args.command in {"board", "search"}:
        snapshot = client.request("/api/workspace")
        tasks = [
            t
            for t in snapshot["tasks"]
            if not args.project or t["project_id"] == args.project
        ]
        if args.command == "board":
            return {"board": tasks}
        query = args.query.lower()
        # Search full document bodies as well as tickets and projects.
        docs = client.request("/api/documents")
        return {
            "projects": [
                p
                for p in snapshot["projects"]
                if (not args.project or p["id"] == args.project)
                and query in json.dumps(p).lower()
            ],
            "tasks": [t for t in tasks if query in json.dumps(t).lower()],
            "documents": [
                d
                for d in docs
                if (not args.project or d["project_id"] == args.project)
                and query in (d["title"] + " " + d["body"]).lower()
            ],
        }
    if not kind:
        raise ValueError("Unsupported command")
    if args.action == "list":
        values = client.request("/api/" + kind)
        return [
            v
            for v in values
            if (
                not getattr(args, "project", None)
                or v.get("project_id") == args.project
            )
            and (getattr(args, "archived", False) or not v.get("archived"))
            and (not getattr(args, "status", None) or v.get("status") == args.status)
            and (not getattr(args, "owner", None) or v.get("assignee") == args.owner)
            and (
                not getattr(args, "priority", None)
                or (v.get("priority") or "medium") == args.priority
            )
            and (not getattr(args, "label", None) or args.label in v.get("labels", []))
            and (not args.search or args.search.lower() in json.dumps(v).lower())
        ]
    value = None
    if args.action != "create":
        value = client.request(
            "/api/" + kind + "/" + urllib.parse.quote(args.id, safe="")
        )
        if args.action == "show":
            return value
        if args.action == "history":
            return value["history"]
        if args.action == "revision":
            return next(
                (h for h in value["history"] if h["version"] == args.revision), None
            ) or (_ for _ in ()).throw(ValueError("Revision not found"))
    data = {}
    if args.action in {"create", "edit"}:
        mapping = {
            "name": "name",
            "objective": "objective",
            "repository_url": "repository_url",
            "default_branch": "default_branch",
            "title": "title",
            "description": "description",
            "status": "status",
            "priority": "priority",
            "owner": "assignee",
            "role": "role",
            "reviewer": "reviewer",
            "progress": "progress",
            "due": "due_date",
            "parent": "parent_id",
        }
        data = {
            field: getattr(args, flag)
            for flag, field in mapping.items()
            if getattr(args, flag, None) is not None
        }
        for flag, field in [("labels", "labels"), ("depends_on", "depends_on")]:
            text = getattr(args, flag, None)
            if text is not None:
                data[field] = [s.strip() for s in text.split(",") if s.strip()]
        for key in ["reviewer", "due_date", "parent_id"]:
            if data.get(key) == "":
                data[key] = None
        if kind == "tasks":
            if args.criterion:
                data["done_criteria"] = [{"text": c} for c in args.criterion]
            if args.test:
                data["test_cases"] = [json.loads(t) for t in args.test]
            if getattr(args, "criteria_json", None):
                data["done_criteria"] = json.loads(args.criteria_json)
            if getattr(args, "tests_json", None):
                data["test_cases"] = json.loads(args.tests_json)
            if args.action == "create":
                data.setdefault(
                    "done_criteria", [{"text": "Work meets the description"}]
                )
                data.setdefault(
                    "test_cases",
                    [
                        {
                            "name": "Verify outcome",
                            "steps": "Check the completed work",
                            "expected": "Meets the description",
                        }
                    ],
                )
                data["project_id"] = args.project
        if kind == "documents":
            if args.action == "create" and args.project:
                raise ValueError("Project documents belong in the project repository; omit --project for shared notes")
            body = read_body(args)
            if body is not None:
                data["body"] = body
            if args.action == "create":
                data["project_id"] = args.project
        if args.action == "edit" and args.editor:
            mutable = {
                "projects": [
                    "name",
                    "objective",
                    "repository_url",
                    "default_branch",
                    "archived",
                ],
                "tasks": [
                    "title",
                    "description",
                    "status",
                    "priority",
                    "labels",
                    "due_date",
                    "assignee",
                    "reviewer",
                    "role",
                    "parent_id",
                    "depends_on",
                    "progress",
                    "done_criteria",
                    "test_cases",
                ],
                "documents": ["title", "body", "archived"],
            }[kind]
            original = {k: value.get(k) for k in mutable if k in value}
            draft = edited_json({**original, **data})
            if set(draft) - set(mutable):
                raise ValueError("Draft contains unsupported fields")
            data = {k: v for k, v in draft.items() if v != value.get(k)}
    elif args.action in {"archive", "restore"}:
        data = {"archived": args.action == "archive"}
    elif args.action in {"check", "uncheck", "test"}:
        key = "test_cases" if args.action == "test" else "done_criteria"
        items = value[key]
        if not 1 <= args.index <= len(items):
            raise ValueError("Checklist/test index is out of range")
        item = items[args.index - 1]
        if args.action == "test":
            item.update(result=args.result, evidence=args.evidence)
        else:
            item.update(
                met=args.action == "check",
                evidence=args.evidence if args.action == "check" else "",
            )
        data = {key: items}
    elif args.action == "move":
        data = {"status": args.status}
    elif args.action == "comment":
        data = {"body": args.body}
    elif args.action == "restore-revision":
        revision = next(
            (h for h in value["history"] if h["version"] == args.revision), None
        )
        if not revision:
            raise ValueError("Revision not found")
        data = {key: revision["details"][key] for key in ["title", "body"]}
    if args.action == "create":
        data["id"] = args.id or identifier(args.command)
        return client.request("/api/workspace/" + kind, "POST", data)
    if not data:
        raise ValueError("No changes supplied")
    data["expected_version"] = (
        args.version if args.version is not None else value["version"]
    )
    return client.request(
        "/api/workspace/"
        + kind
        + "/"
        + urllib.parse.quote(args.id, safe="")
        + ("/comments" if args.action == "comment" else ""),
        "POST" if args.action == "comment" else "PATCH",
        data,
    )


def board_markdown(tasks):
    lines = ["# Task board", ""]
    for status in STATUSES:
        lines += ["## " + status.replace("_", " ").title(), ""]
        lines += [
            f"- [{'x' if status == 'done' else ' '}] {clean(t['id'])}: {clean(t['title'])} ({clean(t.get('assignee') or 'unassigned')})"
            for t in tasks
            if t["status"] == status
        ]
        lines.append("")
    return "\n".join(lines)


def ansi(hex_value, background=False):
    rgb = [int(hex_value[i : i + 2], 16) for i in (1, 3, 5)]
    return f"\033[{48 if background else 38};2;" + (";".join(map(str, rgb))) + "m"


def display(value, args, config):
    if args.json:
        print(json.dumps(value, indent=2, ensure_ascii=False))
        return
    theme, mode = (
        args.theme or config.get("theme", "normal"),
        args.mode or config.get("mode", "light"),
    )
    palette = PALETTES.get((theme, mode), PALETTES["normal", "light"])
    color = sys.stdout.isatty() and not args.no_color and "NO_COLOR" not in os.environ
    accent = ansi(palette[2]) if color else ""
    normal = ansi(palette[0], True) + ansi(palette[1]) if color else ""
    reset = "\033[0m" if color else ""

    def line(text):
        print(normal + clean(text) + reset)

    if isinstance(value, dict) and "board" in value:
        if getattr(args, "export", None):
            Path(args.export).write_text(board_markdown(value["board"]) + "\n")
            line("Board exported to " + args.export)
            return
        width = shutil.get_terminal_size((100, 30)).columns
        if width >= 100:
            col = max(16, (width - 5) // 6)
            columns = [
                [status.replace("_", " ").upper()]
                + [
                    t["id"] + " · " + t["title"]
                    for t in value["board"]
                    if t["status"] == status
                ]
                for status in STATUSES
            ]
            for row in range(max(map(len, columns))):
                cells = [
                    clean(c[row] if row < len(c) else "")[: col - 1].ljust(col)
                    for c in columns
                ]
                print(normal + (accent if row == 0 else "") + "│".join(cells) + reset)
        else:
            for status in STATUSES:
                line(status.replace("_", " ").upper())
                for task in value["board"]:
                    if task["status"] == status:
                        line("  " + task["id"] + " · " + task["title"])
        return
    if isinstance(value, dict) and "history" in value:
        line(value.get("title", value.get("name", value["id"])))
        line(
            f"{value['id']} · v{value['version']} · {value.get('status', 'archived' if value.get('archived') else 'active')}"
        )
        line("")
        for key in ["objective", "description", "body"]:
            if key in value:
                line(value[key] + "\n")
        if "status" in value:
            for key in [
                "assignee",
                "reviewer",
                "priority",
                "labels",
                "due_date",
                "depends_on",
                "parent_id",
                "progress",
            ]:
                if value.get(key):
                    line(f"{key}: {value[key]}")
            line("\nAcceptance criteria")
            for i, c in enumerate(value["done_criteria"], 1):
                line(f"{i}. [{'x' if c['met'] else ' '}] {c['text']}")
                if c["evidence"]:
                    line("   " + c["evidence"])
            line("\nTests")
            for i, t in enumerate(value["test_cases"], 1):
                line(
                    f"{i}. {t['name']} [{t['result']}]\n   {t['steps']} → {t['expected']}"
                )
                if t["evidence"]:
                    line("   " + t["evidence"])
        if value.get("repository_url"):
            line("Repository: " + value["repository_url"])
        line(
            f"\nLast edit: {value['history'][-1]['actor']} · {value['history'][-1]['action']}"
        )
        return
    if isinstance(value, dict) and set(value) == {"projects", "tasks", "documents"}:
        for kind, records in value.items():
            line(kind.title())
            for record in records:
                line(
                    "  "
                    + record["id"]
                    + "  "
                    + record.get("title", record.get("name", ""))
                )
            if not records:
                line("  No matches")
        return
    if isinstance(value, list):
        for record in value:
            if "action" in record:
                line(
                    f"v{record['version']}  {record['actor']}  {record['action']}\n"
                    + json.dumps(record["details"], ensure_ascii=False)
                )
            else:
                line(
                    f"{record['id']}  {record.get('title', record.get('name', ''))}  {record.get('status', 'archived' if record.get('archived') else '')}"
                )
        if not value:
            line("No records found.")
    else:
        line(json.dumps(value, indent=2, ensure_ascii=False))


def terminal_ui(args, client, config):
    """A keyboard terminal workspace with the same edit commands as the CLI."""
    if not sys.stdin.isatty() or not sys.stdout.isatty():
        raise ValueError(
            "The interactive workspace needs a terminal; use board or list for piped output"
        )
    import curses
    from types import SimpleNamespace

    project = args.project
    selected, view = 0, "tasks"
    theme, mode = (
        args.theme or config.get("theme", "normal"),
        args.mode or config.get("mode", "light"),
    )
    if (theme, mode) not in PALETTES:
        theme, mode = "normal", "light"
    message = ""

    def run(screen):
        nonlocal project, selected, view, theme, mode, message
        curses.curs_set(0)
        use_colors = (
            curses.has_colors() and not args.no_color and "NO_COLOR" not in os.environ
        )
        if use_colors:
            curses.start_color()
            curses.use_default_colors()

        def colors():
            if not use_colors:
                return
            palette = PALETTES.get((theme, mode), PALETTES["normal", "light"])

            def nearest(value):
                r, g, b = [int(value[i : i + 2], 16) for i in (1, 3, 5)]
                if curses.COLORS >= 256:
                    cube = [0, 95, 135, 175, 215, 255]
                    indices = [
                        min(range(6), key=lambda i: abs(cube[i] - v)) for v in [r, g, b]
                    ]
                    return 16 + 36 * indices[0] + 6 * indices[1] + indices[2]
                return curses.COLOR_WHITE if (r + g + b) > 360 else curses.COLOR_BLACK

            fg, bg, accent, muted = map(
                nearest, [palette[1], palette[0], palette[2], palette[3]]
            )
            curses.init_pair(1, fg, bg)
            curses.init_pair(2, bg, accent)
            curses.init_pair(3, accent, bg)
            curses.init_pair(4, muted, bg)
            screen.bkgd(" ", curses.color_pair(1))

        def external(callback):
            curses.def_prog_mode()
            curses.endwin()
            try:
                callback()
            except (ValueError, OSError, urllib.error.URLError) as exc:
                print(clean(exc))
            finally:
                input("\nPress Enter to return…")
                curses.reset_prog_mode()
                screen.refresh()

        while True:
            colors()
            screen.erase()
            height, width = screen.getmaxyx()

            def put(y, x, text, pair=1):
                if 0 <= y < height - 1 and x < width - 1:
                    try:
                        screen.addnstr(
                            y,
                            x,
                            clean(text).replace("\n", " "),
                            max(0, width - x - 1),
                            curses.color_pair(pair) if use_colors else 0,
                        )
                    except curses.error:
                        pass

            records = []
            try:
                snapshot = client.request("/api/workspace")
                records = snapshot[view]
                if view != "projects" and project:
                    records = [r for r in records if r.get("project_id") == project]
                selected = min(selected, max(0, len(records) - 1))
                put(
                    0,
                    2,
                    f"WINGMAN  /  {project or 'All projects'}  /  {view.title()}",
                    3,
                )
                put(
                    2,
                    2,
                    "1 Tickets   2 Projects   3 Docs   B Board   / Search   T Theme   M Light/dark",
                    4,
                )
                start = max(0, selected - max(1, height - 8) + 1)
                for index, record in enumerate(
                    records[start : start + max(1, height - 7)], start
                ):
                    label = f"{record['id']:<22}  {record.get('title', record.get('name', ''))}  {record.get('status', 'archived' if record.get('archived') else '')}"
                    put(4 + index - start, 2, label, 2 if index == selected else 1)
                put(
                    height - 3,
                    2,
                    message
                    or "↑↓ Select · Enter View · E Edit · N New · C Comment · S Status · P Project · R Refresh · Q Quit",
                    4,
                )
                put(
                    height - 2,
                    2,
                    f"{theme.title()} / {mode}   ·   All writes recorded as human",
                    4,
                )
                screen.refresh()
                key = screen.get_wch()
                message = ""
            except (OSError, ValueError, urllib.error.URLError) as exc:
                put(4, 2, str(exc))
                screen.refresh()
                key = screen.get_wch()
                message = ""
            if key in ["q", "Q"]:
                return
            if key in [curses.KEY_DOWN, "j"]:
                selected += 1
            elif key in [curses.KEY_UP, "k"]:
                selected = max(0, selected - 1)
            elif key in ["1", "2", "3"]:
                view = {"1": "tasks", "2": "projects", "3": "documents"}[key]
                selected = 0
            elif key in ["t", "T"]:
                theme = ["normal", "solarized", "monokai"][
                    (["normal", "solarized", "monokai"].index(theme) + 1) % 3
                ]
                config.update(theme=theme, mode=mode)
                args.theme, args.mode = theme, mode
                save_config(config)
            elif key in ["m", "M"]:
                mode = "dark" if mode == "light" else "light"
                config.update(theme=theme, mode=mode)
                args.theme, args.mode = theme, mode
                save_config(config)
            elif key in ["p", "P"]:

                def choose():
                    for p in client.request("/api/projects"):
                        print(clean(p["id"] + "  " + p["name"]))
                    nonlocal project
                    project = input("Project ID (empty = all): ").strip() or None

                external(choose)
                selected = 0
            elif key in ["b", "B"]:
                external(
                    lambda: display(
                        {
                            "board": [
                                t
                                for t in client.request("/api/workspace")["tasks"]
                                if not project or t["project_id"] == project
                            ]
                        },
                        args,
                        {"theme": theme, "mode": mode},
                    )
                )
            elif key == "/":

                def search():
                    query = input("Search: ")
                    result = execute(
                        SimpleNamespace(command="search", project=project, query=query),
                        client,
                    )
                    display(result, args, config)

                external(search)
            elif key in ["n", "N"]:

                def new():
                    entity = {
                        "tasks": "task",
                        "projects": "project",
                        "documents": "doc",
                    }[view]
                    if view == "projects":
                        command = [
                            "project",
                            "create",
                            "--name",
                            input("Name: "),
                            "--objective",
                            input("Objective: "),
                        ]
                    elif view == "tasks":
                        command = [
                            "task",
                            "create",
                            "--project",
                            project or input("Project ID: "),
                            "--title",
                            input("Title: "),
                            "--description",
                            input("Description: "),
                        ]
                    else:
                        command = [
                            "doc",
                            "create",
                            "--title",
                            input("Title: "),
                            "--body",
                            input("Body (edit later for multiline): "),
                        ]
                        if project:
                            command += ["--project", project]
                    display(execute(parser().parse_args(command), client), args, config)

                external(new)
            elif records and key in ["\n", "\r", "e", "E", "c", "C", "s", "S"]:
                record = records[min(selected, len(records) - 1)]
                entity = {"tasks": "task", "projects": "project", "documents": "doc"}[
                    view
                ]

                def operate():
                    command = [entity, "show", record["id"]]
                    if key in ["e", "E"]:
                        command = [entity, "edit", record["id"], "--editor"]
                    elif key in ["c", "C"] and view == "tasks":
                        command = ["task", "comment", record["id"], input("Comment: ")]
                    elif key in ["s", "S"] and view == "tasks":
                        command = [
                            "task",
                            "move",
                            record["id"],
                            input("Status (" + ", ".join(STATUSES) + "): "),
                        ]
                    display(execute(parser().parse_args(command), client), args, config)

                external(operate)

    curses.wrapper(run)


def save_config(config):
    path = config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(config, indent=2) + "\n")
    temporary.chmod(0o600)
    temporary.replace(path)


def main(argv=None):
    args = parser().parse_args(argv)
    try:
        config = read_config()
        url = (
            args.url
            or os.environ.get("WINGMAN_TASKS_URL")
            or config.get("url")
        )
        if not url:
            raise ValueError("Supply --url, WINGMAN_TASKS_URL or configured CLI preferences")
        if args.command == "configure":
            Client(url)  # validate before persisting
            config.update(
                url=url,
                theme=args.theme or config.get("theme", "normal"),
                mode=args.mode or config.get("mode", "light"),
            )
            save_config(config)
            print("Configuration saved.")
            return 0
        client = Client(url)
        if args.command == "ui":
            terminal_ui(args, client, config)
        else:
            display(execute(args, client), args, config)
        return 0
    except KeyboardInterrupt:
        return 130
    except (ValueError, OSError, urllib.error.URLError) as exc:
        print("Error: " + clean(exc), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
