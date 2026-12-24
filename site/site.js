"use strict";
// The page works without this script: every component is then shown below the last one.
const root = document.documentElement;
root.classList.add("js");
let saved = null;
try { saved = localStorage.getItem("mode"); } catch { /* storage is off: follow the system */ }
if (saved === "light" || saved === "dark") root.dataset.mode = saved;

document.addEventListener("DOMContentLoaded", () => {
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

  const tabs = [...document.querySelectorAll('[role="tab"]')];
  const show = (tab) => {
    for (const other of tabs) {
      const on = other === tab;
      other.setAttribute("aria-selected", String(on));
      other.tabIndex = on ? 0 : -1;
      document.getElementById(other.getAttribute("aria-controls")).hidden = !on;
    }
  };
  const named = () => tabs.find((tab) => tab.hash === location.hash);
  tabs.forEach((tab, index) => {
    tab.addEventListener("click", (event) => {
      event.preventDefault();
      show(tab);
      history.replaceState(null, "", tab.hash);
    });
    tab.addEventListener("keydown", (event) => {
      const to = { ArrowDown: index + 1, ArrowRight: index + 1, ArrowUp: index - 1, ArrowLeft: index - 1, Home: 0, End: tabs.length - 1 }[event.key];
      if (to === undefined) return;
      event.preventDefault();
      const next = tabs[(to + tabs.length) % tabs.length];
      next.focus();
      next.click();
    });
  });
  // A link from the index names a panel that may be hidden, so the browser could not scroll to it: show it, then scroll.
  addEventListener("hashchange", () => {
    const tab = named();
    if (!tab) return;
    show(tab);
    document.getElementById(tab.getAttribute("aria-controls")).scrollIntoView();
  });
  show(named() ?? tabs[0]);
});
