// Shows what docs/build.py took from results/nats-default.json. Nothing is computed here but which record to show.
"use strict"; {
const $ = id => document.getElementById(id), n = x => x.toLocaleString("en-US"), still = matchMedia("(prefers-reduced-motion: reduce)");
const NAMES = ["n1", "n2", "n3"], WORDS = ["KKK", "XKK", "KXK", "KKX", "XXK", "XKX", "KXX", "XXX"];
const listed = a => a.length > 1 ? a.slice(0, -1).join(", ") + " and " + a.at(-1) : a[0];
const day = new Date(RUN.at).toLocaleDateString("en-GB", {day: "numeric", month: "long", year: "numeric", timeZone: "UTC"});
let word = "KKK", moment = 1, flush = "none", drawn = null;

function add(parent, tag, text = "", className = "") {
  const e = document.createElement(tag);
  e.textContent = text; e.className = className; parent.append(e);
  return e;
}
function button(parent, text, className, go) {
  const b = add(parent, "button", text, className);
  b.type = "button"; b.addEventListener("click", go);
  return b;
}
const choose = (w, m, f = "none") => { word = w; moment = m; flush = f; draw(); };
const dark = w => NAMES.filter((_, i) => w[i] === "X");

const servers = NAMES.map((name, i) => {
  const b = button($("servers"), "", "server", () => choose([...word].map((c, j) => j === i ? (c === "K" ? "X" : "K") : c).join(""), moment));
  const head = add(b, "span", "", "n"); add(head, "span", name); add(head, "span", "", "switch").setAttribute("aria-hidden", "true");
  const mem = add(b, "span", "", "mem"), disk = add(b, "span", "", "disk");
  for (let c = 0; c < 24; c++) add(mem, "i").style.animationDelay = -((c * 7 + i * 5) % 16) / 5 + "s";
  for (let c = 0; c < 3; c++) add(disk, "i");
  add(b, "span", "", "s");
  return b;
});
const moments = RUN.moments.map(m => button($("moments"), n(RUN.futures[m.moment + "-KKK"].acked), "", () => choose(word, m.moment)));
const flushes = [["none", "Nothing"], ["all", "All of it"], ["only", "Only the Raft log"]].map(([f, text]) => [f, button($("flush"), text, "", () => choose(word, moment, f))]);

const table = document.createElement("table"), names = add(table, "tr"), cells = [];
add(names, "th", "Power cut at");
RUN.moments.forEach(m => add(names, "th", n(RUN.futures[m.moment + "-KKK"].acked) + " writes"));
WORDS.forEach(w => {
  const row = add(table, "tr"); add(row, "th", listed(dark(w)) || "none").scope = "row";
  RUN.moments.forEach(m => {
    const r = RUN.futures[m.moment + "-" + w], b = button(add(row, "td"), "", r.lost ? "l" : "", () => {
      choose(w, m.moment); $("try").scrollIntoView({behavior: still.matches ? "auto" : "smooth", block: "start"});
    });
    add(b, "span", r.lost ? "lost " + n(r.lost) : "kept all");
    b.setAttribute("aria-label", `Power cut at ${listed(dark(w)) || "no server"}, moment ${m.moment}: ${r.lost ? "lost " + n(r.lost) + " of " : "kept all "}${n(r.acked)}`);
    cells.push([m.moment + "-" + w, b]);
  });
});
$("all").replaceChildren(table);

function dots(r, seen) {
  const c = $("dots"), w = c.clientWidth, h = c.clientHeight, scale = Math.min(devicePixelRatio || 1, 3), g = c.getContext("2d");
  c.width = w * scale; c.height = h * scale; g.scale(scale, scale);
  const cols = Math.ceil(Math.sqrt(r.acked * w / h)), step = Math.min(w / cols, h / Math.ceil(r.acked / cols)), gone = r.acked - Math.round(r.lost * seen);
  for (let i = 0; i < r.acked; i++) {
    g.fillStyle = i < gone ? "#86d99a" : "#ff7a6d"; g.globalAlpha = i < gone ? .62 : 1;
    g.beginPath(); g.arc((i % cols + .5) * step, (Math.floor(i / cols) + .5) * step, step * .37, 0, 7); g.fill();
  }
}
function sweep(r) {
  cancelAnimationFrame(drawn);
  if (still.matches || !r.lost) return dots(r, 1);
  const from = performance.now(), next = now => { const p = Math.min(1, Math.max(0, (now - from) / 550)); dots(r, 1 - (1 - p) ** 3); if (p < 1) drawn = requestAnimationFrame(next); };
  next(from);
}

function draw() {
  const key = moment + "-" + word, off = dark(word), searched = key === RUN.why.of, first = searched && flush !== "none" ? RUN.why[flush] : null, r = first ? first[0] : RUN.futures[key];
  servers.forEach((b, i) => { b.setAttribute("aria-pressed", word[i] === "X"); b.setAttribute("aria-label", `Cut the power of ${NAMES[i]}`); b.lastChild.textContent = word[i] === "X" ? "No power: only its disk is left" : "Goes on with its memory"; });
  moments.forEach((b, i) => { b.setAttribute("aria-pressed", RUN.moments[i].moment === moment); b.setAttribute("aria-label", `Moment ${i + 1}, ${b.textContent} writes confirmed`); });
  cells.forEach(([k, b]) => b.setAttribute("aria-pressed", k === key));
  $("when").textContent = `${day}, virtax ${RUN.virtax}, ${RUN.image.split("/").pop().replace(":", " ").replace("-alpine", "").replace("nats", "NATS")}.`;
  $("result").className = "result " + (r.lost ? "lost" : "kept");
  $("said").textContent = r.lost ? `Lost ${n(r.lost)} of ${n(r.acked)} confirmed writes` : `Kept all ${n(r.acked)} confirmed writes`;
  const where = off.length ? `Power cut at ${listed(off)}` : "No power cut";
  $("more").textContent = r.lost ? `${where}. The cluster no longer has what it confirmed in the last ${r.seconds.toFixed(1)} seconds before it.${r.apart.length ? ` ${listed(r.apart.map(([name, more]) => `${name} still holds ${n(more)}`))} that the cluster does not have, and did not agree with it again within a minute.` : ""}`
    : first ? `${where}, the same instant again, with ${flush === "all" ? "all of this" : "only the Raft log"} flushed first. ${first.length > 1 ? `${first.length} of ${first.length} times nothing was lost. This is the first of them.` : "Nothing was lost: a flush was missing."}`
    : off.length ? `${where}. The three servers agreed again, and took new writes.` : "No power cut, as a control. The three servers went on from the frozen instant, and nothing was missing.";
  $("dots").setAttribute("aria-label", r.lost ? `${n(r.acked)} dots, the last ${n(r.lost)} of them red` : `${n(r.acked)} dots, all green`);
  sweep(r);
  $("why").hidden = !searched && !r.lost; $("flush").hidden = !searched;
  $("unflushed").hidden = !searched;
  if (searched) $("whysaid").textContent = "Which flush was missing? This had been written and was not on the disk yet when the power went. What had to be flushed first?";
  else if (r.lost) { $("whysaid").textContent = "In this run blackout looked for the missing flush in one of the losing cuts: "; button($("whysaid"), "all three servers at the first moment", "go", () => { choose("XXX", 1); $("flush").firstChild.focus(); }); add($("whysaid"), "span", "."); }
  flushes.forEach(([f, b]) => b.setAttribute("aria-pressed", f === flush));
  $("raw").href = `https://github.com/swiftbotlabs/blackout/blob/${RUN.commit}/${RUN.file}#L${r.lines[0]}-L${r.lines[1]}`;
  $("raw").textContent = `The raw record of this run, lines ${r.lines[0]} to ${r.lines[1]}`;
  $("json").textContent = r.words + "\n\n" + r.raw;
  history.replaceState(null, "", "#" + key + (flush === "none" ? "" : "-" + flush));
}
$("show").addEventListener("click", () => { const open = $("json").hidden; $("json").hidden = !open; $("show").setAttribute("aria-expanded", open); $("show").textContent = open ? "Hide it" : "Show it here"; });
addEventListener("resize", () => { cancelAnimationFrame(drawn); const r = flush !== "none" && moment + "-" + word === RUN.why.of ? RUN.why[flush][0] : RUN.futures[moment + "-" + word]; dots(r, 1); });

RUN.why.unflushed.forEach(line => { const [much, file] = line.split("  "), li = add($("unflushed"), "li", much + " "); if (file) { add(li, "code", file); if (RUN.why.enough[0].endsWith(file)) add(li, "span", " the Raft log"); } });

const workers = add($("workers"), "div", "", "workers"), wcells = [];
$("workers").replaceChildren(workers);
RUN.workers.forEach(g => {
  const row = add(workers, "div", "", "wrow"); row.setAttribute("role", "group"); row.setAttribute("aria-label", g.what);
  add(row, "span", g.what, "wname"); const all = add(row, "span", "", "wcells");
  g.runs.forEach((r, i) => {
    const b = button(all, n(r.lost), r.lost ? "l" : "", () => showWorker(g, r));
    b.setAttribute("aria-label", `${g.what}, run ${i + 1}: lost ${n(r.lost)} of ${n(r.acked)}`); wcells.push([r, b]);
  });
});
function showWorker(g, r) {
  wcells.forEach(([x, b]) => b.setAttribute("aria-pressed", x === r));
  $("wresult").hidden = false; $("wresult").className = "result " + (r.lost ? "lost" : "kept");
  const when = new Date(r.at).toLocaleDateString("en-GB", {day: "numeric", month: "long", year: "numeric", timeZone: "UTC"}), ours = g.what.includes("our own");
  $("wwhen").textContent = `${when}, virtax ${r.virtax}${ours ? " with our own repair of its storage server" : ""}, etcd ${r.image.split(":v").pop()}.`;
  $("wsaid").textContent = r.lost ? `Lost ${n(r.lost)} of ${n(r.acked)} confirmed writes` : `Kept all ${n(r.acked)} confirmed writes`;
  $("wmore").textContent = `The worker with ${listed(r.on)} on it lost its power. ` + (r.lost ? `${r.seconds === null ? "" : `The cluster no longer has what it confirmed in the last ${r.seconds.toFixed(1)} seconds before that. `}${r.apart.map(([name, more]) => `${name}, on another worker, still holds ${n(more)} that the cluster does not have, and did not agree with it again within a minute.`).join(" ")}` : "When it was back, the three servers agreed again and took new writes.");
  $("wraw").href = `https://github.com/swiftbotlabs/blackout/blob/${RUN.commit}/${r.file}`; $("wraw").textContent = `The raw record of this run, ${r.file.split("/").pop()}`;
}
showWorker(RUN.workers[0], RUN.workers[0].runs[0]);

const directions = RUN.moments.reduce((a, m) => a + m.directions, 0), wrong = RUN.moments.reduce((a, m) => a + m.wrong, 0);
$("instant").textContent = `All four machines, the three servers and the client's, were paused within ${Math.ceil(Math.max(...RUN.moments.map(m => m.paused)))} milliseconds. Every packet between them has a number. In ${directions - wrong} of ${directions} directions between two machines, all that had been received had also been sent, so the three moments really existed.`;
$("try").hidden = false;
const asked = /^#([1-3])-([KX]{3})(?:-(all|only))?$/.exec(location.hash);
choose(asked ? asked[2] : "KKK", asked ? +asked[1] : 1, asked && asked[3] && asked[1] + "-" + asked[2] === RUN.why.of ? asked[3] : "none");
}
