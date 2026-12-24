"use strict";

const data = JSON.parse(document.getElementById("data").textContent);
const dialog = document.getElementById("detail");
const filters = document.querySelector(".filters");

/** An element with children. Strings become text, so nothing in the data is ever read as HTML. */
function h(tag, attributes = {}, ...children) {
  const element = document.createElement(tag);
  for (const [name, value] of Object.entries(attributes)) {
    if (value !== undefined && value !== false) element.setAttribute(name, value === true ? "" : value);
  }
  element.append(...children.flat().filter((child) => child !== null && child !== undefined));
  return element;
}

/** Text in which `words` are code. */
const prose = (text) => text.split(/`([^`]+)`/).map((part, i) => (i % 2 ? h("code", {}, part) : part));
const link = (url, text) => h("a", { href: url }, text);
const lines = (text, kind = "wrap") => h("pre", { class: kind }, h("code", {}, text || "(nothing)"));
const count = (number, noun) => `${number.toLocaleString("en")} ${noun}${number === 1 ? "" : "s"}`;
const more = (title, ...children) => h("details", {}, h("summary", {}, title), ...children);

function badge(cell) {
  return h("span", { class: `cell ${cell.level}` }, h("b", {}, data.symbols[cell.level]), " ", cell.outcome);
}

function filter() {
  const { language, group, trouble } = Object.fromEntries(new FormData(filters));
  const shown = data.clients.map((client) => !language || client.language === language);
  let head = null;
  for (const row of document.querySelectorAll("tr[data-group]")) {
    if (row.classList.contains("group")) {
      head = row;
      head.hidden = true;
      continue;
    }
    const cells = [...row.querySelectorAll("td")];
    cells.forEach((cell, i) => (cell.hidden = !shown[i]));
    const dull = trouble && !cells.some((cell, i) => shown[i] && cell.querySelector(".poor, .bad"));
    row.hidden = dull || (group && row.dataset.group !== group);
    if (!row.hidden) head.hidden = false;
  }
  document.querySelectorAll("th[data-client]").forEach((cell, i) => (cell.hidden = !shown[i]));
  for (const cell of document.querySelectorAll("th[data-language]")) {
    cell.hidden = Boolean(language) && cell.dataset.language !== language;
  }
}

function requests(cell) {
  const end = Math.max(cell.seconds, 0.1);
  const words = (visit) =>
    `${visit.status ?? "no answer"}${visit.end === "complete" ? "" : `, then ${visit.end}`}`;
  const left = cell.requests - cell.visits.length;
  return [
    h(
      "div",
      { class: "track", "aria-hidden": "true" },
      cell.visits.map((visit) =>
        h("i", { class: visit.spoiled ? "hit" : "", style: `left:${Math.min(100, (visit.at / end) * 100)}%` }),
      ),
    ),
    h(
      "table",
      { class: "requests" },
      cell.visits.map((visit) =>
        h(
          "tr",
          {},
          h("td", {}, `${visit.at.toFixed(1)} s`),
          h("td", {}, visit.path),
          h("td", {}, visit.spoiled ? "bad weather: " : "good weather: ", words(visit)),
        ),
      ),
    ),
    left > 0 ? h("p", { class: "quiet" }, `and ${left.toLocaleString("en")} more`) : null,
  ];
}

function about(client, row) {
  const cell = data.cells[client.id][row.id];
  const calm = data.good[client.id][row.mode];
  const apis = data.bytes[row.id] ?? {};
  const api = cell.visits[0]?.path.split("/v1/").at(-1);
  const command = `uv run python -m crashtest ${client.id} ${row.id} --bytes`;
  const how = cell.exit_code === null ? "stopped after" : `exit code ${cell.exit_code} after`;
  const note = cell.note;
  const fixed = cell.fixed;
  return [
    h("h2", { id: "detail-title" }, `${client.title} ${cell.version}: ${row.title}`),
    h(
      "p",
      { class: "verdict" },
      badge(cell),
      h("span", { class: "quiet" }, `${count(cell.requests, "request")}, ${how} ${cell.seconds} s, ${cell.date}`),
    ),
    cell.remark ? h("p", {}, `${cell.remark}.`) : null,
    note ? h("p", {}, prose(note.why)) : null,
    note
      ? h(
          "p",
          { class: "quiet" },
          [
            note.code && link(note.code, "The line in the code"),
            note.docs && link(note.docs, "The documentation"),
            note.issue && link(note.issue, "Reported upstream"),
          ]
            .filter(Boolean)
            .flatMap((each, i) => (i ? [" · ", each] : [each])),
        )
      : null,
    h("h3", {}, "What was sent"),
    h("p", {}, prose(row.sends)),
    apis[api] ? more("The bytes, one packet per line", lines(apis[api].join("\n"))) : null,
    h(
      "div",
      { class: "two" },
      h("div", {}, h("h3", {}, "Printed in good weather"), lines(calm)),
      h("div", {}, h("h3", {}, "Printed now"), lines(cell.stdout)),
    ),
    h("h3", {}, "Its log (stderr)"),
    lines(cell.stderr, ""),
    h("h3", {}, "The requests"),
    requests(cell),
    note?.fix
      ? [
          h("h3", {}, "What helps"),
          h("p", {}, prose(note.fix)),
          fixed
            ? h("p", { class: "verdict" }, badge(fixed), h("span", { class: "quiet" }, "with the lines below, measured the same way"))
            : null,
          h("p", { class: "quiet" }, `What it takes for all cells of ${client.title}:`),
          h(
            "pre",
            {},
            h(
              "code",
              {},
              client.diff.map((line) =>
                h("span", { class: { "+": "add", "-": "del" }[line[0]] ?? "" }, `${line}\n`),
              ),
            ),
          ),
        ]
      : null,
    h("h3", {}, "What a good client does"),
    h("p", {}, prose(row.good)),
    h("ul", {}, row.sources.map((source) => h("li", {}, link(source.url, source.says)))),
    h("h3", {}, "Run this cell"),
    lines(command),
    more("The program", lines(client.app, "")),
  ];
}

function open() {
  const [clientId, rowId] = decodeURIComponent(location.hash.slice(1)).split("/");
  const client = data.clients.find((each) => each.id === clientId);
  const row = data.rows.find((each) => each.id === rowId);
  document.querySelector("a[aria-current]")?.removeAttribute("aria-current");
  if (!client || !row || !data.cells[client.id][row.id]?.outcome) {
    dialog.close();
    return;
  }
  document.querySelector(`a[href="#${CSS.escape(clientId)}\\/${CSS.escape(rowId)}"]`)?.setAttribute("aria-current", "true");
  const close = h("button", { class: "close", "aria-label": "Close" }, "×");
  close.addEventListener("click", () => dialog.close());
  dialog.replaceChildren(close, ...about(client, row).flat(3).filter(Boolean));
  if (!dialog.open) dialog.showModal();
  dialog.scrollTop = 0;
}

dialog.addEventListener("close", () => {
  if (location.hash) history.pushState(null, "", location.pathname + location.search);
});
dialog.addEventListener("click", (event) => {
  if (event.target === dialog) dialog.close();
});
filters.addEventListener("change", filter);
window.addEventListener("hashchange", open);
filter();
open();
