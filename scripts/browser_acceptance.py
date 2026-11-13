"""Real Chrome acceptance against a disposable service; requires agent-browser.

Run with a server configured with isolated storage. This creates its own project and tickets.
Browser settings comply with the user's browser plan; no CDP or shared profiles.
"""

import json
import os
from pathlib import Path
import subprocess
import sys
import uuid

base = os.environ["WINGMAN_TEST_URL"].rstrip("/")
session = "wingman-ui-" + uuid.uuid4().hex[:8]
proof = "ui-" + uuid.uuid4().hex[:8]
checks = []
artifacts = Path(os.environ["WINGMAN_TEST_ARTIFACTS"]).expanduser().resolve()
artifacts.mkdir(parents=True, exist_ok=True)


def browser(*args):
    process = subprocess.run(
        ["agent-browser", "--session", session, "--json", *args],
        text=True,
        capture_output=True,
    )
    result = json.loads(process.stdout)
    if process.returncode:
        raise AssertionError(str(result))
    if not result["success"]:
        raise AssertionError(result.get("error"))
    return result.get("data", {})


def js(source):
    return browser("eval", source).get("result")


def check(name, expression):
    assert js(expression), name
    checks.append(name)
    print("PASS", name, flush=True)


def wait(expression):
    result = js(
        "new Promise((resolve,reject)=>{let n=0;const poll=()=>{if("
        + expression
        + ')resolve(true);else if(n++>100)reject(new Error("UI wait timed out"));else setTimeout(poll,50)};poll()})'
    )
    assert result


def stable():
    wait('!document.getAnimations().some(a=>a.playState==="running")')


def fill(selector, value):
    stable()
    browser("scrollintoview", selector)
    browser("fill", selector, value)


def click(selector):
    stable()
    browser("scrollintoview", selector)
    browser("click", selector)


try:
    browser(
        "--executable-path",
        os.environ["WINGMAN_TEST_BROWSER_EXECUTABLE"],
        "--idle-timeout",
        "5m",
        "open",
        base,
    )
    wait('document.querySelector("#connection.online")')
    click("#add-project")
    fill("[name=name]", "Launchpad acceptance")
    fill("[name=id]", proof)
    fill("[name=objective]", "Ship a useful startup workspace")
    click("#project-form [type=submit]")
    wait('!document.querySelector("#editor").open')
    check(
        "project created through UI",
        f'document.querySelector("#breadcrumb").textContent==="Launchpad acceptance"',
    )
    click("#new-task")
    fill("[name=title]", "Ship onboarding")
    fill("[name=id]", proof + "-ticket")
    fill("[name=description]", "Create a first-run experience")
    fill("[name=labels]", "frontend, launch")
    browser("select", "[name=priority]", "high")
    click("#task-form [type=submit]")
    wait('!document.querySelector("#editor").open')
    check(
        "ticket on board",
        'document.querySelector(".ticket h3").textContent==="Ship onboarding"',
    )
    check(
        "human owns new tickets",
        'document.querySelector(".ticket-owner").textContent==="human"',
    )
    browser(
        "drag", '[data-task="' + proof + '-ticket"]', ".column[data-status=blocked]"
    )
    wait('document.querySelector(".column[data-status=blocked] .ticket")')
    check(
        "drag and drop changes status",
        '!!document.querySelector(".column[data-status=blocked] .ticket")',
    )
    click('[data-task="' + proof + '-ticket"]')
    wait('document.querySelector("#task-form")')
    fill("[name=title]", "Ship onboarding safely")
    click("#task-form [type=submit]")
    wait('!document.querySelector("#editor").open')
    click('[data-task="' + proof + '-ticket"]')
    wait('document.querySelector("#comment-form")')
    fill(
        "#comment-form [name=body]",
        "Ready for feedback <script>window.injected=1</script>",
    )
    click("#comment-form [type=submit]")
    wait('document.querySelector(".activity-item p")')
    check(
        "comment rendered as text",
        'document.querySelector(".activity-item p").textContent.includes("<script>")&&!window.injected',
    )
    check(
        "all UI changes attributed human",
        'Array.from(document.querySelectorAll(".activity-item strong")).every(e=>e.textContent==="human")',
    )
    browser("select", "[name=status]", "done")
    click("#task-form [type=submit]")
    wait('document.querySelector("#task-form .form-error").textContent')
    check(
        "done requires evidence",
        'document.querySelector("#task-form .form-error").textContent.includes("evidence")',
    )
    browser("check", ".criterion-met")
    fill(".criterion-evidence", "Observed expected onboarding behavior")
    browser("select", ".test-result", "passed")
    fill(".test-evidence", "Verified first-run flow in the browser")
    click("#task-form [type=submit]")
    wait('!document.querySelector("#editor").open')
    check(
        "completed ticket in Done",
        '!!document.querySelector(".column[data-status=done] .ticket")',
    )
    fill("#search", "does-not-exist")
    check("search filters tickets", 'document.querySelectorAll(".ticket").length===0')
    click("#clear-filters")
    browser("select", "#priority-filter", "low")
    check("priority filter", 'document.querySelectorAll(".ticket").length===0')
    click("#clear-filters")
    js("location.hash=" + json.dumps("#view=docs&project=" + proof))
    wait('document.querySelector("#heading").textContent==="Documentation"')
    click("[data-action=doc-new]")
    fill("[name=title]", "Launch notes")
    fill(
        "[name=body]",
        "# Launch\n\nShared searchable-body-token\n\n<script>window.injected=1</script>\n\n[unsafe](javascript:alert(1))\n\n- First milestone",
    )
    click("[data-action=doc-preview]")
    check(
        "preview hides the editor",
        'getComputedStyle(document.querySelector("#doc-write")).display==="none"',
    )
    check(
        "safe Markdown preview",
        'document.querySelector("#doc-preview h1").textContent==="Launch"&&!document.querySelector("#doc-preview script")&&!document.querySelector("#doc-preview a[href^=javascript]")&&!window.injected',
    )
    click("#doc-form [type=submit]")
    wait('!document.querySelector("#editor").open')
    click("[data-doc]")
    wait('document.querySelector("#doc-form")')
    fill("[name=body]", "# Revised launch\nShared searchable-body-token")
    click("#doc-form [type=submit]")
    wait('!document.querySelector("#editor").open')
    click("[data-doc]")
    wait('document.querySelector("#revision")?.options.length===2')
    check(
        "document revision history",
        'document.querySelector("#revision").options.length===2',
    )
    browser("select", "#revision", "1")
    click("[data-action=restore-revision]")
    check(
        "revision restore is an unsaved draft",
        'document.querySelector("[name=body]").value.startsWith("# Launch")',
    )
    click("#doc-form [type=submit]")
    wait('!document.querySelector("#editor").open')
    # Snapshot polling must include body search.
    fill("#search", "searchable-body-token")
    check("search document body", 'document.querySelectorAll("[data-doc]").length===1')
    click("#clear-filters")
    for theme in ["normal", "solarized", "monokai"]:
        for mode in ["light", "dark"]:
            browser("select", "#theme", theme)
            browser("select", "#mode", mode)
            check(
                theme + " " + mode + " palette",
                f"document.documentElement.dataset.theme==={json.dumps(theme)}&&document.documentElement.dataset.mode==={json.dumps(mode)}",
            )
            backgrounds = {
                ("normal", "light"): "rgb(250, 249, 246)",
                ("normal", "dark"): "rgb(23, 24, 28)",
                ("solarized", "light"): "rgb(253, 246, 227)",
                ("solarized", "dark"): "rgb(0, 43, 54)",
                ("monokai", "light"): "rgb(250, 248, 239)",
                ("monokai", "dark"): "rgb(39, 40, 34)",
            }
            check(
                theme + " " + mode + " rendered colors",
                f"getComputedStyle(document.body).backgroundColor==={json.dumps(backgrounds[theme, mode])}",
            )
            browser("reload")
            wait('document.querySelector("#connection.online")')
            check(
                theme + " " + mode + " persists",
                f"document.documentElement.dataset.theme==={json.dumps(theme)}&&document.documentElement.dataset.mode==={json.dumps(mode)}",
            )
    browser("set", "viewport", "1440", "960")
    js("location.hash=" + json.dumps("#view=board&project=" + proof))
    wait('document.querySelector(".board")')
    browser("select", "#theme", "normal")
    browser("select", "#mode", "light")
    browser("screenshot", str(artifacts / "workspace-normal-light.png"))
    browser("select", "#theme", "monokai")
    browser("select", "#mode", "dark")
    browser("screenshot", str(artifacts / "workspace-monokai-dark.png"))
    browser("set", "viewport", "390", "844")
    check("mobile fits viewport", "document.documentElement.scrollWidth<=innerWidth")
    browser("set", "viewport", "320", "760")
    check(
        "small mobile fits viewport", "document.documentElement.scrollWidth<=innerWidth"
    )
    browser("screenshot", str(artifacts / "workspace-mobile.png"))
    errors = browser("errors")
    print("Browser errors:", json.dumps(errors), flush=True)
    assert not errors.get("errors"), errors
    output = artifacts / "web-acceptance.json"
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(
        json.dumps(
            {"base": base, "project": proof, "checks": checks, "errors": errors},
            indent=2,
        )
    )
    print(f"{len(checks)} real-browser checks passed")
except Exception:
    browser("screenshot", str(artifacts / "browser-failure.png"))
    print(browser("snapshot", "-i").get("snapshot"))
    raise
finally:
    browser("close")
