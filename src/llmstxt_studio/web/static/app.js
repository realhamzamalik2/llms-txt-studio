"use strict";
const $ = (id) => document.getElementById(id);

/** Build an element. Text always goes in as text, never as HTML. */
function el(tag, props = {}, ...kids) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(props)) {
    if (key === "class") node.className = value;
    else if (key.startsWith("on")) node.addEventListener(key.slice(2), value);
    else node.setAttribute(key, value);
  }
  node.append(...kids.filter((k) => k !== null && k !== undefined));
  return node;
}
const level = (score) => (score >= 80 ? "" : score >= 55 ? "mid" : "low");
const count = (n, one, many) => `${n.toLocaleString("en")} ${n === 1 ? one : many}`;

function meter(score) {
  const fill = el("u");
  fill.style.width = `${score ?? 0}%`;
  return el("i", {}, fill);
}

function save(name, text) {
  const link = el("a", { href: URL.createObjectURL(new Blob([text], { type: "text/plain" })), download: name });
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 1000);
}

/** Start a job and follow its progress, one JSON object per line. */
async function run(path, body, status, button) {
  button.disabled = true;
  status.className = "status";
  status.textContent = "Starting";
  try {
    const reply = await fetch(path, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
    if (!reply.ok) throw new Error(`The app answered HTTP ${reply.status}`);
    const reader = reply.body.pipeThrough(new TextDecoderStream()).getReader();
    let rest = "";
    let result = null;
    for (;;) {
      const { value, done } = await reader.read();
      rest += value || "";
      const lines = rest.split("\n");
      rest = lines.pop();
      for (const line of lines.filter(Boolean)) {
        const event = JSON.parse(line);
        if (event.error) throw new Error(event.error);
        if (event.progress) status.textContent = event.progress;
        if (event.result) result = event.result;
      }
      if (done) break;
    }
    status.textContent = "";
    return result;
  } catch (error) {
    status.className = "status bad";
    status.textContent = error.message;
    return null;
  } finally {
    button.disabled = false;
  }
}
const post = (path, body) =>
  fetch(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) })
    .then((r) => r.json());

/* Tabs */
function open(name) {
  for (const tab of document.querySelectorAll(".top nav button")) {
    const on = tab.id === `tab-${name}`;
    tab.setAttribute("aria-selected", on);
    $(tab.id.slice(4)).hidden = !on;
  }
}
document.querySelectorAll(".top nav button").forEach((t) => t.addEventListener("click", () => open(t.id.slice(4))));
function openPane(name) {
  for (const tab of document.querySelectorAll(".switch button")) {
    const on = tab.dataset.pane === name;
    tab.setAttribute("aria-selected", on);
    $(`pane-${tab.dataset.pane}`).hidden = !on;
  }
}
document.querySelectorAll(".switch button").forEach((t) => t.addEventListener("click", () => openPane(t.dataset.pane)));

/* Help: a small pop-up for anything with data-tip, and the "How it works" window */
const SCORE_TIPS = {
  format: "Does the file follow the llms.txt rules? 30% of the score.",
  links: "How many of the opened links work? 30% of the score.",
  usefulness: "Do links have clear notes, is the size right, and does the Agent Test find the pages? 40% of the score.",
};
let tipTimer = 0;
let tipFor = null;
function hideTip() {
  clearTimeout(tipTimer);
  tipFor?.removeAttribute("aria-describedby");
  tipFor = null;
  $("tip").hidden = true;
}
function showTip(node) {
  hideTip();
  const tip = $("tip");
  tipFor = node;
  tip.textContent = node.dataset.tip;
  tip.hidden = false;
  node.setAttribute("aria-describedby", "tip");
  const at = node.getBoundingClientRect();
  const below = at.bottom + 8 + tip.offsetHeight <= innerHeight;
  tip.style.left = `${Math.max(8, Math.min(at.left, innerWidth - tip.offsetWidth - 8))}px`;
  tip.style.top = `${below ? at.bottom + 8 : Math.max(8, at.top - tip.offsetHeight - 8)}px`;
}
document.addEventListener("mouseover", (e) => {
  const node = e.target.closest("[data-tip]");
  if (!node || node === tipFor || node.contains(e.relatedTarget)) return;
  hideTip();
  tipTimer = setTimeout(() => showTip(node), 350);
});
document.addEventListener("mouseout", (e) => {
  const node = e.target.closest("[data-tip]");
  if (node && !node.contains(e.relatedTarget)) hideTip();
});
document.addEventListener("focusin", (e) => {
  if (e.target.matches("[data-tip]:focus-visible")) showTip(e.target);
});
document.addEventListener("focusout", hideTip);
document.addEventListener("click", hideTip);
document.addEventListener("scroll", hideTip, true);
document.addEventListener("keydown", (e) => { if (e.key === "Escape") hideTip(); });
$("help-open").addEventListener("click", () => $("help").showModal());
$("help").addEventListener("click", (e) => { if (e.target === $("help")) $("help").close(); });

/* Validate */
let report = null;
let working = ""; // the text on screen, after any repairs

function showCode(text, issues) {
  const worst = {};
  for (const i of issues) if (i.line && !worst[i.line]) worst[i.line] = i.severity;
  $("v-code").replaceChildren(...text.replace(/\n$/, "").split(/\r?\n/).map((line, n) => {
    const row = el("li", { "data-n": n + 1, class: worst[n + 1] || "" });
    const kind = /^#/.test(line) ? "h" : /^>/.test(line) ? "q" : "";
    const parts = !kind && line.match(/^(\s*[-*+] \[.*?\]\([^)]*\))(.*)$/);
    row.append(parts ? el("span", {}, parts[1], el("span", { class: "n" }, parts[2])) : el("span", { class: kind }, line));
    return row;
  }));
}
function jump(line) {
  const list = $("v-code");
  const row = list.children[line - 1];
  if (!row) return;
  list.querySelector(".here")?.classList.remove("here");
  row.classList.add("here");
  list.scrollTop = row.offsetTop - list.offsetTop - list.clientHeight / 3;
}
const issueRow = (i, onclick) => el("button", { class: "issue", type: "button", onclick },
  el("em", { class: i.severity }, i.severity[0].toUpperCase() + i.severity.slice(1)),
  el("small", {}, i.line ? `Line ${i.line}` : "Whole file"),
  el("p", {}, i.message), el("p", {}, i.fix));

function showAgent(test) {
  const pane = $("pane-agent");
  if (!test || !test.questions.length) {
    pane.replaceChildren(el("p", { class: "lead" }, test && test.repeated.length ? "No topics to test. The linked pages only share the same headings." : "No topics to test. The linked pages could not be read or have no subheadings."));
    return "Agent Test";
  }
  const found = test.questions.filter((q) => q.found).length;
  pane.replaceChildren(
    el("p", { class: "lead" }, el("b", {}, `${found} of ${test.questions.length}`), " topics found",
      el("span", {}, `Each topic is a heading from a linked page. Can the right page be picked in three tries, from this file alone? Picked by ${test.method}.`),
      test.caution ? el("span", {}, test.caution) : "",
      test.repeated.length ? el("span", {}, `Skipped, because several pages share them: ${test.repeated.slice(0, 5).join(", ")}${test.repeated.length > 5 ? " and more" : ""}.`) : ""),
    ...[...test.questions].sort((a, b) => a.found - b.found).map((q) =>
      el("button", { class: "topic", type: "button", onclick: () => jump(q.line) },
        el("em", { class: q.found ? "yes" : "" }, q.found ? "Found" : "Missed"),
        el("span", {}, q.topic, el("small", {}, q.found
          ? `${q.expected_title}, pick ${q.rank}`
          : `On "${q.expected_title}".` + (q.missing_words.length ? ` Its entry never says: ${q.missing_words.join(", ")}` : " Other entries match better."))))));
  return `Agent Test ${found}/${test.questions.length}`;
}
function showDrift(d) {
  const pane = $("pane-drift");
  if (!d) {
    pane.replaceChildren(el("p", { class: "lead" }, "No sitemap pages could be read for this file. The site may have no sitemap, or a very large one."));
    return;
  }
  const list = (title, urls) => urls.length
    ? [el("h3", {}, title), el("ul", {}, ...urls.slice(0, 40).map((u) => el("li", {}, u)), ...(urls.length > 40 ? [el("li", {}, `and ${urls.length - 40} more`)] : []))]
    : [];
  pane.replaceChildren(
    el("p", { class: "lead" }, el("b", {}, `${d.listed} of ${d.sitemap_pages}`), " sitemap pages are listed",
      el("span", {}, "A short file should not list everything. Use this to spot new pages you want in, and old ones to remove.")),
    ...list("Listed here but not in the sitemap", d.not_in_sitemap), ...list("In the sitemap but not listed", d.not_in_file));
}
function showReport(r) {
  report = r;
  working = r.text;
  const s = r.scores;
  const names = { format: "Format", links: "Links", usefulness: "Usefulness" };
  $("v-scores").replaceChildren(
    el("div", { class: "overall" }, String(s.overall), el("small", {}, " / 100")),
    ...Object.entries(names).map(([key, name]) => el("div", { class: `meter ${level(s[key])}`, tabindex: "0", "data-tip": SCORE_TIPS[key] },
      el("div", {}, name, el("b", {}, s[key] === null ? "Not checked" : String(s[key]))), meter(s[key]))),
    el("div", { class: "total" }, `${count(r.links, "link", "links")}, about ${r.tokens.toLocaleString("en")} tokens`,
      el("br"), r.links_checked ? `${r.links_ok} of ${r.links_checked} opened links work` : "No links opened",
      ...(r.usefulness_partial ? [el("br"), "Usefulness does not include the Agent Test"] : [])));
  $("v-file").textContent = r.url || "Pasted text";
  $("v-changes").hidden = true;
  $("v-fix").disabled = !r.found;
  $("v-notes").disabled = !r.found || r.described === r.links;
  showCode(r.text, r.issues);
  $("pane-issues").replaceChildren(...(r.issues.length
    ? r.issues.map((i) => issueRow(i, () => jump(i.line)))
    : [el("p", { class: "lead" }, "No problems found.")]));
  const tabs = document.querySelectorAll(".switch button");
  tabs[0].textContent = `Issues ${r.issues.length}`;
  tabs[1].textContent = showAgent(r.agent_test);
  showDrift(r.drift);
  openPane("issues");
  $("v-result").hidden = false;
}
async function validate(target, text = "") {
  $("v-result").hidden = true;
  const r = await run("/api/validate", { target, text }, $("v-status"), document.querySelector("#validate-form .go"));
  if (r) showReport(r);
}
$("validate-form").addEventListener("submit", (e) => { e.preventDefault(); validate($("v-target").value); });
/** Show changed text with a summary on top. The next repair starts from this text. */
function showChange(title, details, text) {
  working = text;
  const box = $("v-changes");
  box.hidden = false;
  box.replaceChildren(el("b", {}, title), el("ul", {}, ...details.map((d) => el("li", {}, d))),
    el("div", { class: "tools" }, el("button", { type: "button", onclick: () => save("llms.txt", working) }, "Download this version"),
      el("button", { type: "button", onclick: () => validate(report.url, working) }, "Check this version")));
  showCode(text, []);
  $("v-code").scrollTop = 0;
}
$("v-fix").addEventListener("click", async () => {
  const fixed = await post("/api/fix", { text: working, site: report.url });
  $("v-fix").disabled = true;
  if (!fixed.changes.length) {
    showChange("Nothing can be fixed automatically", ["The remaining problems need your words."], working);
    return;
  }
  const saved = Math.round(100 * (1 - fixed.tokens_after / fixed.tokens_before));
  showChange(saved > 0
    ? `About ${fixed.tokens_before.toLocaleString("en")} tokens became ${fixed.tokens_after.toLocaleString("en")}, ${saved}% less`
    : "Fixed", fixed.changes, fixed.text);
});
$("v-notes").addEventListener("click", async () => {
  const r = await run("/api/notes", { text: working, site: report.url }, $("v-status"), $("v-notes"));
  if (!r) return;
  $("v-notes").disabled = true;
  const details = [`Added ${count(r.added, "note", "notes")} from the pages themselves. ${count(r.missing, "link", "links")} still without one.`];
  if (r.topics) details.push(`Measured on ${r.topics} topics that the new notes do not quote.`);
  if (r.message) details.push(r.message);
  showChange(r.topics ? `Agent Test: ${r.found_before} topics found before, ${r.found_after} after` : "Notes added", details, r.text);
});
$("v-report").addEventListener("click", () => save("llms-txt-report.md", report.markdown));

/* Generate */
let made = null;
let timer = 0;
async function liveCheck() {
  const r = await post("/api/check", { text: $("g-text").value, site: `${made.site.replace(/\/$/, "")}/llms.txt` });
  const problems = r.issues.filter((i) => i.severity !== "info");
  $("g-issues").replaceChildren(...(problems.length
    ? problems.map((i) => issueRow(i, () => {
      const box = $("g-text");
      const at = box.value.split("\n").slice(0, i.line - 1).join("\n").length + 1;
      box.focus();
      box.setSelectionRange(at, at);
    }))
    : [el("p", { class: "lead" }, `Follows spec v2.1. ${count(r.links, "link", "links")}, ${r.described} with a note, about ${r.tokens} tokens.`)]));
}
$("g-text").addEventListener("input", () => { clearTimeout(timer); timer = setTimeout(liveCheck, 400); });
$("generate-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  $("g-result").hidden = true;
  const job = { site: $("g-site").value, max_pages: Number($("g-max").value), llm: $("g-llm").value, absolute: $("g-abs").checked };
  made = await run("/api/generate", job, $("g-status"), e.target.querySelector(".go"));
  if (!made) return;
  $("g-text").value = made.text;
  const from = { meta: "from the meta description", body: "from the page text", llm: "written by the LLM", none: "with no description" };
  $("g-facts").replaceChildren(
    el("dl", {},
      el("dt", {}, "Pages read"), el("dd", {}, `${made.pages_read}, found by ${made.source}`),
      el("dt", {}, "Page notes"), el("dd", {}, Object.entries(made.descriptions).map(([k, n]) => `${n} ${from[k]}`).join(", ")),
      el("dt", {}, "Left out"), el("dd", {}, made.skipped.length ? made.skipped.join(", ") : "nothing")),
    ...made.notes.map((n) => el("p", {}, n)));
  $("g-result").hidden = false;
  liveCheck();
});
$("g-save").addEventListener("click", () => save("llms.txt", $("g-text").value));
$("g-full").addEventListener("click", () => save("llms-full.txt", made.full_text));
$("g-test").addEventListener("click", () => {
  const address = `${made.site.replace(/\/$/, "")}/llms.txt`;
  $("v-target").value = address;
  open("validate");
  validate(address, $("g-text").value);
});

/* Compare */
$("compare-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  $("c-board").hidden = true;
  const sites = $("c-sites").value.split("\n").map((s) => s.trim()).filter(Boolean);
  const rows = await run("/api/compare", { sites }, $("c-status"), e.target.querySelector(".go"));
  if (!rows) return;
  const cell = (score) => el("td", {}, el("div", { class: `cell ${level(score)}` }, el("span", {}, score === null ? "Not checked" : String(score)), meter(score)));
  const heads = ["", "Site", "Overall", "Format", "Links", "Usefulness", "Agent Test", "Tokens"];
  $("c-board").replaceChildren(el("table", {},
    el("thead", {}, el("tr", {}, ...heads.map((h) => el("th", {}, h)))),
    el("tbody", {}, ...rows.map((r, n) => {
      const test = r.agent_test;
      const found = test ? test.questions.filter((q) => q.found).length : 0;
      const name = r.url.replace(/^https?:\/\/(www\.)?/, "").replace(/\/llms\.txt$/, "");
      return el("tr", { class: n ? "" : "first" },
        el("td", {}, String(n + 1)),
        el("td", { class: "site" },
          el("button", { type: "button", onclick: () => { $("v-target").value = r.url; open("validate"); $("v-status").textContent = ""; showReport(r); } }, name),
          el("small", {}, r.found ? count(r.links, "link", "links") : "No llms.txt")),
        el("td", { class: "big" }, String(r.scores.overall)),
        cell(r.scores.format), cell(r.scores.links), cell(r.scores.usefulness),
        el("td", {}, test && test.questions.length ? `${found} of ${test.questions.length}` : "n/a"),
        el("td", {}, r.tokens.toLocaleString("en")));
    }))));
  $("c-board").hidden = false;
});
