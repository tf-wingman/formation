const $ = (s, root = document) => root.querySelector(s);
const $$ = (s, root = document) => [...root.querySelectorAll(s)];
const esc = (value) =>
  String(value ?? "").replace(
    /[&<>"']/g,
    (c) =>
      ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[
        c
      ],
  );
const statuses = {
  todo: "To do",
  in_progress: "In progress",
  blocked: "Blocked",
  review: "In review",
  done: "Done",
  canceled: "Canceled",
};
const priorities = ["urgent", "high", "medium", "low"];
const state = {
  projects: [],
  tasks: [],
  documents: [],
  project: "",
  view: "board",
  query: "",
  priority: "",
  owner: "",
  label: "",
  archived: false,
};
let current = null,
  dirty = false,
  ticketDirty = false,
  loading = false,
  toastTimer;
const editor = $("#editor");
const uid = (prefix) =>
  `${prefix}-${crypto.randomUUID ? crypto.randomUUID().slice(0, 12) : Date.now().toString(36) + Math.random().toString(36).slice(2, 7)}`;
const time = (value) => new Date(value * 1000).toLocaleString();
const selected = () => state.projects.find((p) => p.id === state.project);
const scopedTasks = () =>
  state.tasks.filter((t) => !state.project || t.project_id === state.project);
const link = (view, project = state.project, extra = {}) =>
  "#" +
  new URLSearchParams({ view, ...(project ? { project } : {}), ...extra });
const option = (value, title, chosen) =>
  `<option value="${esc(value)}" ${value === chosen ? "selected" : ""}>${esc(title)}</option>`;
const field = (label, name, value = "", type = "text", attrs = "") =>
  `<label class="field">${esc(label)}<input name="${name}" type="${type}" value="${esc(value)}" ${attrs}></label>`;
function toast(message) {
  clearTimeout(toastTimer);
  $("#toast").textContent = message;
  $("#toast").hidden = false;
  toastTimer = setTimeout(() => ($("#toast").hidden = true), 5500);
}
async function api(path, method = "GET", data) {
  const response = await fetch(path, {
    method,
    headers: data ? { "Content-Type": "application/json" } : {},
    body: data ? JSON.stringify(data) : undefined,
  });
  const value = await response.json().catch(() => ({}));
  if (!response.ok) {
    const message = Array.isArray(value.detail)
      ? value.detail
          .map((d) => `${d.loc.slice(1).join(".")}: ${d.msg}`)
          .join("\n")
      : value.detail || `Request failed (${response.status})`;
    throw new Error(
      response.status === 409 && String(message).startsWith("Stale")
        ? "This record changed elsewhere. Your draft is still here. Copy it before reloading the latest version."
        : message,
    );
  }
  return value;
}
function applyTheme() {
  for (const [id, allowed, fallback] of [
    ["theme", ["normal", "solarized", "monokai"], "normal"],
    ["mode", ["light", "dark"], "light"],
  ]) {
    let value = fallback;
    try {
      value =
        localStorage.getItem(`wingman-${id}`) ||
        (id === "mode" && matchMedia("(prefers-color-scheme: dark)").matches
          ? "dark"
          : fallback);
    } catch {}
    if (!allowed.includes(value)) value = fallback;
    document.documentElement.dataset[id] = value;
    $("#" + id).value = value;
    $("#" + id).addEventListener("change", (e) => {
      document.documentElement.dataset[id] = e.target.value;
      try {
        localStorage.setItem(`wingman-${id}`, e.target.value);
      } catch {
        toast("Theme applied. Browser storage is unavailable.");
      }
    });
  }
}
function matches(record) {
  const searchable = [
    record.id,
    record.title,
    record.name,
    record.description,
    record.objective,
    record.body,
    record.assignee,
    ...(record.labels || []),
  ]
    .join(" ")
    .toLowerCase();
  return (
    (!state.query || searchable.includes(state.query.toLowerCase())) &&
    (!state.priority || (record.priority || "medium") === state.priority) &&
    (!state.owner ||
      (record.assignee || "")
        .toLowerCase()
        .includes(state.owner.toLowerCase())) &&
    (!state.label ||
      (record.labels || []).some((l) =>
        l.toLowerCase().includes(state.label.toLowerCase()),
      ))
  );
}
function priority(value) {
  value ||= "medium";
  return `<span class="priority ${value}"><span aria-hidden="true">${{ urgent: "!", high: "↑", medium: "=", low: "↓" }[value]}</span>${esc(value)}</span>`;
}
function ticket(t) {
  return `<article class="ticket" draggable="true" tabindex="0" role="button" data-task="${esc(t.id)}" aria-label="${esc(t.title)}"><span class="ticket-id">${esc(t.id)}</span><h3>${esc(t.title)}</h3><div class="ticket-meta">${(
    t.labels || []
  )
    .slice(0, 3)
    .map((l) => `<span class="label">${esc(l)}</span>`)
    .join(
      "",
    )}</div><div class="ticket-meta">${priority(t.priority)}${t.due_date ? `<time class="${t.due_date < new Date().toLocaleDateString("en-CA") && !["done", "canceled"].includes(t.status) ? "overdue" : ""}">${esc(t.due_date)}</time>` : ""}<span class="ticket-owner">${esc(t.assignee || "Unassigned")}</span></div></article>`;
}
function render() {
  const project = selected();
  const name = project?.name || "All projects";
  $("#breadcrumb").textContent = name;
  $("#navigation").innerHTML = [
    ["board", "▦", "All tickets"],
    ["projects", "◇", "Projects"],
    ["docs", "▤", "Shared docs"],
  ]
    .map(
      ([v, i, n]) =>
        `<a href="${link(v, "")}" class="${state.view === v && !state.project ? "active" : ""}"><span class="nav-glyph">${i}</span>${n}${v === "board" ? `<span class="nav-count">${state.tasks.filter((t) => !["done", "canceled"].includes(t.status)).length}</span>` : ""}</a>`,
    )
    .join("");
  $("#projects-nav").innerHTML =
    state.projects
      .filter((p) => !p.archived)
      .map(
        (p) =>
          `<a href="${link("board", p.id)}" class="${state.project === p.id ? "active" : ""}"><span class="project-dot"></span><span>${esc(p.name)}</span></a>`,
      )
      .join("") || '<p class="form-note">Create your first project.</p>';
  $("#heading").textContent =
    state.view === "projects"
      ? "Projects"
      : state.view === "docs"
        ? "Documentation"
        : state.view === "overview"
          ? name
          : project?.name || "All tickets";
  $("#eyebrow").textContent =
    state.view === "docs"
      ? "SHARED KNOWLEDGE"
      : state.view === "projects"
        ? "WORKSPACE"
        : project
          ? "PROJECT"
          : "TEAM WORK";
  $("#subtitle").textContent =
    state.view === "docs"
      ? "Decisions, plans, and notes. Shared with everyone in the workspace."
      : state.view === "projects"
        ? "Keep the work, context, and conversations together."
        : project?.objective ||
          "A clear view of what’s next, what’s moving, and what’s shipped.";
  $("#tabs").innerHTML =
    state.view === "projects"
      ? ""
      : [
          ["board", "Board"],
          ["list", "List"],
          ["docs", "Docs"],
          ...(project ? [["overview", "Overview"]] : []),
        ]
          .map(
            ([v, n]) =>
              `<a href="${link(v)}" class="${state.view === v ? "active" : ""}">${n}</a>`,
          )
          .join("");
  $("#page-actions").innerHTML =
    state.view === "projects"
      ? '<button class="primary" data-action="project-new">+ New project</button>'
      : state.view === "docs"
        ? '<button class="primary" data-action="doc-new">+ New document</button>'
        : project
          ? '<button class="quiet" data-action="project-edit">Edit project ↗</button>'
          : "";
  $("#priority-filter").hidden =
    $("#owner-filter").hidden =
    $("#label-filter").hidden =
      !["board", "list"].includes(state.view);
  $("#toolbar").hidden = state.view === "overview";
  $("#owners").innerHTML = [
    ...new Set(state.tasks.map((t) => t.assignee).filter(Boolean)),
  ]
    .map((o) => option(o, o, ""))
    .join("");
  $("#labels").innerHTML = [
    ...new Set(state.tasks.flatMap((t) => t.labels || [])),
  ]
    .map((o) => option(o, o, ""))
    .join("");
  const tasks = scopedTasks()
    .filter(matches)
    .sort(
      (a, b) =>
        priorities.indexOf(a.priority || "medium") -
          priorities.indexOf(b.priority || "medium") ||
        b.updated_at - a.updated_at,
    );
  if (state.view === "board") {
    $("#content").innerHTML = state.projects.length
      ? `<div class="board">${Object.entries(statuses)
          .map(
            ([s, n]) =>
              `<section class="column" data-status="${s}" aria-label="${n}"><div class="column-heading"><span class="status-dot ${s}"></span>${n}<span class="count">${tasks.filter((t) => t.status === s).length}</span><button class="icon-button" data-new-status="${s}" aria-label="New ticket in ${n}">+</button></div>${
                tasks
                  .filter((t) => t.status === s)
                  .map(ticket)
                  .join("") || '<div class="column-empty">No tickets</div>'
              }</section>`,
          )
          .join("")}</div>`
      : empty(
          "Make room for your next idea",
          "Create a project, then add the tickets that move it forward.",
          "New project",
          "project-new",
        );
  } else if (state.view === "list") {
    $("#content").innerHTML = tasks.length
      ? `<div class="list"><div class="list-row list-head"><span>Ticket</span><span>Title</span><span>Status</span><span>Owner</span><span>Priority</span></div>${tasks.map((t) => `<div class="list-row" role="button" tabindex="0" data-task="${esc(t.id)}"><span class="ticket-id">${esc(t.id)}</span><strong>${esc(t.title)}</strong><span>${statuses[t.status]}</span><span>${esc(t.assignee || "Unassigned")}</span>${priority(t.priority)}</div>`).join("")}</div>`
      : empty(
          "No tickets found",
          "Try another search or add a ticket.",
          "New ticket",
          "task-new",
        );
  } else if (state.view === "projects") {
    const projects = state.projects.filter(
      (p) => (state.archived || !p.archived) && matches(p),
    );
    $("#content").innerHTML =
      `<label class="archive-toggle"><input type="checkbox" id="show-archived" ${state.archived ? "checked" : ""}> Show archived projects</label><div class="project-list">${projects.map((p) => `<div class="project-row"><div><h2><a href="${link("board", p.id)}">${esc(p.name)}</a>${p.archived ? ' <span class="label">Archived</span>' : ""}</h2><p>${esc(p.objective)}</p><small class="muted">${state.tasks.filter((t) => t.project_id === p.id && !["done", "canceled"].includes(t.status)).length} open tickets · ${state.documents.filter((d) => d.project_id === p.id && !d.archived).length} docs</small></div><div class="row-actions"><button data-project-edit="${esc(p.id)}">Edit</button><a href="${link("board", p.id)}">Open ↗</a></div></div>`).join("")}</div>${!projects.length ? empty("Your projects start here", "Give your team a place to collect work.", "New project", "project-new") : ""}`;
  } else if (state.view === "docs") {
    const docs = state.documents.filter(
      (d) =>
        (!state.project || d.project_id === state.project) &&
        (!d.archived || state.archived) &&
        matches(d),
    );
    $("#content").innerHTML =
      `<label class="archive-toggle"><input type="checkbox" id="show-archived" ${state.archived ? "checked" : ""}> Show archived documents</label><div class="project-list">${docs.map((d) => `<div class="project-row"><div><h2><a href="${link("docs", state.project, { doc: d.id })}">${esc(d.title)}</a>${d.archived ? ' <span class="label">Archived</span>' : ""}</h2><p>${esc(state.projects.find((p) => p.id === d.project_id)?.name || "Workspace")} · Updated ${time(d.updated_at)} · v${d.version}</p></div><button data-doc="${esc(d.id)}">Read ↗</button></div>`).join("")}</div>${!docs.length ? empty("A little context goes a long way", "Write a plan, record a decision, or share a useful note.", "New document", "doc-new") : ""}`;
  } else {
    const all = scopedTasks();
    $("#content").innerHTML =
      `<div class="overview"><div class="overview-stats"><div><strong>${all.filter((t) => !["done", "canceled"].includes(t.status)).length}</strong><span>Open tickets</span></div><div><strong>${all.filter((t) => t.status === "done").length}</strong><span>Shipped</span></div><div><strong>${state.documents.filter((d) => d.project_id === state.project && !d.archived).length}</strong><span>Documents</span></div></div><h2>Objective</h2><p>${esc(project?.objective || "")}</p><h2>Repository</h2><p>${safeLink(project?.repository_url) || '<span class="muted">No repository added</span>'}</p><h2>Default branch</h2><p>${esc(project?.default_branch || "main")}</p><h2>Project ID</h2><code>${esc(project?.id || "")}</code>${project?.archived ? '<p class="muted">This project is archived.</p>' : ""}</div>`;
  }
  $("#summary").textContent =
    `${scopedTasks().length} tickets · ${state.projects.filter((p) => !p.archived).length} projects`;
}
function empty(title, text, action, name) {
  return `<div class="empty"><h2>${esc(title)}</h2><p>${esc(text)}</p><button class="primary" data-action="${name}">${action}</button></div>`;
}
function safeLink(url, title = url) {
  try {
    const parsed = new URL(url);
    if (["http:", "https:"].includes(parsed.protocol))
      return `<a href="${esc(parsed.href)}" target="_blank" rel="noopener noreferrer">${esc(title)}</a>`;
  } catch {}
  return esc(title || "");
}
function markdown(text) {
  // Escape first; support a small, safe Markdown subset with no raw HTML or embeds.
  const inline = (text) =>
    esc(text)
      .replace(/`([^`]+)`/g, "<code>$1</code>")
      .replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>")
      .replace(/\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)/g, (_, t, url) =>
        safeLink(url.replace(/&amp;/g, "&"), t.replace(/&amp;/g, "&")),
      );
  let out = "",
    code = false,
    buffer = [],
    list = false;
  for (const line of text.split("\n")) {
    if (line.startsWith("```")) {
      if (list) {
        out += "</ul>";
        list = false;
      }
      if (code) {
        out += `<pre><code>${esc(buffer.join("\n"))}</code></pre>`;
        buffer = [];
      }
      code = !code;
      continue;
    }
    if (code) {
      buffer.push(line);
      continue;
    }
    const bullet = line.match(/^[-*] (.*)$/);
    if (bullet) {
      if (!list) {
        out += "<ul>";
        list = true;
      }
      out += `<li>${inline(bullet[1])}</li>`;
      continue;
    }
    if (list) {
      out += "</ul>";
      list = false;
    }
    const heading = line.match(/^(#{1,3}) (.*)$/);
    out += heading
      ? `<h${heading[1].length}>${inline(heading[2])}</h${heading[1].length}>`
      : line.startsWith("> ")
        ? `<blockquote>${inline(line.slice(2))}</blockquote>`
        : line
          ? `<p>${inline(line)}</p>`
          : "";
  }
  if (code) out += `<pre><code>${esc(buffer.join("\n"))}</code></pre>`;
  if (list) out += "</ul>";
  return out || '<p class="muted">Nothing written yet.</p>';
}
async function refresh() {
  if (loading) return;
  loading = true;
  try {
    const data = await api("/api/workspace");
    Object.assign(state, data);
    $("#connection").classList.add("online");
    $("#connection").title = "Connected";
    render();
  } catch (e) {
    $("#connection").classList.remove("online");
    $("#connection").title = e.message;
    $("#summary").textContent = "Offline · Changes have not been saved";
    toast(e.message);
  } finally {
    loading = false;
  }
}
function show(kind, value, html) {
  current = { kind, value };
  dirty = false;
  ticketDirty = false;
  $("#editor-content").innerHTML = html;
  if (!editor.open) editor.showModal();
  $("#editor-content").scrollTop = 0;
  editor.scrollTop = 0;
  setTimeout(
    () => $("input:not([type=hidden]),textarea,button", editor)?.focus(),
    20,
  );
}
function editorHeader(title) {
  return `<div class="editor-header"><h2 id="editor-heading">${esc(title)}</h2><div class="editor-actions">${current?.value?.id && current.kind !== "project" ? '<button class="quiet" data-action="copy-link">Copy link</button>' : ""}<button class="icon-button" data-action="close" aria-label="Close editor">×</button></div></div>`;
}
function footer(label = "Save changes") {
  return `<p class="form-error" role="alert"></p><div class="form-footer"><button class="primary" type="submit">${label}</button><button type="button" class="quiet" data-action="close">Cancel</button><button type="button" class="quiet" data-action="reload-record">Reload latest</button></div>`;
}
function close(force = false) {
  if (!force && dirty && !confirm("Discard unsaved changes?")) return false;
  editor.close();
  current = null;
  dirty = false;
  const params = new URLSearchParams(location.hash.slice(1));
  params.delete("task");
  params.delete("doc");
  history.replaceState(null, "", "#" + params);
  return true;
}
function openProject(value = null) {
  current = { kind: "project", value };
  show(
    "project",
    value,
    `${editorHeader(value ? "Edit project" : "New project")}<div class="editor-body"><form id="project-form">${field("Project name", "name", value?.name || "", "text", 'required maxlength="200"')}${!value ? field("Project ID (optional)", "id", "", "text", 'placeholder="Auto-generated" pattern="[a-zA-Z0-9][a-zA-Z0-9_-]{0,79}"') : ""}<label class="field">Objective<textarea name="objective" required>${esc(value?.objective || "")}</textarea></label>${field("Repository URL", "repository_url", value?.repository_url || "")}${field("Default branch", "default_branch", value?.default_branch || "main", "text", "required")}${value ? `<label class="archive-toggle"><input name="archived" type="checkbox" ${value.archived ? "checked" : ""}> Archived</label>` : ""}${footer(value ? "Save project" : "Create project")}</form></div>`,
  );
}
function criterion(c = { text: "", met: false, evidence: "" }) {
  return `<div class="check-row"><div class="check-top"><input type="checkbox" class="criterion-met" aria-label="Criterion met" ${c.met ? "checked" : ""}><input class="criterion-text" type="text" required placeholder="Acceptance criterion" value="${esc(c.text)}"><button type="button" class="remove-row" data-remove-row aria-label="Remove criterion">×</button></div><input class="criterion-evidence" placeholder="Evidence (required when met)" aria-label="Criterion evidence" value="${esc(c.evidence)}"></div>`;
}
function testcase(
  t = { name: "", steps: "", expected: "", result: "pending", evidence: "" },
) {
  return `<div class="test-row"><div class="check-top"><input class="test-name" required placeholder="Test name" aria-label="Test name" value="${esc(t.name)}"><select class="test-result" aria-label="Test result">${["pending", "passed", "failed"].map((r) => option(r, r, t.result)).join("")}</select><button type="button" class="remove-row" data-remove-row aria-label="Remove test">×</button></div><div class="form-grid"><input class="test-steps" required placeholder="Steps" aria-label="Test steps" value="${esc(t.steps)}"><input class="test-expected" required placeholder="Expected result" aria-label="Expected result" value="${esc(t.expected)}"></div><input class="test-evidence" placeholder="Evidence (required for passed or failed)" aria-label="Test evidence" value="${esc(t.evidence)}"></div>`;
}
function activity(value, all = false) {
  const events = [...value.history].reverse();
  return `<div class="activity"><h3>Activity <span class="muted">· ${events.length}</span></h3>${(all ? events : events.slice(0, 35)).map((e) => `<div class="activity-item"><time>${time(e.at)}</time><strong>${esc(e.actor)}</strong> <span class="muted">${esc(e.action)} · v${e.version}</span>${e.action === "commented" ? `<p>${esc(e.details.body)}</p>` : `<details><summary>View changes</summary><pre>${esc(JSON.stringify(e.details, null, 2))}</pre></details>`}</div>`).join("")}${events.length > 35 && !all ? '<button data-action="all-activity" class="quiet">Show all activity</button>' : ""}</div>`;
}
async function openTask(id, targetStatus = null) {
  try {
    if (current && dirty && !close()) return;
    const t =
      typeof id === "object"
        ? id
        : id
          ? await api("/api/tasks/" + encodeURIComponent(id))
          : null;
    const value = t || {
      project_id: state.project || state.projects.find((p) => !p.archived)?.id,
      title: "",
      description: "",
      status: "todo",
      role: "Worker",
      assignee: "human",
      priority: "medium",
      labels: [],
      depends_on: [],
      done_criteria: [
        { text: "Work meets the description", met: false, evidence: "" },
      ],
      test_cases: [
        {
          name: "Verify outcome",
          steps: "Check the completed work",
          expected: "Meets the description",
          result: "pending",
          evidence: "",
        },
      ],
    };
    current = { kind: "task", value: t };
    show(
      "task",
      t,
      `${editorHeader(t ? t.id : "New ticket")}<div class="editor-body"><form id="task-form"><label class="field title">Title<input name="title" required maxlength="500" placeholder="What needs to happen?" value="${esc(value.title)}"></label>${
        !t
          ? `<div class="form-grid"><label class="field">Project<select name="project_id" required>${state.projects
              .filter((p) => !p.archived)
              .map((p) => option(p.id, p.name, value.project_id))
              .join(
                "",
              )}</select></label>${field("Ticket ID (optional)", "id", "", "text", 'placeholder="Auto-generated" pattern="[a-zA-Z0-9][a-zA-Z0-9_-]{0,79}"')}</div>`
          : ""
      }<label class="field">Description<textarea name="description" required placeholder="Context, scope, and what good looks like…">${esc(value.description)}</textarea></label><div class="form-grid"><label class="field">Status<select name="status">${Object.entries(
        statuses,
      )
        .map(([v, n]) => option(v, n, targetStatus || value.status))
        .join(
          "",
        )}</select></label><label class="field">Priority<select name="priority">${priorities.map((v) => option(v, v, value.priority || "medium")).join("")}</select></label>${field("Owner", "assignee", value.assignee || "human", "text", 'required placeholder="human or Worker@node" list="owners"')}${field("Due date", "due_date", value.due_date || "", "date")}${field("Labels (comma-separated)", "labels", (value.labels || []).join(", "))}<label class="field">Agent role<select name="role">${["Worker", "TechMaster", "ProductMaster", "CorporateFixer", "Seeker", "Hunter"].map((v) => option(v, v, value.role)).join("")}</select></label>${field("Reviewer (optional agent@host)", "reviewer", value.reviewer || "")}${field("Parent ticket ID", "parent_id", value.parent_id || "")}${field("Dependencies (comma-separated IDs)", "depends_on", (value.depends_on || []).join(", "))}</div><p class="form-note">Human-owned tickets stay on this board. Assign an agent and move to To do to hand off execution.${value.lease ? " Changing execution scope or status will pause the active agent and revoke its lease." : ""}</p><label class="field">Progress / handoff<textarea name="progress">${esc(value.progress || "")}</textarea></label><div><div class="section-heading"><h3>Acceptance criteria</h3><button type="button" class="quiet" data-action="add-criterion">+ Add criterion</button></div><div id="criteria">${value.done_criteria.map(criterion).join("")}</div></div><div><div class="section-heading"><h3>Test cases</h3><button type="button" class="quiet" data-action="add-test">+ Add test</button></div><div id="tests">${value.test_cases.map(testcase).join("")}</div></div><p class="form-note">Moving to Done requires explicit evidence for every criterion and passing test.</p>${footer(t ? "Save ticket" : "Create ticket")}</form>${t ? `<div class="activity"><h3>Conversation</h3><form id="comment-form"><label class="field">Add a comment<textarea name="body" required placeholder="Share an update or ask a question…"></textarea></label><div><button type="submit">Post as human</button></div><p class="form-error" role="alert"></p></form></div>${activity(t)}` : ""}</div>`,
    );
    if (targetStatus) {
      dirty = true;
    }
  } catch (e) {
    toast(e.message);
  }
}
async function openDoc(id = null) {
  try {
    if (current && dirty && !close()) return;
    const doc = id
      ? await api("/api/documents/" + encodeURIComponent(id))
      : null;
    current = { kind: "document", value: doc };
    show(
      "document",
      doc,
      `${editorHeader(doc ? "Document · v" + doc.version : "New document")}<div class="editor-body"><form id="doc-form"><label class="field title">Title<input name="title" required maxlength="500" placeholder="Untitled document" value="${esc(doc?.title || "")}"></label>${!doc ? `<p class="form-note">Shared workspace document. Project specifications and notes belong in the project repository.</p>` : `<p class="document-meta">${esc(state.projects.find((p) => p.id === doc.project_id)?.name || "Workspace")} · Updated ${time(doc.updated_at)} by human</p>`}<div class="tabs"><button type="button" class="quiet" data-action="doc-write">Write</button><button type="button" class="quiet" data-action="doc-preview">Preview</button></div><label class="field" id="doc-write">Markdown<textarea class="doc-body" name="body" placeholder="# A shared starting point\n\nWrite something useful…">${esc(doc?.body || "")}</textarea></label><div class="doc-preview" id="doc-preview" hidden></div>${doc ? `<label class="archive-toggle"><input name="archived" type="checkbox" ${doc.archived ? "checked" : ""}> Archived</label>` : ""}${footer(doc ? "Save document" : "Create document")}</form>${
        doc
          ? `<div class="revisions"><h3>Revision history</h3><label class="field">Revision<select id="revision">${[
              ...doc.history,
            ]
              .reverse()
              .map((e) =>
                option(
                  String(e.version),
                  `v${e.version} · ${time(e.at)} · ${e.actor}`,
                  String(doc.version),
                ),
              )
              .join(
                "",
              )}</select></label><pre class="revision-preview" id="revision-body">${esc(doc.body)}</pre><button class="quiet" data-action="restore-revision">Use this revision as draft</button></div>`
          : ""
      }</div>`,
    );
  } catch (e) {
    toast(e.message);
  }
}
async function saveForm(form) {
  const button = $("[type=submit]", form),
    error = $(".form-error", form);
  button.disabled = true;
  error.textContent = "";
  try {
    const values = Object.fromEntries(new FormData(form));
    if (form.getAttribute("id") === "project-form") {
      const data = {
        name: values.name,
        objective: values.objective,
        repository_url: values.repository_url,
        default_branch: values.default_branch,
      };
      if (current.value) {
        data.expected_version = current.value.version;
        data.archived = !!$("[name=archived]", form)?.checked;
        await api("/api/workspace/projects/" + current.value.id, "PATCH", data);
      } else {
        data.id = values.id || uid("project");
        await api("/api/workspace/projects", "POST", data);
        state.project = data.id;
      }
    } else if (form.getAttribute("id") === "task-form") {
      const data = {
        title: values.title,
        description: values.description,
        status: values.status,
        priority: values.priority,
        assignee: values.assignee || "human",
        role: values.role,
        reviewer: values.reviewer || null,
        labels: values.labels
          .split(",")
          .map((s) => s.trim())
          .filter(Boolean),
        due_date: values.due_date || null,
        parent_id: values.parent_id || null,
        depends_on: values.depends_on
          .split(",")
          .map((s) => s.trim())
          .filter(Boolean),
        progress: values.progress,
        done_criteria: $$(".check-row", form).map((row) => ({
          text: $(".criterion-text", row).value,
          met: $(".criterion-met", row).checked,
          evidence: $(".criterion-evidence", row).value,
        })),
        test_cases: $$(".test-row", form).map((row) => ({
          name: $(".test-name", row).value,
          steps: $(".test-steps", row).value,
          expected: $(".test-expected", row).value,
          result: $(".test-result", row).value,
          evidence: $(".test-evidence", row).value,
        })),
      };
      if (!data.done_criteria.length || !data.test_cases.length)
        throw new Error(
          "Include at least one acceptance criterion and test case.",
        );
      if (current.value) {
        // Send only real changes so metadata edits do not revoke an active lease.
        const old = current.value;
        for (const key of Object.keys(data))
          if (
            JSON.stringify(data[key]) ===
            JSON.stringify(
              old[key] ??
                {
                  priority: "medium",
                  labels: [],
                  due_date: null,
                  reviewer: null,
                  parent_id: null,
                }[key],
            )
          )
            delete data[key];
        if (!Object.keys(data).length) {
          close(true);
          return;
        }
        data.expected_version = old.version;
        await api("/api/workspace/tasks/" + old.id, "PATCH", data);
      } else {
        if (data.status === "done")
          throw new Error(
            "Create the ticket first, then record completion evidence.",
          );
        if (
          data.done_criteria.some((c) => c.met) ||
          data.test_cases.some((t) => t.result !== "pending")
        )
          throw new Error(
            "Create the ticket with pending checks, then record execution evidence.",
          );
        await api("/api/workspace/tasks", "POST", {
          ...data,
          id: values.id || uid("ticket"),
          project_id: values.project_id,
        });
      }
    } else if (form.getAttribute("id") === "comment-form") {
      if (
        ticketDirty &&
        !confirm(
          "Posting a comment will reload this ticket and discard unsaved ticket edits. Continue?",
        )
      )
        return;
      const value = await api(
        "/api/workspace/tasks/" + current.value.id + "/comments",
        "POST",
        { expected_version: current.value.version, body: values.body },
      );
      dirty = false;
      await openTask(value.id);
      await refresh();
      toast("Comment posted as human");
      return;
    } else if (form.getAttribute("id") === "doc-form") {
      const data = { title: values.title, body: values.body };
      if (current.value) {
        data.expected_version = current.value.version;
        data.archived = !!$("[name=archived]", form)?.checked;
        await api(
          "/api/workspace/documents/" + current.value.id,
          "PATCH",
          data,
        );
      } else
        await api("/api/workspace/documents", "POST", {
          ...data,
          id: uid("doc"),
          project_id: null,
        });
    }
    if (form.getAttribute("id") === "doc-form") {
      state.project = "";
      state.view = "docs";
    }
    close(true);
    await refresh();
    history.replaceState(null, "", link(state.view, state.project));
    toast("Saved as human");
  } catch (e) {
    error.textContent = e.message;
  } finally {
    button.disabled = false;
  }
}
async function moveTask(id, status) {
  const value = await api("/api/tasks/" + encodeURIComponent(id));
  if (value.status === status) return;
  if (
    status === "done" &&
    (!value.done_criteria.every((c) => c.met && c.evidence) ||
      !value.test_cases.every((t) => t.result === "passed" && t.evidence))
  ) {
    await openTask(id, "done");
    toast("Add acceptance and test evidence before saving Done.");
    return;
  }
  if (
    value.lease &&
    !confirm("This will stop the active agent’s lease. Move this ticket?")
  )
    return;
  await api("/api/workspace/tasks/" + encodeURIComponent(id), "PATCH", {
    expected_version: value.version,
    status,
  });
  await refresh();
  toast(`Moved to ${statuses[status]} as human`);
}
async function route() {
  const p = new URLSearchParams(location.hash.slice(1));
  if (editor.open && dirty && !close()) {
    history.replaceState(
      null,
      "",
      link(
        state.view,
        state.project,
        current?.kind === "task" ? { task: current.value?.id || "" } : {},
      ),
    );
    return;
  }
  state.project = p.get("project") || "";
  state.view = ["board", "list", "projects", "docs", "overview"].includes(
    p.get("view"),
  )
    ? p.get("view")
    : "board";
  render();
  if (p.get("task")) await openTask(p.get("task"));
  else if (p.get("doc")) await openDoc(p.get("doc"));
  else if (editor.open) close(true);
}
async function action(name) {
  if (name === "close") return close();
  if (name === "task-new") {
    if (!state.projects.some((p) => !p.archived)) {
      toast("Create a project first.");
      return openProject();
    }
    return openTask(null);
  }
  if (name === "project-new") return openProject();
  if (name === "project-edit")
    return openProject(await api("/api/projects/" + state.project));
  if (name === "doc-new") return openDoc();
  if (name === "add-criterion") {
    $("#criteria").insertAdjacentHTML("beforeend", criterion());
    dirty = true;
  }
  if (name === "add-test") {
    $("#tests").insertAdjacentHTML("beforeend", testcase());
    dirty = true;
  }
  if (name === "all-activity") {
    $(".activity:last-child", editor).outerHTML = activity(current.value, true);
  }
  if (name === "reload-record") {
    const { kind, value } = current;
    if (!value) return;
    if (dirty && !confirm("Discard your draft and reload the latest version?"))
      return;
    dirty = false;
    if (kind === "task") await openTask(value.id);
    else if (kind === "document") await openDoc(value.id);
    else openProject(await api("/api/projects/" + value.id));
  }
  if (name === "doc-preview") {
    $("#doc-preview").innerHTML = markdown($("[name=body]", editor).value);
    $("#doc-preview").hidden = false;
    $("#doc-write").hidden = true;
  }
  if (name === "doc-write") {
    $("#doc-write").hidden = false;
    $("#doc-preview").hidden = true;
  }
  if (name === "restore-revision") {
    const e = current.value.history.find(
      (e) => String(e.version) === $("#revision").value,
    );
    $("[name=body]", editor).value = e.details.body;
    $("[name=title]", editor).value = e.details.title;
    dirty = true;
    action("doc-write");
    toast("Revision loaded into draft. Save to create a new revision.");
  }
  if (name === "copy-link") {
    const url =
      location.origin +
      "/" +
      link(current.kind === "document" ? "docs" : state.view, state.project, {
        [current.kind === "document" ? "doc" : "task"]: current.value.id,
      });
    try {
      if (navigator.clipboard) await navigator.clipboard.writeText(url);
      else throw new Error();
      toast("Link copied");
    } catch {
      prompt("Copy this link", url);
    }
  }
}
document.addEventListener("click", async (e) => {
  try {
    const el = e.target.closest(
      "[data-action],[data-task],[data-project-edit],[data-doc],[data-new-status],[data-remove-row]",
    );
    if (!el) return;
    if (el.hasAttribute("data-action")) await action(el.dataset.action);
    else if (el.hasAttribute("data-task"))
      location.hash = link(state.view, state.project, {
        task: el.dataset.task,
      });
    else if (el.hasAttribute("data-project-edit"))
      openProject(await api("/api/projects/" + el.dataset.projectEdit));
    else if (el.hasAttribute("data-doc"))
      location.hash = link("docs", state.project, { doc: el.dataset.doc });
    else if (el.hasAttribute("data-new-status"))
      await openTask(null, el.dataset.newStatus);
    else if (el.hasAttribute("data-remove-row")) {
      el.closest(".check-row,.test-row").remove();
      dirty = true;
    }
  } catch (error) {
    toast(error.message);
  }
});
document.addEventListener("submit", (e) => {
  if (editor.contains(e.target)) {
    e.preventDefault();
    saveForm(e.target);
  }
});
editor.addEventListener("input", (e) => {
  if (e.target.id === "revision") return;
  dirty = true;
  if (e.target.closest("#task-form")) ticketDirty = true;
});
editor.addEventListener("change", (e) => {
  if (e.target.id === "revision") {
    const h = current.value.history.find(
      (v) => String(v.version) === e.target.value,
    );
    $("#revision-body").textContent = h.details.body;
  } else {
    dirty = true;
    if (e.target.closest("#task-form")) ticketDirty = true;
  }
});
editor.addEventListener("cancel", (e) => {
  e.preventDefault();
  close();
});
for (const [id, key] of [
  ["search", "query"],
  ["priority-filter", "priority"],
  ["owner-filter", "owner"],
  ["label-filter", "label"],
])
  $("#" + id).addEventListener(
    id === "priority-filter" ? "change" : "input",
    (e) => {
      state[key] = e.target.value;
      render();
    },
  );
document.addEventListener("change", (e) => {
  if (e.target.id === "show-archived") {
    state.archived = e.target.checked;
    render();
  }
});
$("#clear-filters").onclick = () => {
  state.query = state.priority = state.owner = state.label = "";
  for (const id of [
    "search",
    "priority-filter",
    "owner-filter",
    "label-filter",
  ])
    $("#" + id).value = "";
  render();
};
$("#refresh").onclick = refresh;
$("#new-task").onclick = () => action("task-new");
$("#add-project").onclick = () => action("project-new");
document.addEventListener("keydown", (e) => {
  if (["INPUT", "TEXTAREA", "SELECT"].includes(e.target.tagName) || editor.open)
    return;
  if (e.key === "/") {
    e.preventDefault();
    $("#search").focus();
  }
  if (e.key.toLowerCase() === "n" && !e.metaKey && !e.ctrlKey) {
    e.preventDefault();
    action("task-new");
  }
  if (["Enter", " "].includes(e.key) && e.target.matches("[data-task]")) {
    e.preventDefault();
    e.target.click();
  }
});
document.addEventListener("dragstart", (e) => {
  const card = e.target.closest("[data-task]");
  if (!card) return;
  e.dataTransfer.setData("text/plain", card.dataset.task);
  e.dataTransfer.effectAllowed = "move";
  card.classList.add("dragging");
});
document.addEventListener("dragend", () =>
  $$(".dragging,.drag-over").forEach((e) =>
    e.classList.remove("dragging", "drag-over"),
  ),
);
document.addEventListener("dragover", (e) => {
  const c = e.target.closest(".column");
  if (c) {
    e.preventDefault();
    c.classList.add("drag-over");
  }
});
document.addEventListener("dragleave", (e) =>
  e.target.closest(".column")?.classList.remove("drag-over"),
);
document.addEventListener("drop", async (e) => {
  const col = e.target.closest(".column");
  if (!col) return;
  e.preventDefault();
  col.classList.remove("drag-over");
  try {
    await moveTask(e.dataTransfer.getData("text/plain"), col.dataset.status);
  } catch (err) {
    toast(err.message);
  }
});
window.addEventListener("hashchange", route);
window.addEventListener("beforeunload", (e) => {
  if (dirty) {
    e.preventDefault();
    e.returnValue = "";
  }
});
applyTheme();
await refresh();
await route();
setInterval(() => {
  if (!document.hidden && !document.querySelector(".dragging")) refresh();
}, 10000);
