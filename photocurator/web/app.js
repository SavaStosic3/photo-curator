/* Photo Curator UI. Talks to the local Python server. */
const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];

async function api(path, body) {
  const opt = body === undefined ? {} : { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) };
  let r;
  try { r = await fetch(path, opt); }
  catch { throw new Error("Photo Curator isn't running. Start it again, then try once more."); }
  const j = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(j.error || `${r.status} ${r.statusText}`);
  return j;
}

const S = { state: null, year: null, yearData: null, month: null, view: "delete", items: [], hideDone: false,
            lb: -1, polling: false, lastOpened: [], best: false, travel: false, places: [], home: "",
            place: null, placeData: null, placeAll: [], bookFilter: "all", group: null,
            start: false, typed: null, undo: null, videos: false, vData: null, vFilter: "all", search: null, progress: false, ov: null, crop: null,
            trashAsk: null, hScope: "", photosAsk: false, albumMsg: "", albumBusy: false };

/* Leave every special page (start, best of, travel, videos, search, progress, duplicate group). */
function resetViews() {
  S.start = false;
  S.best = false; S.travel = false; S.place = null; S.group = null;
  S.videos = false; S.search = null; S.progress = false;
}
const onMonthPage = () => !S.start && !S.best && !S.travel && !S.videos && !S.search && !S.progress;

function fmtBytes(b) {
  b = b || 0;
  if (b >= 1e9) return `${(b / 1e9).toFixed(1)} GB`;
  if (b >= 1e6) return `${Math.round(b / 1e6)} MB`;
  return b ? `${Math.max(1, Math.round(b / 1e3))} KB` : "0 MB";
}
function fmtDur(s) {
  if (s == null) return "?";
  s = Math.round(s);
  const h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60), sec = s % 60;
  return h ? `${h}:${String(m).padStart(2, "0")}:${String(sec).padStart(2, "0")}` : `${m}:${String(sec).padStart(2, "0")}`;
}

/* Where a photo or video lives decides how it opens and how it gets deleted. */
const openLabel = (it) => (it.gp ? "Google Photos" : it.origin === "google" ? "Search Google Photos" : "Open");
const openTitle = (it) => (it.gp ? "Open it in Google Photos" : it.origin === "google" ? "Search for it in Google Photos" : "Open the file");
const openKeyHint = () => `<kbd>O</kbd> open`;
const trashName = () => S.state?.trash_name || "Trash";
const plural = (n, one, many) => `${n.toLocaleString()} ${n === 1 ? one : many}`;
const withYear = (when, year) => !year ? when : when.includes(",") ? when.replace(",", ` ${year},`) : `${when} ${year}`;

function toast(msg, ms = 3200, undo = false) {
  const t = $("#toast");
  t.textContent = msg; t.hidden = false;
  if (undo) t.insertAdjacentHTML("beforeend", ` <button class="link" id="undo">Undo</button>`);
  clearTimeout(toast._t); toast._t = setTimeout(() => (t.hidden = true), ms);
}
const fail = (e) => toast(e.message || String(e), 6000);

/* ------------------------------------------------------------------ state */
async function loadState() {
  S.state = await api("/api/state");
  const years = S.state.years.map((y) => y.year);
  const sel = $("#year");
  sel.innerHTML = years.map((y) => `<option value="${y}">${y}</option>`).join("");
  const last = Number(S.state.last_year);
  if (!years.includes(S.year)) S.year = years.includes(last) ? last : years[0] ?? null;
  if (S.year) sel.value = S.year;
  sel.disabled = !years.length;
  $("#run").textContent = S.year ? `Run ${S.year}` : "Run";
  $("#run").disabled = !S.year;
  $("#runAll").hidden = years.length < 2;
  document.body.classList.toggle("noyears", !years.length);
  showDevice(S.state.job);
}

function showDevice(p) {
  const el = $("#device");
  if (!p.device) { el.textContent = "Checking GPU…"; setTimeout(() => api("/api/progress").then(showDevice).catch(() => {}), 2500); return; }
  el.classList.toggle("cpu", !!p.device_cpu);
  if (p.device_cpu) {
    el.innerHTML = `<b>CPU</b> <span class="dev-k">· slow</span>`;
    el.title = `No usable graphics card, so analysis runs on the processor (slow)` + (p.device_note ? `: ${p.device_note}.` : ".");
  } else {
    const short = p.device.replace(/^(NVIDIA|AMD|Intel\(R\))\s+/i, "").replace(/^GeForce\s+/i, "");
    el.innerHTML = `<span class="dev-k">Runs on</span> <b>${esc(short)}</b>`;
    el.title = `Photo analysis runs on the graphics card: ${p.device}`;
  }
  const hadCpu = S.cpu;
  S.cpu = p.device_cpu ? { note: p.device_note || "" } : null;
  if (!!hadCpu !== !!S.cpu && S.state && S.state.settings) render();
}

/* Shown wherever a run starts when there is no usable graphics card. */
function cpuNotice() {
  if (!S.cpu) return "";
  const fix = S.state.platform === "mac"
    ? "Apple Silicon Macs (M1 and later) use their GPU automatically; Intel Macs always use the processor."
    : `If this computer has an NVIDIA graphics card, update its driver and run <b>${esc(S.state.setup_script || "the setup script")}</b> again.`;
  return `<div class="notice warn" role="status"><b>Analysis will be slow on this computer.</b>
    No usable graphics card was found, so Photo Curator uses the processor (CPU). It works, but expect about
    1 to 5 photos a second instead of 20 or more: a year of 5,000 photos can take from 20 minutes to over an hour.
    ${S.cpu.note ? `<br><span class="why">Why: ${esc(S.cpu.note)}.</span>` : ""}
    <br><span class="why">${fix}</span></div>`;
}

const isSorted = (m) => m.total > 0 && m.analyzed >= m.total;

async function loadYear() {
  if (!S.year) { S.yearData = null; return; }
  S.yearData = await api(`/api/year/${S.year}`);
  const sorted = S.yearData.months.filter(isSorted);
  if (!S.month || !S.yearData.months.some((m) => m.month === S.month && isSorted(m))) {
    S.month = sorted.length ? sorted[0].month : null;
  }
}

async function loadMonth() {
  if (!S.month) { S.items = []; return; }
  const v = S.view === "print" ? "print" : "delete";
  S.items = (await api(`/api/month/${S.year}/${S.month}?view=${v}`)).items;
}

async function refresh({ month = true } = {}) {
  await loadState();
  await loadYear();
  if (S.videos) await loadVideos();
  else if (S.progress) await loadOverview();
  else if (month && onMonthPage()) await loadMonth();
  render();
}

/* ------------------------------------------------------------------ render */
function render() { keepFocus(draw); }

/* Drawing the page again replaces its buttons. Put the keyboard focus back on the same button, or on
   the same kind of button of the photo that moved into its place. */
function keepFocus(redraw) {
  const a = document.activeElement, layout = $(".layout");
  if (!a || !layout.contains(a) || a.id === "main") return redraw();
  const attr = ([k, v]) => `[data-${k.replace(/[A-Z]/g, (c) => "-" + c.toLowerCase())}="${CSS.escape(v)}"]`;
  const same = a.id ? "#" + CSS.escape(a.id) : Object.entries(a.dataset).map(attr).join("");
  const at = $$(".frame").indexOf(a.closest(".frame"));
  redraw();
  if (layout.contains(document.activeElement)) return;
  const cards = $$(".frame"), card = at >= 0 ? cards[Math.min(at, cards.length - 1)] : null;
  const el = (same && $(same, layout)) || (card && ((a.dataset.q && $(attr(["q", a.dataset.q]), card)) || $(".btn", card)));
  if (el) el.focus({ preventScroll: true });
}

function draw() {
  const st = S.state;
  renderRail();
  if (S.start || !st.settings.library_dir || !st.years.length) return renderWelcome();
  if (S.progress) return renderProgress();
  if (S.group) return renderGroup();
  if (S.search) return renderSearch();
  if (S.videos) return renderVideos();
  const yd = S.yearData;
  if (!yd || !yd.months.some(isSorted)) return renderNotRun();
  if (S.best) return renderBest();
  if (S.travel) return S.place ? renderPlace() : renderTravel();
  renderMonth();
}

function renderRail() {
  const rail = $("#rail");
  const yd = S.yearData;
  $(".layout").classList.toggle("norail", !yd);
  if (!yd) { rail.innerHTML = ""; return; }
  const n = (v, cls) => `<span class="${v ? cls : "zero"}">${v}</span>`;
  const months = yd.months.map((m) => `
    <button class="month ${isSorted(m) ? "" : "pending"}" data-month="${m.month}" aria-current="${onMonthPage() && m.month === S.month}"
      title="${plural(m.total, "photo", "photos")}">
      <span class="mn">${m.name}</span>
      <span class="ct">${isSorted(m) ? `${n(m.delete - m.deleted, "d")}${n(m.print, "p")}` : `<span class="zero">${m.analyzed ? "partly sorted" : "not sorted"}</span>`}</span>
    </button>`).join("");
  const vs = yd.videos || { count: 0, marked: 0, confirmed: 0, nolink: 0, gp_ready: 0, files_ready: 0, apple_ready: 0, icloud_ready: 0 };
  const sum = (k) => yd.months.reduce((a, m) => a + (m[k] || 0), 0) + (vs[k] || 0);
  const ready = { gp_ready: sum("gp_ready"), files_ready: sum("files_ready"), apple_ready: sum("apple_ready"), icloud_ready: sum("icloud_ready"), nolink: sum("nolink") };
  const anyReady = ready.gp_ready + ready.files_ready + ready.apple_ready + ready.nolink;
  const special = (flag) => flag && !S.search && !S.progress;
  const anySorted = yd.months.some(isSorted);
  rail.innerHTML = `
    <div class="railhead"><h4>${S.year}</h4><div class="legend"><span class="d">delete</span><span class="p">print</span></div></div>
    ${months}
    <button class="month" data-best aria-current="${special(S.best)}"><span class="mn">Best of ${S.year}</span><span class="ct">${n(yd.best.length, "p")}</span></button>
    <button class="month" data-travel aria-current="${special(S.travel)}"><span class="mn">Travel</span><span class="ct"><span class="${yd.places ? "" : "zero"}">${yd.places ?? ""}</span></span></button>
    <button class="month" data-videos aria-current="${special(S.videos)}" title="${plural(vs.count, "video", "videos")}${vs.marked ? `, ${vs.marked} marked to delete` : ""}"><span class="mn">Videos</span><span class="ct">${vs.marked ? `<span class="d">${vs.marked}</span>` : ""}<span class="zero">${vs.count || ""}</span></span></button>
    ${anySorted ? `<div class="sep"></div>
    <div class="helperbox">
      ${anyReady ? `<p><span class="big">${anyReady.toLocaleString()}</span> confirmed ${vs.confirmed ? (anyReady === 1 ? "item is" : "photos and videos are") : (anyReady === 1 ? "photo is" : "photos are")} ready to delete.</p>
                 <p class="muted small">${routeSummary(ready)}</p><button class="btn primary" data-helper>Open the delete helper</button>`
              : `<p>Check a month's Delete list and confirm it. Nothing is deleted until you confirm a list and start the deleting yourself.</p>
                 ${yd.has_google ? `<button class="btn" data-helper>Open the delete helper</button>` : ""}`}
    </div>` : ""}`;
}

function libraryPlaceholder() {
  const p = S.state.platform;
  if (p === "windows") return "C:\\Users\\you\\Pictures\\Takeout";
  if (p === "mac") return "/Users/you/Pictures/iCloud Photos";
  return "/home/you/Pictures";
}

function sourcesLine() {
  let info = null;
  try { info = JSON.parse(S.state.scan_info || "null"); } catch { info = null; }
  if (!info || !info.sources) return "";
  const names = { google: "from Google Photos", icloud: "from iCloud", apple: "in a Mac Photos library", local: "in folders" };
  const parts = Object.entries(info.sources).sort((a, b) => b[1] - a[1]).map(([k, n]) => `${n.toLocaleString()} ${names[k] || k}`);
  return parts.length ? `<p class="muted small">Found ${parts.join(", ")}${info.videos ? `, and ${plural(info.videos, "video", "videos")}` : ""}.</p>` : "";
}

function renderWelcome() {
  const st = S.state;
  const lib = S.typed ?? (st.settings.library_dir || "");
  const years = st.years.map((y) => `<button class="yearchip" data-year="${y.year}">
      <b>${y.year}</b><span>${plural(y.count, "photo", "photos")}</span></button>`).join("");
  $("#main").innerHTML = `
    <div class="welcome">
      <h1>Tidy up your photo library</h1>
      <p class="lede">Photo Curator goes through your photos a year at a time, month by month, and suggests what to delete
      (screenshots, receipts, blurry shots, the weaker shots of a burst) and what is good enough to print for your wall.
      It runs on this computer; your photos never leave it.</p>
      <div class="sources">
        <div><b>Google Photos</b><span>An unzipped Google Takeout export</span></div>
        <div><b>iCloud Photos</b><span>A download from iCloud, or the iCloud Photos folder</span></div>
        <div><b>Mac Photos</b><span>Exported originals, or the Photos library itself</span></div>
        <div><b>Any folder</b><span>Phone and camera dumps, backups, RAW + JPEG</span></div>
      </div>
      <ol class="steps">
        <li><h3>Choose your photos folder</h3>
          <p>The folder that holds your photos. It can have folders inside it. It is only read: nothing in it changes until you say so.</p>
          <span class="row"><input id="wLib" type="text" value="${esc(lib)}" placeholder="${esc(libraryPlaceholder())}" spellcheck="false" aria-label="Photos folder">
          <button class="btn" data-browse="library">Browse…</button></span></li>
        <li><h3>Find your years</h3>
          <p>Reads dates only, so it's quick.</p>
          <span class="row"><button class="btn primary" id="scan">Scan folder</button></span>
          ${sourcesLine()}
          ${years ? `<div class="years">${years}</div>` : ""}</li>
        <li><h3>Sort a year</h3>
          <p>Pick a year and press <b>Run</b>. ${S.cpu ? "Without a graphics card this takes a while (see below)." : "With a graphics card a year takes a few minutes."}
          Nothing is deleted: you check each month's lists and decide.</p>${cpuNotice()}</li>
      </ol>
    </div>`;
}

function renderNotRun() {
  const y = S.state.years.find((x) => x.year === S.year);
  const n = y ? y.count : 0;
  $("#main").innerHTML = `<div class="empty hero"><b>${S.year} hasn't been sorted yet</b>
    <p>${plural(n, "photo is", "photos are")} waiting. Sorting looks at each photo once; after that, changing the settings re-sorts in seconds.
    Nothing is deleted: you check each month's lists and decide.</p>
    <div class="row center"><button class="btn primary" id="runYear">Run ${S.year}</button>${S.state.years.length > 1 ? `<button class="btn" id="runAllYears">Run all years</button>` : ""}</div>
    <p><button class="link" id="goWelcome">Change the photos folder or scan again</button></p></div>
    ${cpuNotice()}`;
}

const MARK_DELETE = `<svg class="mark" viewBox="0 0 400 300" preserveAspectRatio="none" aria-hidden="true">
  <path vector-effect="non-scaling-stroke" d="M318,24 Q350,52 384,86"/><path vector-effect="non-scaling-stroke" d="M386,26 Q352,50 322,88"/></svg>`;
const MARK_PRINT = `<svg class="mark" viewBox="0 0 400 300" preserveAspectRatio="none" aria-hidden="true">
  <path vector-effect="non-scaling-stroke" d="M22,20 C130,9 280,13 384,18 C391,110 389,200 383,282 C280,291 120,289 17,281 C9,190 12,100 30,10"/></svg>`;

/* Quick decision buttons: one click instead of the Change… menu. */
const QB = (kh, d, label, cls, on = false, title = "") =>
  `<button class="btn ${cls} ${on ? "on" : ""}" data-q="${d}" data-kh="${kh}"${title ? ` title="${title}"` : ""}>${label}</button>`;

function stateOf(it) {
  if (it.final === "delete") return ["delete", "On the Delete list"];
  if (it.final === "print") return ["print", "Print pick"];
  return ["keep", "Kept"];
}

function quickHTML(it, view) {
  const kh = it.kh;
  if (view === "delete") return `<div class="quick">${QB(kh, "keep", "Keep", "q-keep", false, "Take it off the Delete list")}</div>`;
  if (view === "print") {
    const yes = it.user === "print";
    return `<div class="quick">${QB(kh, "print", yes ? "Yes ✓" : "Yes", "q-prt", yes, "Yes, print this one")}${QB(kh, "ignore", "No", "q-keep", false, "Not a print: take it off the Print list")}</div>`;
  }
  if (view === "group") {
    const [s] = stateOf(it);
    return `<div class="quick">${QB(kh, "delete", "Delete", "q-del", s === "delete")}${QB(kh, "keep", "Keep", "q-keep", s !== "delete")}</div>`;
  }
  if (view === "search") {
    const [s] = stateOf(it);
    return `<div class="quick">${QB(kh, "delete", "Delete", "q-del", s === "delete")}${QB(kh, "ignore", "Keep", "q-keep", s === "keep", "Keep it, not a print")}${QB(kh, "print", "Print", "q-prt", s === "print")}</div>`;
  }
  return "";
}

/* "Prints well up to 16×20 in · sharp up close to 8×10 in" */
function sizeLine(it) {
  if (!it.sizes || !it.sizes.wall) return it.w ? "Too small to print well" : "";
  return `Prints well up to ${it.sizes.wall}` + (it.sizes.sharp ? ` · sharp up close to ${it.sizes.sharp}` : "");
}

function dupHTML(it) {
  if (S.group || !(it.dup_n > 1)) return "";
  return `<div class="dupline">${it.dup_keeper ? `<span class="keeptag">Suggested keep</span>` : ""}
    <span>${it.dup_n} shots of this moment</span><button class="btn" data-group="${it.kh}">See all ${it.dup_n}</button></div>`;
}

function decisionSelect(it) {
  const opts = [["", "Change…"], ["delete", "Delete"], ["print", "Print"], ["ignore", "Leave alone"]];
  if (it.user) opts.push(["auto", "Undo my choice"]);
  return `<select data-decide="${it.kh}" aria-label="Change decision">${opts.map(([v, l]) => `<option value="${v}">${l}</option>`).join("")}</select>`;
}

function cardHTML(it, i) {
  const view = S.group ? "group" : S.search ? "search" : S.best ? "print" : S.view;
  const look = view === "search" ? ({ delete: "delete", print: "print" }[it.final] || "") : view;
  const cls = ["frame"];
  if (look === "delete") cls.push("is-delete");
  if (look === "print") cls.push("is-print");
  if (view === "group" && it.dup_keeper) cls.push("is-keeper");
  if (it.done) cls.push("is-done");
  const mark = look === "delete" ? MARK_DELETE : look === "print" ? MARK_PRINT : "";
  let why;
  if (view === "group" || view === "search") {
    const [s, label] = stateOf(it);
    why = `<div class="why">${it.dup_keeper && view === "group" ? `<span class="keeptag">Suggested keep</span> ` : ""}<span class="state s-${s}">${label}</span>${it.done ? " · " + doneLabel(it).replace(" ✓", "").toLowerCase() : ""}
      ${it.reason ? `<br><span class="muted">${esc(it.reason)}</span>` : ""}</div>`;
  } else {
    why = `<div class="why"><span class="src ${it.source}">${it.source}</span>${esc(it.reason)}</div>`;
  }
  let sizes = look === "print" ? `<div class="sizes">${esc(sizeLine(it))}</div>` : "";
  if (view === "group") sizes = `<div class="sizes">Aesthetic ${it.aes ?? "?"} · sharpness ${it.sharp ?? "?"} · ${it.mp} MP</div>`;
  const doneBtn = view === "delete" ? `<button class="btn ${it.done ? "done-on" : ""}" data-done="${it.kh}" title="Tick once you've deleted it">${it.done ? doneLabel(it) : "Mark deleted"}</button>` : "";
  const likeBtn = look === "print" || view === "search" ? `<button class="btn" data-like="${it.kh}" title="Photos that look like this one, from every year">More like this</button>` : "";
  const when = esc(view === "search" ? withYear(it.when, it.year) : it.when);
  return `<article class="${cls.join(" ")}" data-i="${i}">
    <button class="shot" data-open="${i}" aria-label="Look closer at ${esc(it.name)}"><img loading="lazy" src="/thumb/${it.kh}" alt="">${mark}</button>
    <div class="cap"><div class="nm" title="${esc(it.name)}">${esc(it.name)}${view === "delete" && !it.done && !it.confirmed && monthHasConfirmed() ? `<span class="newtag">not confirmed</span>` : ""}</div><div class="when">${when}${it.place ? ", " + esc(it.place) : ""}</div></div>
    ${why}${sizes}${dupHTML(it)}${quickHTML(it, view)}
    <div class="acts"><button class="btn" data-gp="${it.kh}" title="${openTitle(it)}">${openLabel(it)}</button>
      <button class="btn" data-reveal="${it.kh}" title="Show the file in its folder">Show file</button>${likeBtn}${doneBtn}${decisionSelect(it)}</div>
  </article>`;
}

function doneLabel(it) {
  if (it.trash_result === "already gone") return "Already gone ✓";
  if ((it.trash_result || "").startsWith("moved to")) return `In the ${trashName()} ✓`;
  return "Deleted ✓";
}

/* Where a confirmed list's items live, e.g. "8 in Google Photos and 4 files on this computer".
   c: counts from the server (a month, the videos, or the whole year). */
function routeSummary(c) {
  const parts = [];
  const g = (c.gp_ready || 0) + (c.nolink || 0), loc = (c.files_ready || 0) - (c.icloud_ready || 0);
  if (g) parts.push(`${g.toLocaleString()} in Google Photos`);
  if (loc) parts.push(plural(loc, "file", "files") + " on this computer");
  if (c.icloud_ready) parts.push(`${c.icloud_ready.toLocaleString()} from iCloud`);
  if (c.apple_ready) parts.push(`${c.apple_ready.toLocaleString()} in the Mac Photos library`);
  return parts.length > 1 ? parts.slice(0, -1).join(", ") + " and " + parts.at(-1) : parts.join("");
}

function monthHasConfirmed() {
  const m = S.yearData?.months.find((x) => x.month === S.month);
  return onMonthPage() && !!m && m.confirmed > 0;
}

function visibleItems() {
  return S.view === "delete" && S.hideDone ? S.items.filter((x) => !x.done) : S.items;
}

function renderMonth() {
  const m = S.yearData.months.find((x) => x.month === S.month);
  if (!m) return;
  const tab = (v, cls, label, n) => `<button class="tab ${cls}" role="tab" data-view="${v}" aria-selected="${S.view === v}">${label}<span class="n">${n}</span></button>`;
  let tools = "";
  if (S.view === "delete") {
    const left = S.items.filter((x) => !x.done && x.origin === "google").length;
    tools = `${left ? `<button class="btn" id="openNext" title="Open them as browser tabs, delete them there, then mark them here">Open next 10 in Google Photos</button>` : ""}
      ${S.lastOpened.length ? `<button class="btn" id="markOpened">Mark ${S.lastOpened.length === 1 ? "that one" : `those ${S.lastOpened.length}`} deleted</button>` : ""}
      <label class="check" style="margin:0"><input type="checkbox" id="hideDone" ${S.hideDone ? "checked" : ""}> Hide deleted</label>
      <span class="grow"></span><span class="note">${m.deleted} of ${m.delete} deleted</span>`;
  } else if (S.view === "print" && S.items.length) {
    tools = `<button class="btn" data-folder="print">Open Print folder</button>
      <span class="note">Full-resolution copies, ready for a print lab.</span>`;
  }
  let confirmBar = "";
  if (S.view === "delete" && (m.confirmed || m.unconfirmed)) {
    const how = routeSummary(m);
    const helperBtn = (primary) => `<button class="btn ${primary ? "primary" : ""}" data-helper="${m.month}">Open the delete helper</button>`;
    if (!m.confirmed) {
      confirmBar = `<div class="confirm"><p><b>Check this list.</b> When it's right, confirm it. Nothing is deleted until you confirm the list and then start the deleting yourself.</p>
        <button class="btn primary" data-confirm="1">Confirm ${m.name}'s list (${m.unconfirmed})</button></div>`;
    } else if (m.unconfirmed) {
      confirmBar = `<div class="confirm"><p><b>${m.unconfirmed} added since you confirmed.</b> ${m.unconfirmed === 1 ? "It's" : "They're"} marked "not confirmed" below and ${m.unconfirmed === 1 ? "is" : "are"} left alone until you confirm.</p>
        <button class="btn primary" data-confirm="1">Confirm ${m.unconfirmed === 1 ? "the new one" : `the ${m.unconfirmed} new ones`}</button>${helperBtn(false)}<button class="link" data-confirm="0">Undo confirmation</button></div>`;
    } else {
      confirmBar = `<div class="confirm ok"><p><b>List confirmed.</b> ${plural(m.confirmed, "photo is", "photos are")} ready to delete${how ? `: ${how}` : ""}.</p>
        ${helperBtn(true)}<button class="link" data-confirm="0">Undo confirmation</button></div>`;
    }
  }
  const items = visibleItems();
  const emptyMsg = { delete: "Nothing to delete this month.", print: "No print picks this month." }[S.view];
  $("#main").innerHTML = `
    <div class="mhead"><h1>${m.name} ${S.year}</h1>
      <div class="meta"><span>${plural(m.total, "photo", "photos")}</span>
      <button class="link" data-folder="month">Open folder</button><button class="link" data-folder="report">Open month report</button></div></div>
    <div class="tabs" role="tablist">
      ${tab("delete", "del", "Delete", m.delete)}${tab("print", "prt", "Print", m.print)}
    </div>
    ${confirmBar}<div class="toolbar">${tools}</div>
    ${items.length ? `<div class="grid">${items.map((it) => cardHTML(it, S.items.indexOf(it))).join("")}</div>` : `<div class="empty">${emptyMsg}</div>`}`;
}

function renderBest() {
  S.items = S.yearData.best;
  $("#main").innerHTML = `<div class="best"><div class="mhead"><h1>Best of ${S.year}</h1>
    <div class="meta"><span>The strongest print picks of the year</span><button class="link" data-folder="year">Open year folder</button></div></div>
    ${S.items.length ? `<div class="grid">${S.items.map((it, i) => cardHTML(it, i)).join("")}</div>` : `<div class="empty">No print picks yet.</div>`}</div>`;
}

/* ------------------------------------------------------------------ videos (you decide every one) */
async function loadVideos() {
  S.vData = S.year ? await api(`/api/videos/${S.year}`) : null;
}

function videoList() {
  const all = S.vData?.items || [];
  if (S.vFilter === "big") return [...all].sort((a, b) => b.size - a.size);
  if (S.vFilter === "short") return all.filter((x) => x.duration != null && x.duration < 5).sort((a, b) => a.duration - b.duration);
  if (S.vFilter === "marked") return all.filter((x) => x.marked);
  return all;
}

function videoCard(it, i) {
  const cls = ["frame", "vid"];
  if (it.marked) cls.push("is-delete");
  if (it.done) cls.push("is-done");
  const notConf = it.marked && !it.done && !it.confirmed && S.vData.summary.confirmed > 0;
  return `<article class="${cls.join(" ")}" data-i="${i}">
    <button class="shot" data-open="${i}" aria-label="Watch ${esc(it.name)}"><img loading="lazy" src="/thumb/${it.kh}" alt="">${it.marked ? MARK_DELETE : ""}
      <span class="vbadge">▶ ${fmtDur(it.duration)}</span><span class="vsize">${esc(it.size_txt)}</span></button>
    <div class="cap"><div class="nm" title="${esc(it.name)}">${esc(it.name)}${notConf ? `<span class="newtag">not confirmed</span>` : ""}</div>
      <div class="when">${esc(it.when)}${it.place ? ", " + esc(it.place) : ""}</div></div>
    ${it.error ? `<div class="why muted">Couldn't read this video (${esc(it.error)}). Press ${openLabel(it)} to watch it.</div>` : ""}
    <div class="quick">${QBV(it.kh, "delete", "Delete", "q-del", it.marked)}${QBV(it.kh, "keep", "Keep", "q-keep", !it.marked)}</div>
    <div class="acts"><button class="btn" data-gp="${it.kh}" title="${openTitle(it)}">${openLabel(it)}</button>
      <button class="btn" data-reveal="${it.kh}" title="Show the file in its folder">Show file</button>
      ${it.marked ? `<button class="btn ${it.done ? "done-on" : ""}" data-vdone="${it.kh}" title="Tick once you've deleted it">${it.done ? doneLabel(it) : "Mark deleted"}</button>` : ""}</div>
  </article>`;
}
const QBV = (kh, d, label, cls, on) => `<button class="btn ${cls} ${on ? "on" : ""}" data-vq="${d}" data-kh="${kh}">${label}</button>`;

function renderVideos() {
  if (!S.vData) { $("#main").innerHTML = `<div class="empty loading">Loading videos…</div>`; return; }
  const s = S.vData.summary;
  S.items = videoList();
  const short = S.vData.items.filter((x) => x.duration != null && x.duration < 5).length;
  const tab = (v, label, n) => `<button class="tab del" role="tab" data-vfilter="${v}" aria-selected="${S.vFilter === v}">${label}<span class="n">${n}</span></button>`;
  let banner = "";
  if (!s.scanned) {
    banner = `<div class="confirm"><p><b>Videos haven't been looked for yet.</b> This scans your photos folder again (a minute or two), then reads each ${S.year} video's length and a still frame.</p>
      <button class="btn primary" id="readVideos">Find ${S.year} videos</button></div>`;
  } else if (s.unread) {
    banner = `<div class="confirm"><p><b>${plural(s.unread, "video still needs", "videos still need")} reading</b> (length and a still frame, about ${Math.max(1, Math.round(s.unread / 8 / 60))} min).</p>
      <button class="btn primary" id="readVideos">Read them now</button></div>`;
  }
  const left = s.marked;
  let confirmBar = "";
  if (left) {
    const how = routeSummary(s);
    const helperBtn = (primary) => `<button class="btn ${primary ? "primary" : ""}" data-helper="videos">Open the delete helper</button>`;
    if (!s.confirmed) {
      confirmBar = `<div class="confirm"><p><b>${plural(left, "video is", "videos are")} marked to delete (${fmtBytes(s.marked_bytes)}).</b> When the list is right, confirm it. Nothing is deleted until you confirm the list and then start the deleting yourself.</p>
        <button class="btn primary" data-vconfirm="1">Confirm ${plural(left, "video", "videos")}</button></div>`;
    } else if (s.unconfirmed) {
      confirmBar = `<div class="confirm"><p><b>${s.unconfirmed} added since you confirmed.</b> ${s.unconfirmed === 1 ? "It's" : "They're"} left alone until you confirm.</p>
        <button class="btn primary" data-vconfirm="1">Confirm ${s.unconfirmed === 1 ? "the new one" : `the ${s.unconfirmed} new ones`}</button>${helperBtn(false)}<button class="link" data-vconfirm="0">Undo confirmation</button></div>`;
    } else {
      confirmBar = `<div class="confirm ok"><p><b>List confirmed.</b> ${plural(s.confirmed, "video is", "videos are")} ready to delete (${fmtBytes(s.marked_bytes)})${how ? `: ${how}` : ""}.</p>
        ${helperBtn(true)}<button class="link" data-vconfirm="0">Undo confirmation</button></div>`;
    }
  }
  const empty = { all: s.scanned ? `No videos from ${S.year}.` : "", big: "No videos.", short: "No clips under 5 seconds.", marked: "Nothing marked yet. Press Delete on a video to put it here." }[S.vFilter];
  $("#main").innerHTML = `
    <div class="mhead"><h1>Videos ${S.year}</h1>
      <div class="meta"><span>${plural(s.count, "video", "videos")}${s.bytes ? `, ${fmtBytes(s.bytes)}` : ""}</span>${s.deleted ? `<span style="color:var(--ok)">${s.deleted} deleted (${fmtBytes(s.deleted_bytes)})</span>` : ""}</div></div>
    ${banner}
    <div class="tabs" role="tablist">${tab("all", "All", s.count)}${tab("big", "Biggest first", s.count)}${tab("short", "Under 5 seconds", short)}${tab("marked", "To delete", s.marked + s.deleted)}</div>
    ${confirmBar}
    <div class="toolbar"><span class="note">Nothing here is chosen for you. Click a video to watch it; <b>Delete</b> puts it on the list. Live Photo clips aren't listed: they go with their photo.</span></div>
    ${S.items.length ? `<div class="grid">${S.items.map((it, i) => videoCard(it, i)).join("")}</div>` : `<div class="empty">${empty}</div>`}`;
}

async function vquick(kh, d) {
  const r = await api("/api/video/decide", { kh, delete: d === "delete" });
  const i = S.vData.items.findIndex((x) => x.kh === kh);
  if (i >= 0) S.vData.items[i] = r.item;
  S.vData.summary = r.summary;
  toast(d === "delete" ? "On the Delete list." : "Kept.", 1500);
  afterVideoChange(kh);
}

async function vdone(kh, done) {
  const r = await api("/api/video/done", { kh, done });
  const i = S.vData.items.findIndex((x) => x.kh === kh);
  if (i >= 0) S.vData.items[i] = r.item;
  S.vData.summary = r.summary;
  afterVideoChange(kh);
}

function afterVideoChange(kh) {
  const inLb = S.lb >= 0, idx = S.lb;
  const y = window.scrollY;
  renderVideos();
  window.scrollTo(0, y);
  if (S.yearData) S.yearData.videos = S.vData.summary;
  renderRail();
  if (inLb) {
    const j = S.items.findIndex((x) => x.kh === kh);
    openLightbox(j >= 0 ? j : Math.min(idx, S.items.length - 1));
  }
}

/* ------------------------------------------------------------------ search */
async function runSearch(q, like = null, likeName = "") {
  const year = S.search?.yearOnly ?? "";
  const url = like ? `/api/like/${like}?year=${year}` : `/api/search?q=${encodeURIComponent(q)}&year=${year}`;
  if (!like) toast("Searching… (the first search loads the model, about 15 seconds)", 20000);
  const r = await api(url);
  $("#toast").hidden = true;
  closeLightbox();
  S.group = null; S.progress = false; S.start = false;
  S.search = { q, like, likeName, items: r.items, more: r.more, total: r.total, yearOnly: year };
  render();
  window.scrollTo(0, 0);
}

async function moreSearch() {
  const s = S.search;
  const url = s.like ? `/api/like/${s.like}?year=${s.yearOnly}&offset=${s.items.length}`
    : `/api/search?q=${encodeURIComponent(s.q)}&year=${s.yearOnly}&offset=${s.items.length}`;
  const r = await api(url);
  s.items = s.items.concat(r.items); s.more = r.more;
  const y = window.scrollY; render(); window.scrollTo(0, y);
}

function renderSearch() {
  const s = S.search;
  S.items = s.items;
  const years = S.state.years.map((y) => `<option value="${y.year}" ${String(s.yearOnly) === String(y.year) ? "selected" : ""}>${y.year}</option>`).join("");
  const title = s.like ? `More like ${esc(s.likeName || "this photo")}` : `“${esc(s.q)}”`;
  $("#main").innerHTML = `<div class="searchpage">
    <div class="mhead"><h1>${title}</h1>
      <div class="meta"><button class="link" id="closeSearch">Close search</button>
        <span>${s.items.length}${s.more ? "+" : ""} ${s.items.length === 1 ? "photo" : "photos"}</span>
        <label>From <select id="searchYear"><option value="">every year</option>${years}</select></label></div></div>
    <div class="toolbar"><span class="note">Closest matches first, from the years you've sorted. Photos you've already deleted are left out.
      Buttons change the decision straight away, as on the month pages.</span></div>
    ${s.items.length ? `<div class="grid">${s.items.map((it, i) => cardHTML(it, i)).join("")}</div>` : `<div class="empty">Nothing close enough. Try other words, or run more years first.</div>`}
    ${s.more ? `<p><button class="btn" id="moreSearch">Show more</button></p>` : ""}</div>`;
}

/* ------------------------------------------------------------------ progress */
async function loadOverview() { S.ov = await api("/api/overview"); }

function cellState(m) {
  if (m.analyzed < m.total) return ["unsorted", m.analyzed ? "partly sorted" : "not sorted", "·"];
  if (!m.delete) return ["none", "nothing to delete", "0"];
  if (m.deleted >= m.delete) return ["done", "all deleted", fmtBytes(m.freed_bytes)];
  if (m.confirmed && !m.unconfirmed) return ["ready", "confirmed, waiting for the helper", fmtBytes(m.left_bytes)];
  if (m.confirmed) return ["partly", "partly confirmed", fmtBytes(m.left_bytes)];
  return ["check", "list to check", fmtBytes(m.left_bytes)];
}

function renderProgress() {
  if (!S.ov) { $("#main").innerHTML = `<div class="empty loading">Loading…</div>`; return; }
  const ys = S.ov.years;
  let freed = 0, freedN = 0, ready = 0, check = 0, vMarked = 0;
  ys.forEach((y) => {
    y.months.forEach((m) => { freed += m.freed_bytes; freedN += m.freed; ready += m.ready_bytes; check += m.left_bytes - m.ready_bytes; });
    freed += y.videos.freed_bytes; freedN += y.videos.freed; ready += y.videos.ready_bytes; vMarked += y.videos.marked_bytes - y.videos.ready_bytes;
  });
  const head = MONTHS.map((n) => `<th>${n.slice(0, 3)}</th>`).join("");
  const rows = ys.map((y) => {
    const byM = Object.fromEntries(y.months.map((m) => [m.month, m]));
    let yFreed = y.videos.freed_bytes, yLeft = y.videos.marked_bytes;
    const cells = MONTHS.map((name, k) => {
      const m = byM[k + 1];
      if (!m) return `<td></td>`;
      yFreed += m.freed_bytes; yLeft += m.left_bytes;
      const [st, label, txt] = cellState(m);
      const tip = `${name} ${y.year}: ${plural(m.total, "photo", "photos")}, ${label}. ${m.delete} on the Delete list (${fmtBytes(m.left_bytes + m.freed_bytes)}), ${m.confirmed} confirmed, ${m.deleted} deleted.`;
      return `<td><button class="pcell st-${st}" data-go="${y.year}:${k + 1}" title="${esc(tip)}">${txt}</button></td>`;
    }).join("");
    const v = y.videos;
    const vtxt = !v.count ? "" : v.marked ? fmtBytes(v.marked_bytes) : v.freed ? fmtBytes(v.freed_bytes) : "0";
    const vst = !v.count ? "" : v.marked ? (v.confirmed >= v.marked ? "ready" : "check") : v.freed ? "done" : "none";
    const vcell = v.count ? `<td><button class="pcell st-${vst}" data-govideos="${y.year}" title="${plural(v.count, "video", "videos")} (${fmtBytes(v.bytes)}), ${v.marked} marked, ${v.freed} deleted">${vtxt}</button></td>` : S.ov.videos_scanned ? `<td></td>` : `<td class="muted" title="Videos not looked for yet">–</td>`;
    return `<tr><th class="yr">${y.year}</th>${cells}${vcell}<td class="tot">${yFreed ? `<span class="ok">${fmtBytes(yFreed)} freed</span>` : ""}${yLeft ? `<span>${fmtBytes(yLeft)} to go</span>` : ""}</td></tr>`;
  }).join("");
  $("#main").innerHTML = `<div class="progresspage">
    <div class="mhead"><h1>Progress</h1><div class="meta"><span>Every year, month by month. Sizes show how much space each Delete list frees.</span></div></div>
    <div class="tiles">
      <div class="tile ok"><b>${fmtBytes(freed)}</b><span>freed so far (${plural(freedN, "photo or video", "photos and videos")})</span></div>
      <div class="tile ready"><b>${fmtBytes(ready)}</b><span>confirmed, waiting for the delete helper</span></div>
      <div class="tile tocheck"><b>${fmtBytes(check)}</b><span>on Delete lists you haven't confirmed yet</span></div>
      <div class="tile"><b>${fmtBytes(vMarked)}</b><span>videos marked, not confirmed yet</span></div>
    </div>
    <div class="pscroll"><table class="ptable"><tr><th></th>${head}<th>Videos</th><th></th></tr>${rows}</table></div>
    <div class="plegend"><span class="pcell st-check">to check</span><span class="pcell st-partly">partly confirmed</span><span class="pcell st-ready">confirmed</span>
      <span class="pcell st-done">all deleted</span><span class="pcell st-none">nothing to delete</span><span class="pcell st-unsorted">not sorted</span>
      <span class="muted">Click a month to open its Delete list.</span></div>
    ${S.ov.videos_scanned ? "" : `<p class="muted">Videos haven't been looked for yet: open <b>Videos</b> in the left column to find them.</p>`}</div>`;
}

/* ------------------------------------------------------------------ near-duplicate group */
async function openGroup(kh) {
  const r = await api(`/api/dupes/${kh}`);
  const back = S.search ? "the search results" : S.best ? `Best of ${S.year}` : MONTHS[S.month - 1];
  closeLightbox();
  S.group = { kh, items: r.items, back };
  render();
  $("#main").scrollTop = 0; window.scrollTo(0, 0);
}

async function loadGroup() {
  const r = await api(`/api/dupes/${S.group.kh}`);
  S.group.items = r.items;
}

async function closeGroup() {
  S.group = null;
  if (S.search) S.items = S.search.items;
  await reload();
}

function renderGroup() {
  const items = S.group.items;
  S.items = items;
  const keeper = items.find((x) => x.dup_keeper);
  const toDelete = items.filter((x) => stateOf(x)[0] === "delete").length;
  $("#main").innerHTML = `<div class="group">
    <div class="mhead"><h1>Same moment: ${items.length} shots</h1>
      <div class="meta"><button class="link" id="groupBack">Back to ${esc(S.group.back)}</button>
        <span>${esc(items[0]?.when || "")}</span><span>${toDelete} on the Delete list</span></div></div>
    <div class="toolbar">
      <button class="btn primary" id="groupAgree">Agree: keep ${esc(keeper?.name || "the suggested one")}, delete the rest</button>
      <button class="btn" id="groupKeepAll">Keep all ${items.length}</button>
      <span class="note">The green one is the suggested keeper (best looking and sharpest). Click a photo to see it large; there <kbd>D</kbd> deletes and <kbd>L</kbd> keeps.</span></div>
    <div class="grid">${items.map((it, i) => cardHTML(it, i)).join("")}</div></div>`;
}

async function groupAll(agree) {
  for (const it of S.group.items) {
    const d = agree && !it.dup_keeper ? "delete" : "keep";
    await api("/api/decide", { kh: it.kh, decision: d });
  }
  await loadGroup();
  toast(agree ? "Done: the suggested one is kept, the rest are on the Delete list." : `Keeping all ${S.group.items.length}.`);
  render();
  loadYear().then(renderRail).catch(() => {});
}

function fmtRange(a, b) {
  const o = { day: "numeric", month: "long" };
  const da = new Date(a + "T12:00"), db = new Date(b + "T12:00");
  if (a === b) return da.toLocaleDateString(undefined, { ...o, year: "numeric" });
  return `${da.toLocaleDateString(undefined, o)} to ${db.toLocaleDateString(undefined, { ...o, year: "numeric" })}`;
}

function renderTravel() {
  const cards = S.places.map((p) => `<article class="place">
      <img loading="lazy" src="/thumb/${p.cover}" alt="">
      <div class="b"><h3>${esc(p.place)}</h3>
        <div class="when">${fmtRange(p.first, p.last)}, ${p.days} ${p.days === 1 ? "day" : "days"}${p.trips > 1 ? ` in ${p.trips} visits` : ""}</div>
        <div class="cities">${esc(p.cities.join(", "))}</div>
        <div class="muted" style="font-size:13px">${plural(p.count, "photo", "photos")}${p.prints ? `, ${plural(p.prints, "print pick", "print picks")}` : ""}${p.book ? `, <b style="color:var(--ok)">${p.book} in the book</b>` : ""}</div>
        <div class="acts"><button class="btn primary" data-pick="${esc(p.place)}">Choose book photos</button>
          <button class="btn" data-place="${esc(p.place)}" data-what="travel">Open folder</button>
          <button class="btn" data-place="${esc(p.place)}" data-what="travelpage">Open page</button></div></div>
    </article>`).join("");
  const home = S.home ? `away from home (${esc(S.home)})` : "away from home";
  const homeSet = S.state.settings.home_country || S.state.settings.home_region;
  $("#main").innerHTML = `<div class="mhead"><h1>Travel ${S.year}</h1>
    <div class="meta"><span>Photos taken ${home}, one folder per place</span>
    <button class="link" data-folder="travel">Open Travel folder</button>
    ${homeSet ? "" : `<button class="link" id="setHome" title="Home was worked out from where most of your photos were taken">Not your home? Change it in Settings</button>`}</div></div>
    ${cards ? `<div class="places">${cards}</div>` : `<div class="empty">No trips found in ${S.year}. A place needs location (GPS) on at least ${S.state.settings.travel_min_photos} photos.</div>`}`;
}

/* ------------------------------------------------------------------ travel book */
const MARK_BOOK = `<svg class="mark bk" viewBox="0 0 400 300" preserveAspectRatio="none" aria-hidden="true">
  <path vector-effect="non-scaling-stroke" d="M20,46 Q32,58 44,78 Q72,34 112,14"/></svg>`;

async function openPlace(name) {
  S.place = name; S.bookFilter = "all"; S.travel = true; S.best = false;
  S.placeData = await api(`/api/travel/${S.year}/place?name=${encodeURIComponent(name)}`);
  S.placeAll = S.placeData.items;
  render();
  window.scrollTo(0, 0);
}

function bookFiltered() {
  const all = S.placeAll;
  if (S.bookFilter === "in") return all.filter((x) => x.in_book);
  if (S.bookFilter === "out") return all.filter((x) => !x.in_book);
  return all;
}

function dayCities(day) {
  const n = {};
  S.placeAll.filter((x) => x.day === day && x.place).forEach((x) => { const c = x.place.split(",")[0]; n[c] = (n[c] || 0) + 1; });
  return Object.keys(n).sort((a, b) => n[b] - n[a]);
}

function placeCard(it, i) {
  const time = (it.when || "").split(", ").pop();
  const city = it.place ? ", " + esc(it.place.split(",")[0]) : "";
  return `<article class="frame ${it.in_book ? "is-book" : ""}" data-card="${it.kh}">
    <button class="shot" data-open="${i}" aria-label="Look closer at ${esc(it.name)}"><img loading="lazy" src="/thumb/${it.kh}" alt="">${MARK_BOOK}</button>
    <div class="cap"><div class="nm" title="${esc(it.name)}">${esc(it.name)}</div><div class="when">${esc(time)}${city}</div></div>
    ${it.final === "print" ? `<div class="why"><span class="src Auto" style="color:var(--frame)">Print pick</span></div>` : ""}
    <div class="acts"><button class="btn ${it.in_book ? "book-on" : ""}" data-book="${it.kh}">${it.in_book ? "In the book ✓" : "Add to book"}</button>
      <button class="btn" data-gp="${it.kh}" title="${openTitle(it)}">${openLabel(it)}</button></div>
  </article>`;
}

function renderPlace() {
  const all = S.placeAll;
  const inN = all.filter((x) => x.in_book).length;
  S.items = bookFiltered();
  const multi = S.placeData.visits > 1;
  let body = "", visit = null, day = null, open = false;
  S.items.forEach((it, i) => {
    if (multi && it.visit !== visit) {
      if (open) { body += "</div>"; open = false; }
      const v = all.filter((x) => x.visit === it.visit);
      body += `<h2 class="visit">Visit ${it.visit}<span>${fmtRange(v[0].day, v[v.length - 1].day)}</span></h2>`;
      visit = it.visit; day = null;
    }
    if (it.day !== day) {
      if (open) body += "</div>";
      const d = new Date(it.day + "T12:00");
      body += `<div class="dayhead"><h3>Day ${it.day_n}</h3><span>${d.toLocaleDateString(undefined, { weekday: "long", day: "numeric", month: "long" })}</span>
        <span class="muted">${esc(dayCities(it.day).join(", "))}</span></div><div class="grid">`;
      open = true; day = it.day;
    }
    body += placeCard(it, i);
  });
  if (open) body += "</div>";
  const tab = (v, label, n) => `<button class="tab bk" role="tab" data-bookfilter="${v}" aria-selected="${S.bookFilter === v}">${label}<span class="n">${n}</span></button>`;
  const empty = { in: "Nothing in the book yet. Click Add to book on a photo, or open it and press B.", out: "Every photo is in the book.", all: "No photos." }[S.bookFilter];
  $("#main").innerHTML = `
    <div class="mhead"><h1>${esc(S.place)} ${S.year}</h1>
      <div class="meta"><button class="link" data-travel>All places</button>
        <span>${plural(all.length, "photo", "photos")}</span><span style="color:var(--ok)"><b>${inN}</b> in the book</span>
        <button class="link" data-place="${esc(S.place)}" data-what="book">Open Book folder</button></div></div>
    <div class="tabs" role="tablist">${tab("all", "All", all.length)}${tab("in", "In the book", inN)}${tab("out", "Not in the book", all.length - inN)}</div>
    <div class="toolbar"><span class="note">Pick the photos for this place's travel book. Each one you add is copied to the <b>Book</b> folder straight away, at full size and in date order.
      In the large view, press <kbd>B</kbd> to add or remove.</span></div>
    ${S.items.length ? body : `<div class="empty">${empty}</div>`}`;
}

async function toggleBook(kh) {
  const it = S.placeAll.find((x) => x.kh === kh);
  if (!it) return;
  const r = await api("/api/book", { kh, on: !it.in_book });
  it.in_book = r.in_book;
  const pl = S.places.find((p) => p.place === S.place);
  if (pl) pl.book = r.book;
  const inLb = S.lb >= 0;
  const idx = S.lb;
  if (S.bookFilter !== "all") {           // the photo leaves this filtered list
    renderPlace();
    if (inLb) openLightbox(Math.min(idx, S.items.length - 1));
    return;
  }
  const card = document.querySelector(`[data-card="${kh}"]`);
  if (card) {
    card.classList.toggle("is-book", it.in_book);
    const b = card.querySelector("[data-book]");
    b.classList.toggle("book-on", it.in_book);
    b.textContent = it.in_book ? "In the book ✓" : "Add to book";
  }
  const inN = S.placeAll.filter((x) => x.in_book).length;
  $$(".mhead .meta b").forEach((el) => (el.textContent = inN));
  $$(".tabs [data-bookfilter] .n").forEach((el) => {
    const v = el.parentElement.dataset.bookfilter;
    el.textContent = v === "in" ? inN : v === "out" ? S.placeAll.length - inN : S.placeAll.length;
  });
  if (inLb) openLightbox(idx);
}

/* ------------------------------------------------------------------ actions */
/* Where to go after a change: the photo itself if it's still in the list, else the one after it. */
function nextIndex(before, kh) {
  const pos = new Map(S.items.map((x, i) => [x.kh, i]));
  for (const x of before.slice(Math.max(0, before.findIndex((y) => y.kh === kh)))) if (pos.has(x.kh)) return pos.get(x.kh);
  return S.items.length - 1;
}

/* Load what the current page shows again after decisions changed. */
async function reload() {
  if (S.group) await loadGroup();
  else if (S.search) await freshen([], S.search.items.map((x) => x.kh));
  await loadYear();
  if (onMonthPage() && !S.group) await loadMonth();
  const y = window.scrollY; render(); window.scrollTo(0, y);
}

/* Search results stay where they are; only their decisions are brought up to date. */
async function freshen(items, khs) {
  const now = new Map(items.map((x) => [x.kh, x]));
  if (khs) (await api("/api/items", { khs })).items.forEach((x) => now.set(x.kh, x));
  S.search.items = S.search.items.map((x) => (now.has(x.kh) ? { ...now.get(x.kh), score: x.score } : x));
}

async function decide(kh, decision) {
  const before = S.items, was = before.find((x) => x.kh === kh);
  const res = await api("/api/decide", { kh, decision });
  const view = S.group ? "group" : S.search ? "search" : S.best ? "print" : S.view;
  const msg = decision === "auto" ? "Back to the automatic suggestion."
    : decision === "keep" ? "Kept: off the Delete list."
    : decision === "ignore" ? (view === "print" ? "Off the Print list." : view === "search" ? "Kept." : "Ignored: left alone.")
    : decision === "print" ? "Print ✓"
    : res.regrouped ? "On the Delete list. The next best shot of that moment is kept instead." : "On the Delete list.";
  S.undo = was ? { kh, decision: was.user || "auto" } : null;
  toast(msg, 5000, !!S.undo);
  if (!S.group && !S.search && !S.best) {   // show the change at once; counts follow
    S.items = res.item.final === view ? before.map((x) => (x.kh === kh ? res.item : x)) : before.filter((x) => x.kh !== kh);
    render();
  } else if (S.search && !S.group) await freshen([res.item]);
  await reload();
  return nextIndex(before, kh);
}

async function quick(kh, decision) {
  const inLb = S.lb >= 0;
  const next = await decide(kh, decision);
  if (inLb) openLightbox(next);
}

async function undo() {
  const u = S.undo;
  if (!u) return;
  S.undo = null;
  const inLb = S.lb >= 0;
  await api("/api/decide", u);
  await reload();
  toast("Undone.", 1500);
  const i = S.items.findIndex((x) => x.kh === u.kh);
  if (inLb && i >= 0) openLightbox(i);
}

async function setDone(kh, done) {
  await api("/api/done", { kh, done });
  await reload();
}

async function folder(what) {
  try { await api("/api/open_folder", { year: S.year, month: S.month, what }); } catch (e) { fail(e); }
}

/* Choosing a folder only fills in the field: Scan folder or Save uses it. */
async function browse(kind) {
  try {
    const { path } = await api("/api/browse", { kind });
    if (!path) return;
    if ($("#settings").hidden) { S.typed = path; $("#wLib").value = path; $("#scan").focus(); return; }
    $(kind === "library" ? "#libDir" : "#outDir").value = path;
    $("#saveNote").textContent = "Not saved yet.";
  } catch (e) { fail(e); }
}

/* Another photos folder was chosen in Settings: its years aren't known until it is scanned. */
async function folderChanged() {
  $("#settings").hidden = true;
  resetViews(); S.start = true; S.typed = null;
  await loadState(); render(); window.scrollTo(0, 0);
  toast("Photos folder changed. Press Scan folder to find its years.", 6000);
  $("#scan")?.focus();
}

async function startJob(path, body) {
  try { await api(path, body); poll(); } catch (e) { fail(e); }
}

/* ------------------------------------------------------------------ progress */
function fmtEta(s) {
  if (s == null) return "";
  if (s < 60) return "under a minute left";
  const m = Math.round(s / 60);
  return m < 90 ? `about ${m} min left` : `about ${(m / 60).toFixed(1)} h left`;
}

async function poll() {
  if (S.polling) return;
  S.polling = true;
  $("#progress").hidden = false; $("#pClose").hidden = true;
  let last = null, missed = 0, failed = false;
  while (true) {
    let p;
    try { p = await api("/api/progress"); missed = 0; }
    catch (e) {
      if (++missed === 3) { $("#ptext").textContent = "Photo Curator isn't running. Start it again and this page carries on."; $("#peta").textContent = ""; }
      await sleep(missed < 3 ? 1000 : 3000); continue;
    }
    const running = p.state === "running";
    $("#run").hidden = running; $("#stop").hidden = !running;
    $("#runAll").hidden = running || (S.state?.years?.length ?? 0) < 2;
    const pct = p.total ? Math.min(100, (100 * p.done) / p.total) : running ? 3 : 100;
    $("#pfill").style.width = pct + "%";
    $("#ptext").textContent = (p.task ? p.task + ": " : "") + (p.message || "");
    $("#peta").textContent = running ? (p.total ? `${p.done.toLocaleString()} of ${p.total.toLocaleString()}, ${fmtEta(p.eta_s)}` : "") : "";
    $("#log").textContent = p.log.join("\n");
    if (p.device) showDevice(p);
    if (!running) {
      if (p.state === "error") {
        failed = true;
        $("#ptext").textContent = "Stopped: " + (p.error || "something went wrong. See the log.");
        $("#pfill").style.width = "0"; $("#pClose").hidden = false;
      }
      else if (p.state === "done" && last === "running") toast(p.message || "Done.");
      break;
    }
    last = p.state;
    if (S.year && p.year === S.year && p.month && p.month !== S._lastPolledMonth) {
      S._lastPolledMonth = p.month;
      const hadSorted = !!S.yearData && S.yearData.months.some(isSorted);
      loadYear().then(async () => {
        if (!hadSorted && S.month && onMonthPage()) { await loadMonth(); render(); } else renderRail();
      }).catch(() => {});
    }
    await sleep(1000);
  }
  S.polling = false;
  if (!failed) setTimeout(() => { if (!S.polling) $("#progress").hidden = $("#log").hidden; }, 4000);
  await refresh();
}
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

/* ------------------------------------------------------------------ lightbox */
/* Crop preview: paper shapes (long:short) and the standard sizes in each, in inches. */
const CROPS = [["2:3", 1.5, [[4, 6], [8, 12], [12, 18], [20, 30], [24, 36]]], ["4:5", 1.25, [[8, 10], [16, 20]]],
  ["3:4", 4 / 3, [[12, 16], [18, 24], [30, 40]]], ["5:7", 1.4, [[5, 7]]], ["11:14", 14 / 11, [[11, 14]]], ["1:1", 1, [[12, 12], [16, 16]]]];

function cropFit(it, sizes) {
  const lo = Math.min(it.w, it.h), hi = Math.max(it.w, it.h);
  let well = null, sharp = null;
  for (const [s, l] of sizes) {
    const dpi = Math.min(lo / s, hi / l);
    if (dpi >= 150) well = [s, l];
    if (dpi >= 300) sharp = [s, l];
  }
  return { well, sharp };
}

function cropBarHTML(it) {
  if (!it.w || !it.h) return "";
  const chips = CROPS.map(([n]) => `<button class="chip ${S.crop === n ? "on" : ""}" data-crop="${n}">${n}</button>`).join("")
    + `<button class="chip ${S.crop ? "" : "on"}" data-crop="off">Off</button>`;
  let note = "";
  if (S.crop) {
    const f = cropFit(it, CROPS.find((c) => c[0] === S.crop)[2]);
    note = f.well ? `${S.crop} paper: prints well up to <b>${f.well[0]}×${f.well[1]} in</b>${f.sharp ? `, sharp up close to ${f.sharp[0]}×${f.sharp[1]} in` : ""}.`
      : `${S.crop} paper: too small to print well.`;
  }
  return `<div class="cropbar"><div class="muted">Crop preview</div><div class="chips">${chips}</div>${note ? `<div class="cropnote">${note}</div>` : ""}</div>`;
}

function drawCrop() {
  const wrap = $("#lbCrop"), img = $("#lbImg");
  const it = S.items[S.lb];
  if (!S.crop || !it || it.kind === "video" || $("#lightbox").hidden || !img.naturalWidth) { wrap.hidden = true; return; }
  const c = CROPS.find((x) => x[0] === S.crop);
  const a = img.naturalWidth / img.naturalHeight;
  const t = a >= 1 ? c[1] : 1 / c[1];          // same orientation as the photo
  const fw = a > t ? t / a : 1, fh = a > t ? 1 : a / t;
  const box = $(".lb-img").getBoundingClientRect(), r = img.getBoundingClientRect();
  Object.assign(wrap.style, { left: `${r.left - box.left}px`, top: `${r.top - box.top}px`, width: `${r.width}px`, height: `${r.height}px` });
  Object.assign(wrap.firstElementChild.style, { left: `${((1 - fw) / 2) * 100}%`, top: `${((1 - fh) / 2) * 100}%`, width: `${fw * 100}%`, height: `${fh * 100}%` });
  wrap.firstElementChild.textContent = S.crop;
  wrap.hidden = false;
}

function stopVideo() {
  const v = $("#lbVid");
  if (!v.dataset.kh) return;
  v.pause(); v.removeAttribute("src"); v.removeAttribute("poster"); v.load(); v.dataset.kh = "";
}

/* The photo before (-1) or after (1), without the deleted ones when they're hidden. */
function neighbour(i, step) {
  const hide = S.hideDone && S.view === "delete" && onMonthPage() && !S.group;
  do i += step; while (hide && S.items[i]?.done);
  return S.items[i] ? i : -1;
}
function goTo(step) { const i = neighbour(S.lb, step); if (i >= 0) openLightbox(i); }
function lbArrows(i) {
  $("#lbPrev").disabled = neighbour(i, -1) < 0;
  $("#lbNext").disabled = neighbour(i, 1) < 0;
}
function lbError(msg) { $("#lbErr").innerHTML = msg; $("#lbErr").hidden = !msg; }

function openVideoLightbox(it, i) {
  $("#lbImg").hidden = true; $("#lbCrop").hidden = true;
  const v = $("#lbVid");
  v.hidden = false;
  if (v.dataset.kh !== it.kh) {
    stopVideo();
    v.dataset.kh = it.kh; v.poster = `/thumb/${it.kh}`; v.src = `/video/${it.kh}`;
    lbError("");
    v.play().catch(() => {});
  }
  const rows = [["When", it.when + (it.place ? ", " + it.place : "")], ["Length", fmtDur(it.duration)], ["Size", it.size_txt],
    ["Picture", it.width ? `${it.width}×${it.height}` : ""], ["File", it.name]].filter(([, x]) => x);
  const status = it.done ? `<p><span class="state s-keep">${doneLabel(it)}</span></p>`
    : it.marked ? `<p><span class="state s-delete">On the Delete list</span>${it.confirmed ? " · confirmed" : ""}</p>` : `<p><span class="state s-keep">Kept</span></p>`;
  $(".keys").innerHTML = `<p><kbd>←</kbd><kbd>→</kbd> previous / next</p><p><kbd>D</kbd> delete <kbd>L</kbd> keep <kbd>Space</kbd> play / pause</p><p>${openKeyHint()}</p><p><kbd>Esc</kbd> close</p>`;
  $("#lbInfo").innerHTML = `<h2>${esc(it.name)}</h2><div class="muted">${i + 1} of ${S.items.length}</div>${status}
    <div class="quick">${QBV(it.kh, "delete", "Delete", "q-del", it.marked)}${QBV(it.kh, "keep", "Keep", "q-keep", !it.marked)}</div>
    <dl>${rows.map(([k, x]) => `<dt>${k}</dt><dd>${esc(x)}</dd>`).join("")}</dl>
    <div class="acts"><button class="btn" data-gp="${it.kh}" title="${openTitle(it)}">${openLabel(it)}</button>
      <button class="btn" data-reveal="${it.kh}">Show file</button>
      ${it.marked ? `<button class="btn ${it.done ? "done-on" : ""}" data-vdone="${it.kh}">${it.done ? doneLabel(it) : "Mark deleted"}</button>` : ""}</div>`;
}

function openLightbox(i) {
  S.lb = i;
  const it = S.items[i];
  if (!it) return closeLightbox();
  $("#lightbox").hidden = false;
  lbArrows(i);
  if (it.kind === "video") return openVideoLightbox(it, i);
  stopVideo(); $("#lbVid").hidden = true; lbError("");
  const img = $("#lbImg");
  img.hidden = false;
  $("#lbCrop").hidden = true;
  img.onload = drawCrop;
  img.onerror = () => { if (S.lb >= 0) lbError("This photo can't be opened. Is the drive it's on still connected?"); };
  img.src = `/preview/${it.kh}`;
  if (img.complete) requestAnimationFrame(drawCrop);
  const view = S.place ? "travel" : S.group ? "group" : S.search ? "search" : S.best ? "print" : S.view;
  const rows = [
    ["When", (S.search ? withYear(it.when, it.year) : it.when) + (it.place ? ", " + it.place : "")],
    ["Looks like", it.cat], ["Aesthetic", it.aes != null ? `${it.aes} / 10` : ""], ["Sharpness", it.sharp],
    ["Size", `${it.mp} MP`], ["Prints well up to", it.sizes?.wall], ["Sharp up close to", it.sizes?.sharp],
    ["No-crop sizes", (it.sizes?.nocrop || []).join(", ")],
  ].filter(([, v]) => v !== "" && v != null);
  const status = view === "travel" ? `<p>${it.in_book ? `<b style="color:var(--ok)">In the book</b>` : "Not in the book"}${it.final === "print" ? ", print pick" : ""}</p>`
    : view === "group" || view === "search" ? `<p>${it.dup_keeper && view === "group" ? `<span class="keeptag">Suggested keep</span> ` : ""}<span class="state s-${stateOf(it)[0]}">${stateOf(it)[1]}</span></p>${it.reason ? `<p class="muted">${esc(it.reason)}</p>` : ""}`
    : `<p><span class="src ${it.source}">${it.source}</span>${esc(it.reason)}</p>`;
  const like = `<button class="btn" data-like="${it.kh}" title="Photos that look like this one, from every year">More like this</button>`;
  const openBtn = `<button class="btn" data-gp="${it.kh}" title="${openTitle(it)}">${openLabel(it)}</button>`;
  const actions = view === "travel"
    ? `<button class="btn ${it.in_book ? "book-on" : ""}" data-book="${it.kh}">${it.in_book ? "In the book ✓" : "Add to book"}</button>
       ${openBtn}<button class="btn" data-reveal="${it.kh}">Show file</button>${like}`
    : `${openBtn}
    <button class="btn" data-reveal="${it.kh}">Show file</button>${like}
    ${view === "delete" ? `<button class="btn ${it.done ? "done-on" : ""}" data-done="${it.kh}">${it.done ? doneLabel(it) : "Mark deleted"}</button>` : ""}
    ${decisionSelect(it)}`;
  const nav = `<p><kbd>←</kbd><kbd>→</kbd> previous / next</p>`, close = `<p>${openKeyHint()} <kbd>Z</kbd> undo <kbd>Esc</kbd> close</p>`;
  $(".keys").innerHTML = view === "travel"
    ? `${nav}<p><kbd>B</kbd> add to or remove from the book</p><p>${openKeyHint()} <kbd>Esc</kbd> close</p>`
    : view === "group" || view === "search" ? `${nav}<p><kbd>D</kbd> delete <kbd>L</kbd> keep <kbd>P</kbd> print</p>${close}`
    : `${nav}<p><kbd>D</kbd> delete <kbd>P</kbd> print <kbd>L</kbd> leave alone</p>${view === "delete" ? `<p><kbd>X</kbd> mark deleted</p>` : ""}${close}`;
  $("#lbInfo").innerHTML = `<h2>${esc(it.name)}</h2><div class="muted">${i + 1} of ${S.items.length}</div>${status}
    ${view === "travel" ? "" : quickHTML(it, view) + dupHTML(it)}
    <dl>${rows.map(([k, v]) => `<dt>${k}</dt><dd>${esc(v)}</dd>`).join("")}</dl>
    ${cropBarHTML(it)}
    <div class="acts">${actions}</div>`;
}
function closeLightbox() { if (S.lb >= 0) S.lbLast = S.lb; $("#lightbox").hidden = true; S.lb = -1; $("#lbImg").removeAttribute("src"); $("#lbCrop").hidden = true; stopVideo(); }

/* ------------------------------------------------------------------ delete helper */
/* One place to delete what's on the confirmed lists, the right way for where each item lives:
   Google Photos (a browser window the helper drives), files on this computer and iCloud copies
   (the Recycle Bin / Trash), and a Mac Photos library (an album to delete from in Photos). */
const ROUTES = ["google", "nolink", "local", "icloud", "apple", "unconfirmed"];
const readyOf = (c) => (c.google || 0) + (c.nolink || 0) + (c.local || 0) + (c.icloud || 0) + (c.apple || 0);

/* scope: "" for the whole year, a month number, or "videos". Left out: keep the current one. */
async function openHelper(scope) {
  if (scope !== undefined) { S.hScope = String(scope); S.trashAsk = null; S.photosAsk = false; S.albumMsg = ""; }
  $("#settings").hidden = true;
  $("#helper").hidden = false;
  S.helperOpen = true;
  await refreshHelper(true);
  pollHelper();
}

function closeHelper() {
  $("#helper").hidden = true;
  S.helperOpen = false; S.hAsk = false; S.trashAsk = null; S.photosAsk = false;
}

const hScopeArg = () => S.hScope === "videos" ? "videos" : S.hScope ? Number(S.hScope) : null;

async function refreshHelper(force = false) {
  if (!S.year) return null;
  const h = await api(`/api/helper?year=${S.year}`);
  const counts = h.months.map((m) => ROUTES.map((k) => m[k]).join(",")).join(";") + "/" + ROUTES.map((k) => h.videos[k]).join(",");
  const sig = [h.state, h.done, h.trashed, h.failed, h.not_found, h.browser_open, h.log.length, counts].join("|");
  if (force || sig !== S.helperSig) { S.helperSig = sig; renderHelper(h); }
  return h;
}

async function pollHelper() {
  if (S.helperPolling) return;
  S.helperPolling = true;
  let wasRunning = false, missed = 0;
  while (true) {
    let h;
    try { h = await refreshHelper(); missed = 0; }
    catch (e) { if (++missed === 3) fail(e); if (!S.helperOpen) break; await sleep(missed < 3 ? 1000 : 3000); continue; }
    const running = h && (h.state === "running" || h.state === "paused");
    if (wasRunning && !running) { await refresh(); toast(h.message || "The delete helper finished.", 6000); }
    wasRunning = running;
    if (!running && !S.helperOpen) break;
    await sleep(1000);
  }
  S.helperPolling = false;
}

function helperStatus(h, running) {
  if (!running && !["done", "stopped", "error"].includes(h.state)) return "";
  const head = { running: "Working", paused: "Paused", done: "Finished", stopped: "Stopped", error: "Stopped" }[h.state];
  return `<div class="hstate ${h.state}"><b>${head}</b>
      <div class="hcount">${h.trashed} <span class="muted" style="font-size:16px">of ${h.total} moved to Google Photos Trash</span></div>
      ${h.current && running ? `<p class="muted">Now: ${esc(h.current)}</p>` : ""}
      ${h.already || h.not_found || h.failed || h.skipped ? `<p class="muted">${h.already} already gone (deleted by you earlier), ${h.not_found} not found, ${h.failed} not confirmed, ${h.skipped} skipped</p>` : ""}
      ${h.state === "paused" ? (h.paused_kind === "stack"
        ? `<p><b>The first 3 stacked photos are in Trash.</b> Google had grouped each with a similar photo, and the helper chose <i>Current photo only</i>. Check at <a href="https://photos.google.com/trash" target="_blank">photos.google.com/trash</a> that only photos from your Delete list are there. The photos they were grouped with should still be in your library, unless they were on your list too. Then continue.</p>`
        : `<p><b>The first 3 ${h.paused_kind === "video" ? "videos" : "photos"} are in Trash.</b> Check them at <a href="https://photos.google.com/trash" target="_blank">photos.google.com/trash</a>, then continue.</p>`) + `
        <span class="row gap"><button class="btn primary" id="hContinue">Continue</button><button class="btn danger" id="hStop">Stop</button></span>` : ""}
      ${h.state === "running" ? `<span class="row gap"><button class="btn danger" id="hStop">Stop</button></span>` : ""}
      ${!running && h.message ? `<p>${esc(h.message)}</p>` : ""}
    </div>
    ${h.log.length ? `<pre class="hlog">${esc(h.log.join("\n"))}</pre>` : ""}
    ${h.log_file ? `<button class="link" id="hLog">Open the log file</button>` : ""}`;
}

function renderHelper(h) {
  const withReady = h.months.filter((m) => readyOf(m));
  const vReady = readyOf(h.videos);
  if (S.hScope === "videos" ? !vReady : S.hScope && !withReady.some((m) => String(m.month) === S.hScope)) S.hScope = "";
  const c = Object.fromEntries(ROUTES.map((k) => [k, 0]));
  const add = (x) => ROUTES.forEach((k) => { c[k] += (x && x[k]) || 0; });
  if (S.hScope === "videos") add(h.videos);
  else if (S.hScope) add(h.months.find((m) => String(m.month) === S.hScope));
  else { h.months.forEach(add); add(h.videos); }

  const [one, many] = S.hScope === "videos" ? ["video", "videos"] : !S.hScope && vReady ? ["item", "items"] : ["photo", "photos"];
  const n = (k) => plural(c[k], one, many);
  const them = (k) => c[k] === 1 ? "it" : "them";
  const scope = S.hScope;
  const bin = trashName();
  const platform = S.state.platform;
  const running = h.state === "running" || h.state === "paused";
  const status = helperStatus(h, running);
  const sec = (title, count, body) => `<section class="hsrc"><h3>${title}${count ? `<span class="n">${count.toLocaleString()}</span>` : ""}</h3>${body}</section>`;
  const trashBtn = (k) => S.trashAsk && S.trashAsk.source === k
    ? `<span class="ask"><b>Move ${n(k)} to the ${bin}?</b> You can put ${them(k)} back from there.
        <button class="btn danger-solid" data-trashgo="${scope}" data-source="${k}">Yes, move ${them(k)}</button><button class="link" data-trashno>Cancel</button></span>`
    : `<button class="btn" data-trash="${scope}" data-source="${k}">Move ${n(k)} to the ${bin}…</button>`;

  const total = h.months.reduce((a, m) => a + readyOf(m), 0) + vReady;
  const opts = withReady.map((m) => `<option value="${m.month}" ${scope === String(m.month) ? "selected" : ""}>Only ${m.name} (${readyOf(m)})</option>`).join("")
    + (vReady ? `<option value="videos" ${scope === "videos" ? "selected" : ""}>Only videos (${vReady})</option>` : "");
  const pick = total ? `<label class="field">What to delete <select id="hScope"><option value="">Everything confirmed in ${S.year} (${total})</option>${opts}</select></label>` : "";

  let google = "";
  if (c.google || c.nolink || status) {
    const steps = running || !c.google ? "" : `
      <ol class="hsteps">
        <li><b>Open the helper's browser.</b> A separate ${esc(h.browser || "Chrome")} window with its own profile, so your normal browser isn't touched. Sign in to Google Photos there the first time.
          ${h.browser_open ? `<p class="okline">The window is open. Make sure it shows your Google Photos.</p>` : `<p><button class="btn" id="hBrowser">Open browser window</button></p>`}</li>
        <li><b>Start.</b> It opens each one, moves it to Trash (never "delete permanently"), checks it went, and marks it deleted here. It does 3, then pauses for you to check, and stops on its own if anything looks wrong.
          <div id="hAsk" ${S.hAsk ? "" : "hidden"}><p><b>Move ${n("google")} to Google Photos Trash?</b> ${c.google === 1 ? "It stays" : "They stay"} restorable there for 60 days.</p>
            <span class="row gap"><button class="btn primary" id="hGo">Yes, start</button><button class="btn" id="hCancel">Cancel</button></span></div>
          <p ${S.hAsk ? "hidden" : ""}><button class="btn primary" id="hStart" ${h.browser_open ? "" : "disabled"}>Start</button>
            ${h.browser_open ? "" : `<span class="muted small">Open the browser window first.</span>`}</p></li>
      </ol>`;
    const nolink = c.nolink ? `<p class="muted small">${plural(c.nolink, `${one} has`, `${many} have`)} no Google Photos link (no Takeout .json file was found for ${them("nolink")}).
      Open ${c.nolink === 1 ? "it" : "each one"} from the Delete list with <b>Search Google Photos</b>, delete ${them("nolink")} there, then press <b>Mark deleted</b>.</p>` : "";
    google = sec("Google Photos", c.google + c.nolink, `<p class="muted">From a Google Takeout. The helper moves them to Google Photos Trash in a separate browser window, one at a time, while you watch or do something else.</p>${status}${steps}${nolink}`);
  }

  const files = c.local ? sec("Files on this computer", c.local,
    `<p class="muted">From folders, phone backups and memory cards. Each one goes to the ${bin} together with its Live Photo clip, RAW file and unedited original, so you can put it back from there.</p>
     <p>${trashBtn("local")}</p>`) : "";

  const icloud = c.icloud ? sec("iCloud Photos", c.icloud, `
    ${platform === "windows" ? `<p><b>In the iCloud Photos folder of iCloud for Windows?</b> Moving ${them("icloud")} to the ${bin} deletes ${them("icloud")} from iCloud and your other devices too. You can get ${them("icloud")} back from Recently Deleted in Photos for 30 days.</p>` : ""}
    <p><b>${platform === "windows" ? "A download" : "Downloaded"}</b> from privacy.apple.com or icloud.com? Moving ${them("icloud")} to the ${bin} only removes the copy on this computer.
      Then delete ${them("icloud")} in iCloud as well: in Photos on your iPhone, iPad or Mac, or at icloud.com/photos. The Delete list shows when each one was taken.</p>
    <p class="row gap">${trashBtn("icloud")}<a class="btn" href="https://www.icloud.com/photos/" target="_blank" rel="noopener">Open icloud.com/photos</a></p>`) : "";

  let apple = "";
  if (c.apple) {
    const mark = S.photosAsk
      ? `<span class="ask"><b>Deleted ${them("apple")} in Photos?</b> This only ticks ${them("apple")} off here.
          <button class="btn primary" id="hPhotosGo">Yes, mark ${them("apple")} deleted</button><button class="link" id="hPhotosNo">Cancel</button></span>`
      : `<button class="btn" id="hPhotosDone">Mark ${n("apple")} deleted…</button>`;
    apple = sec("Mac Photos library", c.apple, platform === "mac" ? `
      <p class="muted">Photo Curator never changes a Photos library, so these are deleted in the Photos app. The helper gathers them for you.</p>
      <ol class="hsteps">
        <li><b>Put them in an album.</b> Makes the album “${esc(h.album)}” in Photos, holding ${c.apple === 1 ? `just this ${one}` : `exactly these ${n("apple")}`}. The first time, macOS asks whether Photo Curator may control Photos.
          <p><button class="btn" id="hAlbum" ${S.albumBusy ? "disabled" : ""}>${S.albumBusy ? "Making the album…" : "Make the album"}</button></p>${S.albumMsg ? `<p class="small">${esc(S.albumMsg)}</p>` : ""}</li>
        <li><b>Delete them in Photos.</b> Open the album, press <kbd>⌘</kbd> <kbd>A</kbd> to select everything, then <kbd>⌘</kbd> <kbd>Delete</kbd>.
          (Command-Delete deletes them from the library; Delete alone only takes them out of the album.) You can get them back from Recently Deleted for 30 days.</li>
        <li><b>Tick them off here.</b><p>${mark}</p></li>
      </ol>`
      : `<p class="muted">Photo Curator never changes a Photos library, so these are deleted in the Photos app on your Mac. The Delete list shows when each one was taken.
          Running Photo Curator on the Mac itself is quicker: there it gathers them in an album for you.</p><p>${mark}</p>`);
  }

  const unconf = c.unconfirmed ? `<p class="muted small">${plural(c.unconfirmed, `${one} on a list you haven't confirmed is`, `${many} on lists you haven't confirmed are`)} left alone until you confirm ${them("unconfirmed")}.</p>` : "";
  const nothing = readyOf(c) || status ? "" : `
    <p><b>Nothing is ready yet.</b> Check a month's Delete list and confirm it, then come back here.</p>
    <p class="muted">How each kind of photo is deleted:</p>
    <ul class="hwhere">
      <li><b>Google Photos</b> (from a Takeout): moved to Google Photos Trash in a separate browser window the helper works in.</li>
      <li><b>Files on this computer</b>: moved to the ${bin}, with their Live Photo clips and RAW files.</li>
      <li><b>iCloud</b>: moved to the ${bin}. A downloaded copy also needs deleting in iCloud itself.</li>
      <li><b>Mac Photos library</b>: gathered in an album, ready to delete in the Photos app.</li>
    </ul>`;
  $("#helperBody").innerHTML = `<p class="muted">Deletes what's on your confirmed Delete lists, the right way for where each ${one} lives. Nothing happens until you press a button here.</p>
    ${pick}${google}${files}${icloud}${apple}${unconf}${nothing}`;
}

/* ------------------------------------------------------------------ settings */
const DEL_TEXT = { gentle: "Only clear junk: screenshots, receipts, black frames, very blurry shots and near-identical repeats.", balanced: "Recommended. Junk, blurry shots and the weaker shots of the same moment. Borderline photos are left alone.", thorough: "Stricter, and also lists borderline photos: possible junk, soft focus and dull shots. Expect longer lists." };
const PRT_TEXT = { picky: "Only standouts.", balanced: "Recommended.", generous: "More print picks. Expect to weed some out." };
const ADV = [["blur_hard", "Very blurry below (sharpness)"], ["blur_soft", "Soft below (sharpness)"], ["junk_sure", "Junk: sure at (0–1)"],
  ["junk_maybe", "Possible junk at (0–1, Thorough only)"], ["low_aes", "Dull below (aesthetic, Thorough only)"], ["dup_sim", "Same moment at (similarity 0–1)"],
  ["print_sure", "Print scenery at (aesthetic)"], ["print_other", "Print other photos at (aesthetic)"]];

function fillSettings() {
  const s = S.state.settings;
  $("#libDir").value = s.library_dir || "";
  $("#outDir").value = s.output_dir || "";
  const radios = (name, list, text, cur) => list.map((v) => `<label class="opt"><input type="radio" name="${name}" value="${v}" ${v === cur ? "checked" : ""}>
    <span>${v[0].toUpperCase() + v.slice(1)}</span><small>${text[v]}</small></label>`).join("");
  $("#delStrict").innerHTML = `<legend>Deleting</legend>` + radios("del", S.state.delete_presets, DEL_TEXT, s.delete_strictness);
  $("#prtStrict").innerHTML = `<legend>Printing</legend>` + radios("prt", S.state.print_presets, PRT_TEXT, s.print_pickiness);
  $("#minPx").value = s.min_print_long_side;
  $("#dupOn").checked = s.dup_detection !== false;
  $("#homeRegion").value = s.home_region || ""; $("#homeCountry").value = s.home_country || "";
  const det = S.state.home_detected || "";
  $("#homeRegion").placeholder = det ? `Detected: ${det.split(", ").slice(0, -1).join(", ") || "none"}` : "Detected from your photos";
  $("#homeCountry").placeholder = det ? `Detected: ${det.split(", ").pop()}` : "Auto";
  $("#travelMin").value = s.travel_min_photos;
  $("#version").textContent = `Photo Curator ${S.state.version || ""}`;
  $("#helperBrowser").value = s.helper_browser || "auto";
  const adv = s.advanced || {};
  $("#advanced").innerHTML = ADV.map(([k, l]) => `<label>${l}<input type="number" step="any" data-adv="${k}" value="${adv[k] ?? ""}" placeholder="${S.state.thresholds[k]}"></label>`).join("");
  $("#saveNote").textContent = "";
}

/* Saves, and returns true when another photos folder was chosen. */
async function saveSettings() {
  const folderWas = S.state.settings.library_dir;
  const advanced = {};
  $$("[data-adv]").forEach((el) => { if (el.value !== "") advanced[el.dataset.adv] = Number(el.value); });
  await api("/api/settings", {
    library_dir: $("#libDir").value.trim(), output_dir: $("#outDir").value.trim(),
    delete_strictness: $("input[name=del]:checked")?.value, print_pickiness: $("input[name=prt]:checked")?.value,
    min_print_long_side: $("#minPx").value, dup_detection: $("#dupOn").checked, advanced,
    home_region: $("#homeRegion").value.trim(), home_country: $("#homeCountry").value.trim().toUpperCase(),
    travel_min_photos: $("#travelMin").value,
    helper_browser: $("#helperBrowser").value,
  });
  await loadState();
  fillSettings();
  $("#saveNote").textContent = "Saved.";
  return S.state.settings.library_dir !== folderWas;
}

/* ------------------------------------------------------------------ events */
function bind() {
  $("#year").addEventListener("change", async (e) => {
    // Videos and Progress stay open for the new year; the other special pages close.
    S.year = Number(e.target.value); S.month = null; S.start = false; S.best = false; S.travel = false; S.place = null; S.group = null; S.lastOpened = [];
    S.search = null;
    $("#run").textContent = `Run ${S.year}`;
    await refresh();
  });
  $("#run").addEventListener("click", () => {
    if (!S.state.settings.library_dir) { toast("Choose your photos folder first."); return; }
    startJob("/api/run", { year: S.year, rescan: true });
  });
  $("#stop").addEventListener("click", () => api("/api/cancel", {}).catch(fail));
  $("#runAll").addEventListener("click", () => {
    if (!S.state.settings.library_dir) { toast("Choose your photos folder first."); return; }
    startJob("/api/run", { year: "all" });
  });
  $("#pClose").addEventListener("click", () => { $("#progress").hidden = true; });
  $("#home").addEventListener("click", () => { closeLightbox(); resetViews(); S.start = true; render(); window.scrollTo(0, 0); });
  document.addEventListener("input", (e) => { if (e.target.id === "wLib") S.typed = e.target.value; });
  $("#logToggle").addEventListener("click", () => ($("#log").hidden = !$("#log").hidden));
  $("#searchForm").addEventListener("submit", (e) => {
    e.preventDefault();
    const q = $("#q").value.trim();
    if (!q) return;
    if (S.search) S.search.like = null;
    runSearch(q).catch(fail);
  });
  $("#openProgress").addEventListener("click", async () => {
    try { closeLightbox(); resetViews(); S.progress = true; await loadOverview(); render(); window.scrollTo(0, 0); } catch (e) { fail(e); }
  });
  $("#lbVid").addEventListener("error", () => { if ($("#lbVid").dataset.kh) lbError("This browser can't play this video. Press <b>Show file</b> to play it in your own video player."); });
  // A photo or video without a thumbnail: show the plain frame, not a broken-picture icon.
  document.addEventListener("error", (e) => { if (e.target.matches?.(".shot img, .place img")) e.target.style.visibility = "hidden"; }, true);
  window.addEventListener("resize", () => { if (S.lb >= 0) drawCrop(); });
  $("#openSettings").addEventListener("click", () => { fillSettings(); $("#settings").hidden = false; $("#libDir").focus(); });
  $("#saveSettings").addEventListener("click", async () => {
    try { if (await saveSettings()) await folderChanged(); } catch (e) { fail(e); }
  });
  $("#applySettings").addEventListener("click", async () => {
    try {
      if (await saveSettings()) return void await folderChanged();
      if (!S.year || !S.yearData?.months.some(isSorted)) { toast("Saved. Run a year to use the new settings."); return; }
      $("#settings").hidden = true;
      startJob("/api/reclassify", { year: S.year });
    } catch (e) { fail(e); }
  });

  document.addEventListener("click", async (e) => {
    const t = e.target.closest("button, [data-close]");
    if (!t) return;
    try {
      if (t.matches("[data-close]")) {
        const dr = t.closest(".drawer");
        if (dr) { if (dr.id === "helper") closeHelper(); else dr.hidden = true; } else closeLightbox();
      }
      else if (t.id === "lbPrev") { goTo(-1); }
      else if (t.id === "lbNext") { goTo(1); }
      else if (t.id === "undo") { await undo(); }
      else if (t.id === "runAllYears") { $("#runAll").click(); }
      else if (t.dataset.q) { await quick(t.dataset.kh, t.dataset.q); }
      else if (t.dataset.vq) { await vquick(t.dataset.kh, t.dataset.vq); }
      else if (t.dataset.vdone) { const it = S.vData.items.find((x) => x.kh === t.dataset.vdone); await vdone(it.kh, !it.done); }
      else if (t.dataset.vfilter) { S.vFilter = t.dataset.vfilter; renderVideos(); }
      else if (t.dataset.vconfirm) {
        const r = await api("/api/video/confirm", { year: S.year, confirm: t.dataset.vconfirm === "1" });
        toast(t.dataset.vconfirm === "1" ? "Videos confirmed. Nothing is deleted until you start it in the delete helper." : "Confirmation removed.");
        await loadVideos(); S.yearData.videos = r.summary; render();
      }
      else if (t.id === "readVideos") { startJob("/api/videos/read", { year: S.year }); }
      else if (t.hasAttribute("data-videos")) { resetViews(); S.videos = true; S.vFilter = "all"; S.vData = null; render(); await loadVideos(); render(); window.scrollTo(0, 0); }
      else if (t.dataset.like) { const it = S.items.find((x) => x.kh === t.dataset.like); await runSearch(null, t.dataset.like, it?.name); }
      else if (t.id === "closeSearch") { S.search = null; $("#q").value = ""; await refresh(); }
      else if (t.id === "moreSearch") { await moreSearch(); }
      else if (t.dataset.crop) { S.crop = t.dataset.crop === "off" ? null : t.dataset.crop; openLightbox(S.lb); }
      else if (t.dataset.go) {
        const [y, m] = t.dataset.go.split(":").map(Number);
        resetViews(); S.year = y; S.month = m; S.view = "delete"; $("#year").value = y; $("#run").textContent = `Run ${y}`;
        await refresh(); window.scrollTo(0, 0);
      }
      else if (t.dataset.govideos) {
        resetViews(); S.year = Number(t.dataset.govideos); S.videos = true; S.vFilter = "all"; $("#year").value = S.year; $("#run").textContent = `Run ${S.year}`;
        await refresh(); window.scrollTo(0, 0);
      }
      else if (t.dataset.group) { await openGroup(t.dataset.group); }
      else if (t.id === "groupBack") { await closeGroup(); }
      else if (t.id === "groupAgree") { await groupAll(true); }
      else if (t.id === "groupKeepAll") { await groupAll(false); }
      else if (t.hasAttribute("data-helper")) { await openHelper(t.dataset.helper); }
      else if (t.dataset.confirm) {
        await api("/api/confirm", { year: S.year, month: S.month, confirm: t.dataset.confirm === "1" });
        toast(t.dataset.confirm === "1" ? "List confirmed. Nothing is deleted until you start it." : "Confirmation removed.");
        await loadYear(); await loadMonth(); render();
      }
      else if (t.id === "hBrowser") { const r = await api("/api/helper/browser", {}); toast(r.message, 7000); await sleep(1500); await refreshHelper(true); }
      else if (t.id === "hStart") { S.hAsk = true; await refreshHelper(true); }
      else if (t.id === "hCancel") { S.hAsk = false; await refreshHelper(true); }
      else if (t.id === "hGo") {
        S.hAsk = false;
        await api("/api/helper/start", { year: S.year, month: hScopeArg() });
        await refreshHelper(true); pollHelper();
      }
      else if (t.id === "hContinue") { await api("/api/helper/continue", {}); await refreshHelper(true); }
      else if (t.id === "hStop") { await api("/api/helper/stop", {}); toast("Stopping after the current photo."); }
      else if (t.id === "hLog") { await api("/api/helper/log", {}); }
      else if (t.dataset.month) { resetViews(); S.month = Number(t.dataset.month); S.lastOpened = [];
        const m = S.yearData.months.find((x) => x.month === S.month);
        if (!isSorted(m)) { toast(`${m.name} isn't sorted yet. Press Run ${S.year} to continue.`); return; }
        await loadMonth(); render(); $("#main").focus({ preventScroll: true }); }
      else if (t.hasAttribute("data-best")) { resetViews(); S.best = true; await loadYear(); render(); }
      else if (t.dataset.pick) { S.group = null; await openPlace(t.dataset.pick); }
      else if (t.dataset.book) { await toggleBook(t.dataset.book); }
      else if (t.dataset.bookfilter) { S.bookFilter = t.dataset.bookfilter; renderPlace(); }
      else if (t.hasAttribute("data-travel")) {
        resetViews(); S.travel = true;
        const tr = await api(`/api/travel/${S.year}`);
        S.places = tr.places; S.home = tr.home || "";
        S.yearData.places = S.places.length; render();
      }
      else if (t.id === "setHome") { fillSettings(); $("#settings").hidden = false; $("#homeRegion").focus(); }
      else if (t.dataset.trash !== undefined) { S.trashAsk = { scope: t.dataset.trash, source: t.dataset.source }; await refreshHelper(true); }
      else if (t.hasAttribute("data-trashno")) { S.trashAsk = null; await refreshHelper(true); }
      else if (t.dataset.trashgo !== undefined) {
        S.trashAsk = null;
        await startJob("/api/trash", { year: S.year, scope: t.dataset.trashgo || null, source: t.dataset.source || null });
        await refreshHelper(true);
      }
      else if (t.id === "hAlbum") {
        S.albumBusy = true; S.albumMsg = ""; await refreshHelper(true);
        try { S.albumMsg = (await api("/api/helper/album", { year: S.year, scope: hScopeArg() })).message; }
        catch (err) { S.albumMsg = err.message; }
        finally { S.albumBusy = false; }
        await refreshHelper(true);
      }
      else if (t.id === "hPhotosDone") { S.photosAsk = true; await refreshHelper(true); }
      else if (t.id === "hPhotosNo") { S.photosAsk = false; await refreshHelper(true); }
      else if (t.id === "hPhotosGo") {
        S.photosAsk = false; S.albumMsg = "";
        const r = await api("/api/helper/photos-done", { year: S.year, scope: hScopeArg() });
        toast(r.message, 5000);
        await refresh(); await refreshHelper(true);
      }
      else if (t.id === "runYear") { $("#run").click(); }
      else if (t.dataset.place) { await api("/api/open_folder", { year: S.year, what: t.dataset.what, place: t.dataset.place }); }
      else if (t.dataset.view) { S.view = t.dataset.view; S.group = null; S.lastOpened = []; await loadMonth(); render(); }
      else if (t.dataset.open) { openLightbox(Number(t.dataset.open)); }
      else if (t.dataset.gp) { await api("/api/open", { kh: t.dataset.gp }); }
      else if (t.dataset.reveal) { await api("/api/reveal", { kh: t.dataset.reveal }); }
      else if (t.dataset.done) { const it = S.items.find((x) => x.kh === t.dataset.done); await setDone(it.kh, !it.done); if (S.lb >= 0) openLightbox(S.lb); }
      else if (t.dataset.folder) { await folder(t.dataset.folder); }
      else if (t.dataset.browse) { await browse(t.dataset.browse); }
      else if (t.dataset.year) { resetViews(); S.year = Number(t.dataset.year); S.month = null; await refresh(); window.scrollTo(0, 0); }
      else if (t.id === "scan") {
        const v = $("#wLib").value.trim();
        if (!v) { toast("Choose your photos folder first."); return; }
        await api("/api/settings", { library_dir: v });
        S.start = false; S.typed = null; S.state.settings.library_dir = v;
        startJob("/api/scan", {});
      }
      else if (t.id === "goWelcome") { $("#home").click(); }
      else if (t.id === "openNext") {
        const next = S.items.filter((x) => x.origin === "google" && !x.done && !S.lastOpened.includes(x.kh)).slice(0, 10).map((x) => x.kh);
        if (!next.length) return;
        await api("/api/open", { khs: next });
        S.lastOpened = next; render();
        toast(`Opened ${plural(next.length, "photo", "photos")} in your browser. Delete ${next.length === 1 ? "it" : "them"} there, then mark ${next.length === 1 ? "it" : "them"} here.`, 5000);
      }
      else if (t.id === "markOpened") {
        for (const kh of S.lastOpened) await api("/api/done", { kh, done: true });
        S.lastOpened = []; await reload();
      }
    } catch (err) { fail(err); }
  });

  document.addEventListener("change", async (e) => {
    const sel = e.target.closest("select[data-decide]");
    if (sel && sel.value) {
      const kh = sel.dataset.decide, v = sel.value;
      try {
        await quick(kh, v);
      } catch (err) { fail(err); }
    }
    if (e.target.id === "hideDone") { S.hideDone = e.target.checked; render(); }
    if (e.target.id === "searchYear" && S.search) {
      S.search.yearOnly = e.target.value;
      try { await runSearch(S.search.q, S.search.like, S.search.likeName); } catch (err) { fail(err); }
    }
    if (e.target.id === "hScope") { S.hScope = e.target.value; S.trashAsk = null; S.photosAsk = false; S.hAsk = false; S.albumMsg = ""; await refreshHelper(true); }
  });

  document.addEventListener("keydown", async (e) => {
    if (e.key === "Escape") {
      if (!$("#lightbox").hidden) closeLightbox();
      else { $("#settings").hidden = true; closeHelper(); }
      return;
    }
    if (e.target.matches("input, select, textarea")) return;
    const arrow = { ArrowRight: 1, ArrowLeft: -1 }[e.key], k = e.key.toLowerCase();
    if (arrow && e.target.matches("[role=tab]")) {
      const tabs = $$("[role=tab]", e.target.parentElement);
      const to = tabs[(tabs.indexOf(e.target) + arrow + tabs.length) % tabs.length];
      to.focus(); to.click();
      return;
    }
    if (k === "z" && !e.altKey && !e.shiftKey && !e.repeat && S.undo) { e.preventDefault(); undo().catch(fail); return; }
    if (e.ctrlKey || e.metaKey || e.altKey) return;     // the browser's own shortcuts, like Ctrl+P
    if (e.repeat && !arrow) return;                     // one press, one photo
    const it = S.items[S.lb];
    if ($("#lightbox").hidden || !it) return;
    if (arrow) e.preventDefault();   // not the video's own seek
    try {
      if (arrow) goTo(arrow);
      else if (k === "o" || k === "g") await api("/api/open", { kh: it.kh });
      else if (it.kind === "video") {
        const v = $("#lbVid");
        if (k === "d") await vquick(it.kh, "delete");
        else if (k === "l") await vquick(it.kh, "keep");
        else if (e.key === " " && e.target !== v) { e.preventDefault(); if (v.paused) v.play().catch(() => {}); else v.pause(); }
      }
      else if (S.place) { if (k === "b") await toggleBook(it.kh); }
      else if (k === "x" && S.view === "delete" && onMonthPage() && !S.group) { await setDone(it.kh, !it.done); openLightbox(S.lb); }
      else if (k === "d" || k === "p" || k === "l") {
        await quick(it.kh, { d: "delete", p: "print", l: S.group ? "keep" : "ignore" }[k]);
      }
    } catch (err) { fail(err); }
  });
}

/* ------------------------------------------------------------------ start */
function bindOverlays() {
  /* Show the backdrop behind a side panel, move keyboard focus into a panel when it opens,
     and give it back to whatever opened it when it closes. */
  const panels = ["#settings", "#helper", "#lightbox"].map((sel) => $(sel));
  let outside = null;
  document.addEventListener("focusin", (e) => { if (panels.every((el) => !el.contains(e.target))) outside = e.target; });
  const mo = new MutationObserver((changes) => {
    $("#scrim").hidden = $("#settings").hidden && $("#helper").hidden;
    const open = panels.some((el) => !el.hidden);
    $$(".bar, #progress, .layout").forEach((el) => (el.inert = open));   // Tab stays inside the panel
    for (const { target: el } of changes) {
      if (!el.hidden && !el._open) {
        el._open = true;
        el._opener = outside;
        requestAnimationFrame(() => { if (!el.contains(document.activeElement)) el.querySelector("[data-close]")?.focus(); });
      } else if (el.hidden && el._open) {
        el._open = false;
        // From the large view: back to the photo you looked at last.
        const shot = el.id === "lightbox" ? $(`[data-open="${S.lbLast}"]`) : null;
        const back = shot || el._opener; el._opener = null;
        if (open) continue;
        if (back && document.body.contains(back)) { back.focus({ preventScroll: true }); if (shot) shot.scrollIntoView({ block: "nearest" }); }
        else $("#main").focus({ preventScroll: true });
      }
    }
  });
  panels.forEach((el) => mo.observe(el, { attributes: true, attributeFilter: ["hidden"] }));
  $("#scrim").addEventListener("click", () => { $("#settings").hidden = true; closeHelper(); });
  $("#lightbox .lb-img").addEventListener("click", (e) => { if (e.target === e.currentTarget) closeLightbox(); });
}

(async function init() {
  bind();
  bindOverlays();
  try {
    await refresh();
    if (S.state.job.state === "running") poll();
    const h = S.year ? await api(`/api/helper?year=${S.year}`) : null;
    if (h && (h.state === "running" || h.state === "paused")) openHelper();
  } catch (e) { fail(e); }
})();
