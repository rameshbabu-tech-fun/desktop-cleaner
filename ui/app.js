"use strict";
const token = document.querySelector("meta[name=token]").content;
const $ = (id) => document.getElementById(id);
const PAGE = 100; // rows drawn at a time, so huge results stay fast

let words = {};
let result = null;
let tab = "dup";
let shown = PAGE;
const selected = new Set();

async function api(path, body) {
  let res;
  try {
    res = await fetch(path, {
      method: body ? "POST" : "GET",
      headers: { "X-Token": token, "Content-Type": "application/json" },
      body: body && JSON.stringify(body),
    });
  } catch {
    throw new Error("The app has stopped. Start it again in Terminal, then reload this page.");
  }
  const data = await res.json();
  if (!res.ok) throw new Error(data.error);
  return data;
}

// Text always goes in as text, never as HTML, so odd file names can't break the page.
function el(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}

function size(bytes) {
  const units = ["bytes", "KB", "MB", "GB", "TB"];
  let i = 0;
  while (bytes >= 1000 && i < units.length - 1) { bytes /= 1000; i++; }
  return `${i && bytes < 100 ? bytes.toFixed(1) : Math.round(bytes)} ${units[i]}`;
}
const count = (n, word) => `${n.toLocaleString()} ${word}${n === 1 ? "" : "s"}`;
const total = (ids) => ids.reduce((sum, id) => sum + result.files[id].size, 0);

function say(text) {
  $("message").textContent = text;
  $("message").hidden = !text;
}

async function loadComputer() {
  const computer = await api("/api/computer");
  words = computer.words;
  for (const node of document.querySelectorAll("[data-word]")) node.textContent = words[node.dataset.word];
  $("custom").placeholder = words.example;
  for (const { label, value } of computer.details) {
    const item = el("div");
    item.append(el("dt", "", label), el("dd", "", value));
    $("computer").append(item);
  }
  $("computer").hidden = !computer.details.length;
  for (const { name, path } of computer.folders) {
    const label = el("label");
    const box = el("input");
    box.type = "checkbox";
    box.value = path;
    box.checked = name === "Desktop" || name === "Downloads";
    label.append(box, name);
    $("folders").append(label);
  }
}

$("setup").addEventListener("submit", async (event) => {
  event.preventDefault();
  const folders = [...document.querySelectorAll("#folders input:checked")].map((b) => b.value);
  if ($("custom").value.trim()) folders.push($("custom").value.trim());
  say("");
  try {
    await api("/api/scan", { folders, minMb: $("minMb").value, minDays: $("minDays").value });
    result = null;
    selected.clear();
    render();
    watch();
  } catch (e) { say(e.message); }
});

$("cancel").addEventListener("click", () => api("/api/cancel", {}).catch((e) => say(e.message)));

async function watch() {
  $("scan").disabled = true;
  try {
    let state = await api("/api/state");
    while (state.status === "scanning") {
      $("progress").hidden = false;
      $("phase").textContent = `${state.phase}: ${count(state.filesSeen, "file")} found`;
      if (state.bytesTotal) {
        $("bar").max = state.bytesTotal;
        $("bar").value = state.bytesDone;
      } else {
        $("bar").removeAttribute("value");
      }
      await new Promise((r) => setTimeout(r, 300));
      state = await api("/api/state");
    }
    if (state.status === "cancelled") say("Scan stopped.");
    if (state.status === "failed") say(`The scan failed: ${state.error}`);
    result = state.result || null;
    if (result) tab = result.groups.length || !result.bigOld.length ? "dup" : "big";
    shown = PAGE;
    render();
  } catch (e) {
    say(e.message);
  } finally {
    $("progress").hidden = true;
    $("scan").disabled = false;
  }
}

function render() {
  $("results").hidden = !result;
  if (result) {
    const extra = result.groups.reduce((sum, g) => sum + total(g.slice(1)), 0);
    let text = `Checked ${count(result.filesSeen, "file")}. Extra copies take up ${size(extra)}, and big old files take up ${size(total(result.bigOld))}.`;
    if (result.unreadable) {
      text += ` ${count(result.unreadable, "item")} couldn't be read. ${words.unreadable}`;
    }
    $("summary").textContent = text;
    $("tabDup").textContent = `Duplicates (${result.groups.length})`;
    $("tabBig").textContent = `Big old files (${result.bigOld.length})`;
    $("tabDup").setAttribute("aria-pressed", tab === "dup");
    $("tabBig").setAttribute("aria-pressed", tab === "big");
    $("selectCopies").hidden = tab !== "dup" || !result.groups.length;
    renderList();
  }
  renderSelection();
}

function renderList() {
  const list = $("list");
  const items = tab === "dup" ? result.groups : result.bigOld;
  list.replaceChildren();
  if (!items.length) {
    list.append(el("p", "empty", tab === "dup" ? "No duplicates found." : "No big old files found."));
    return;
  }
  if (tab === "dup") {
    for (const group of items.slice(0, shown)) {
      const card = el("section", "group");
      card.append(el("h3", "", `${group.length} identical files, ${size(result.files[group[0]].size)} each`));
      group.forEach((id, i) => card.append(fileRow(id, i === 0)));
      list.append(card);
    }
  } else {
    const card = el("section", "group");
    items.slice(0, shown).forEach((id) => card.append(fileRow(id, false)));
    list.append(card);
  }
  if (items.length > shown) {
    const more = el("button", "", `Show more (${(items.length - shown).toLocaleString()} left)`);
    more.type = "button";
    more.onclick = () => { shown += PAGE; renderList(); renderSelection(); };
    list.append(more);
  }
}

function fileRow(id, keep) {
  const f = result.files[id];
  const row = el("div", "file");
  const label = el("label");
  const box = el("input");
  box.type = "checkbox";
  box.dataset.id = id;
  box.onchange = () => { box.checked ? selected.add(id) : selected.delete(id); renderSelection(); };

  const dot = f.name.lastIndexOf(".");
  const badge = el("span", "thumb", dot > 0 ? f.name.slice(dot + 1, dot + 5).toUpperCase() : "FILE");
  let thumb = badge;
  if (f.preview) {
    thumb = el("img", "thumb");
    thumb.alt = "";
    thumb.loading = "lazy";
    thumb.onerror = () => thumb.replaceWith(badge);
    thumb.src = `/preview?id=${id}&token=${encodeURIComponent(token)}`;
  }

  const about = el("span", "about");
  const name = el("div", "name", f.name);
  if (keep) name.append(el("span", "keep", "Suggested to keep"));
  const date = new Date(f.changed * 1000).toLocaleDateString(undefined, { dateStyle: "medium" });
  about.append(name, el("div", "where", `${f.folder} · changed ${date}`));
  label.append(box, thumb, about);

  const reveal = el("button", "", words.reveal);
  reveal.type = "button";
  reveal.onclick = () => api("/api/reveal", { id }).catch((e) => say(e.message));
  row.append(label, el("span", "size", size(f.size)), reveal);
  return row;
}

function renderSelection() {
  // The last unselected copy in a group is locked. The server checks this rule again.
  const locked = new Set();
  for (const group of result ? result.groups : []) {
    const left = group.filter((id) => !selected.has(id));
    if (left.length === 1) locked.add(left[0]);
  }
  for (const box of document.querySelectorAll("#list input")) {
    const id = box.dataset.id;
    box.checked = selected.has(id);
    box.disabled = locked.has(id);
    box.title = box.disabled ? "This is the last copy, so it stays" : "";
  }
  $("bar-bottom").hidden = !selected.size;
  if (selected.size) $("picked").textContent = `${count(selected.size, "file")} selected, ${size(total([...selected]))}`;
}

function show(which) { tab = which; shown = PAGE; render(); }
$("tabDup").onclick = () => show("dup");
$("tabBig").onclick = () => show("big");
$("clear").onclick = () => { selected.clear(); renderSelection(); };
$("selectCopies").onclick = () => {
  for (const [keeper, ...copies] of result.groups) {
    selected.delete(keeper);
    copies.forEach((id) => selected.add(id));
  }
  renderSelection();
};

$("review").onclick = () => {
  const ids = [...selected].sort((a, b) => result.files[b].size - result.files[a].size);
  $("confirmTitle").textContent = `Move ${count(ids.length, "file")} (${size(total(ids))}) to the ${words.trash}?`;
  $("confirmList").replaceChildren(...ids.map((id) => {
    const f = result.files[id];
    const item = el("li");
    const about = el("div", "about");
    about.append(el("div", "name", f.name), el("div", "where", f.folder));
    item.append(about, el("span", "size", size(f.size)));
    return item;
  }));
  $("confirm").showModal();
};
$("back").onclick = () => $("confirm").close();

$("trash").onclick = async () => {
  $("trash").disabled = $("back").disabled = true;
  $("trash").textContent = "Moving…";
  try {
    const done = await api("/api/trash", { ids: [...selected] });
    let text = `Moved ${count(done.moved, "file")} (${size(done.bytes)}) to the ${words.trash}. Empty it to get the space back.`;
    if (done.failed.length) {
      text += `\n${count(done.failed.length, "file")} not moved:`;
      for (const f of done.failed.slice(0, 10)) text += `\n${f.path}: ${f.reason}`;
    }
    selected.clear();
    result = (await api("/api/state")).result;
    render();
    say(text);
  } catch (e) {
    say(e.message);
  } finally {
    $("trash").disabled = $("back").disabled = false;
    $("trash").textContent = `Move to ${words.trash}`;
    $("confirm").close();
    window.scrollTo(0, 0);
  }
};
$("confirm").addEventListener("cancel", (e) => { if ($("trash").disabled) e.preventDefault(); });

loadComputer().then(watch).catch((e) => say(e.message));
