"""Terminal presentation and interactive board; HTTP commands live in cli."""
import json
import os
import re
import urllib.error
import shutil
import sys

STATUSES = ["todo", "in_progress", "blocked", "review", "done", "canceled"]
PALETTES = {
    ("normal", "light"): ("#faf9f6", "#24252a", "#6456ca", "#73747e"),
    ("normal", "dark"): ("#17181c", "#e4e4e9", "#aa9cf6", "#999aa7"),
    ("solarized", "light"): ("#fdf6e3", "#586e75", "#268bd2", "#657b83"),
    ("solarized", "dark"): ("#002b36", "#93a1a1", "#2aa5e8", "#839496"),
    ("monokai", "light"): ("#faf8ef", "#383830", "#b82060", "#706f61"),
    ("monokai", "dark"): ("#272822", "#f8f8f2", "#f92672", "#a7a797"),
}


def clean(text):
    # Stored/user content may never emit terminal control sequences.
    return re.sub(r"[\x00-\x08\x0b-\x1f\x7f-\x9f]", "", str(text))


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
    from .cli import execute, parser, save_config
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
