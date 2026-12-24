"use strict";
// The pages work without this script; they lose the search, the copy buttons and the choice of light or dark.
const root = document.documentElement;
root.classList.add("js");
let saved = null;
try { saved = localStorage.getItem("mode"); } catch { /* storage is off: follow the system */ }
if (saved === "light" || saved === "dark") root.dataset.mode = saved;

document.addEventListener("DOMContentLoaded", () => {
  const moved = document.body.classList.contains("home") && MOVED[location.hash.slice(1)];
  if (moved) return location.replace(`${moved}.html`);
  const system = matchMedia("(prefers-color-scheme: dark)");
  const still = matchMedia("(prefers-reduced-motion: reduce)");

  const button = document.getElementById("mode");
  const isDark = () => (root.dataset.mode ? root.dataset.mode === "dark" : system.matches);
  const name = () => { button.textContent = isDark() ? "Light" : "Dark"; };
  button.hidden = false;
  button.addEventListener("click", () => {
    root.dataset.mode = isDark() ? "light" : "dark";
    try { localStorage.setItem("mode", root.dataset.mode); } catch { /* it lasts until the page is closed */ }
    name();
  });
  system.addEventListener("change", name);
  name();

  for (const block of document.querySelectorAll("main pre")) {
    const holder = document.createElement("div");
    holder.className = "code";
    block.replaceWith(holder);
    const copy = document.createElement("button");
    copy.type = "button";
    copy.className = "copy";
    copy.textContent = "Copy";
    copy.addEventListener("click", async () => {
      try {
        await navigator.clipboard.writeText(block.textContent);
        copy.textContent = "Copied";
      } catch {  // the browser does not allow it: choose the text, so that Ctrl+C takes it
        getSelection().selectAllChildren(block);
        copy.textContent = "Press Ctrl+C";
      }
      setTimeout(() => { copy.textContent = "Copy"; }, 2000);
    });
    holder.append(block, copy);
  }

  search();
  if (document.getElementById("wipe")) unveil(still);
});

// Old addresses named a part of the one page there was, such as #charts.
const MOVED = { charts: "charts", grid: "grid", calendar: "calendar", docking: "docking", writing: "writing", editors: "editors", preview: "printing", buttons: "buttons", fields: "fields", selection: "selection", pickers: "pickers", lists: "lists", feedback: "feedback", indicators: "indicators", navigation: "navigation", windows: "windows", pictures: "pictures", styles: "styles", components: "components", all: "components", examples: "examples", start: "start" };

// The components whose name or description has every word; those whose name begins with the first word come first.
function matches(text) {
  const words = text.toLowerCase().split(/\s+/).filter(Boolean);
  if (!words.length) return [];
  const rank = ([name]) => {
    const own = name.toLowerCase().split(".")[1];
    return own.startsWith(words[0]) ? 0 : name.toLowerCase().includes(words[0]) ? 1 : 2;
  };
  return (window.COMPONENTS ?? [])
    .filter(([name, about, , page]) => words.every((word) => `${name} ${about} ${page}`.toLowerCase().includes(word)))
    .sort((a, b) => rank(a) - rank(b));
}

function search() {
  const input = document.querySelector(".search input");
  const list = document.getElementById("found");
  const all = document.getElementById("names");  // only on the page of all components, which filters its own list
  let at = -1;
  const close = () => { list.hidden = true; at = -1; input.setAttribute("aria-expanded", "false"); input.removeAttribute("aria-activedescendant"); };
  const point = (to) => {
    const rows = [...list.querySelectorAll("[role=option]")];
    if (!rows.length) return;
    at = (to + rows.length) % rows.length;
    rows.forEach((row, index) => row.setAttribute("aria-selected", String(index === at)));
    rows[at].scrollIntoView({ block: "nearest" });
    input.setAttribute("aria-activedescendant", rows[at].id);
  };
  const filter = () => {
    const wanted = new Set(matches(input.value).map(([name]) => name));
    const every = !input.value.trim();
    document.getElementById("cards").hidden = !every;
    all.classList.toggle("few", !every);
    for (const part of all.querySelectorAll("section")) {
      let some = false;
      for (const row of part.querySelectorAll("li")) {
        row.hidden = !every && !wanted.has(row.querySelector("code").textContent);
        some ||= !row.hidden;
      }
      part.hidden = !some;
    }
    all.querySelector(".nothing").hidden = every || wanted.size > 0;
  };
  const suggest = () => {
    if (!input.value.trim()) return close();
    const found = matches(input.value);
    at = -1;
    list.replaceChildren(...found.slice(0, 12).map(([name, about, to, page], index) => {
      const row = document.createElement("li"), link = document.createElement("a"), code = document.createElement("code"), small = document.createElement("small");
      row.id = `found-${index}`;
      row.setAttribute("role", "option");
      row.setAttribute("aria-selected", "false");
      link.href = to;
      link.tabIndex = -1;
      code.textContent = name;
      small.textContent = `${about} (${page})`;
      link.append(code, small);
      row.append(link);
      return row;
    }));
    if (!found.length) {
      const none = document.createElement("li"), words = document.createElement("p");
      words.textContent = "Nothing has that name or description.";
      none.append(words);
      list.append(none);
    }
    list.hidden = false;
    input.setAttribute("aria-expanded", "true");
    input.removeAttribute("aria-activedescendant");
  };
  input.addEventListener("input", all ? filter : suggest);
  input.form.addEventListener("submit", (event) => {
    if (all) return event.preventDefault();
    const row = list.querySelectorAll("[role=option]")[at];
    if (!list.hidden && row) { event.preventDefault(); location.href = row.querySelector("a").href; close(); }
  });
  input.addEventListener("keydown", (event) => {
    if (event.key === "Escape" && !list.hidden) { event.preventDefault(); close(); }
    if (list.hidden || !["ArrowDown", "ArrowUp"].includes(event.key)) return;
    event.preventDefault();
    point(event.key === "ArrowDown" ? at + 1 : at < 0 ? -1 : at - 1);
  });
  list.addEventListener("click", close);
  document.addEventListener("click", (event) => { if (!input.form.contains(event.target)) close(); });
  document.addEventListener("keydown", (event) => {
    if (event.key !== "/" || event.ctrlKey || event.metaKey || event.altKey || event.target.closest("input, textarea")) return;
    event.preventDefault();
    input.focus();
  });
  if (all) {
    input.value = new URLSearchParams(location.search).get("q") ?? "";
    filter();
  }
}

function unveil(still) {
  const wipe = document.getElementById("wipe");
  const range = wipe.querySelector("input");
  const cut = (value) => { range.value = value; wipe.style.setProperty("--cut", `${value}%`); };
  let moved = false;
  range.addEventListener("input", () => { moved = true; cut(range.value); });
  // Once, when the page opens: plain Tk fills the window and TKraft draws over the right half.
  if (!still.matches) {
    cut(100);
    const begin = performance.now() + 500;
    const step = (now) => {
      if (moved) return;
      const part = Math.min(1, Math.max(0, (now - begin) / 1100));
      cut(100 - 50 * (1 - (1 - part) ** 3));
      if (part < 1) requestAnimationFrame(step);
    };
    requestAnimationFrame(step);
  }
}
