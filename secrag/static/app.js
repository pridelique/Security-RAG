// All server text is inserted with textContent / createElement: chunks come from
// third-party documents and must never be parsed as HTML.
const $ = (id) => document.getElementById(id);
const EXAMPLES = ["เว็บถูกฝังใน iframe แล้วหลอกให้กดปุ่ม", "กัน CSRF ยังไง", "CWE-918", "The Wheels on the (CAN)Bus", "What did the minxag audit find?"];
const SOURCE_NAMES = { notes: "My security notes", assessment: "My assessment", ctf: "My CTF writeup", owasp: "OWASP Cheat Sheet", cwe: "MITRE CWE" };
const srcTag = (source, text) => el("span", "tag src src-" + (SOURCE_NAMES[source] ? source : "other"), text || SOURCE_NAMES[source] || source);

function el(tag, cls, text) {
  const n = document.createElement(tag);
  if (cls) n.className = cls;
  if (text != null) n.textContent = text;
  return n;
}

// ---- busy state: spinner + elapsed timer, both buttons disabled ----
let timer = null;
function busy(text, withClock = false) {
  clearInterval(timer);
  const t0 = performance.now();
  const label = el("span", null, text);
  $("status").replaceChildren(el("span", "spinner"), label);
  if (withClock) timer = setInterval(() => { label.textContent = `${text} ${Math.round((performance.now() - t0) / 1000)}s`; }, 250);
  $("searchBtn").disabled = true;
  $("askBtn").disabled = true;
}
function done(text) {
  clearInterval(timer);
  $("status").replaceChildren(el("span", null, text));
  $("searchBtn").disabled = false;
  $("askBtn").disabled = !window.LLM_ON;
}

function renderHits(hits, cited = []) {
  const box = $("hits");
  box.replaceChildren();
  for (const h of hits) {
    const card = el("div", "hit" + (cited.includes(h.rank) ? " cited" : ""));
    card.id = "src-" + h.rank;
    const head = el("div", "head");
    head.append(el("span", "num", "[" + h.rank + "]"), el("span", "label", h.label));
    head.append(srcTag(h.source));
    const sev = h.meta && h.meta.severity;
    if (sev) head.append(el("span", "tag sev-" + String(sev).toLowerCase().replace(/[^a-z-]/g, ""), sev));
    // finding status (open / fixed) only means something for my own assessments
    if (h.source === "assessment" && h.meta && h.meta.status) head.append(el("span", "tag", h.meta.status));
    card.append(head, el("div", "file", h.file), el("div", "snippet", h.snippet));
    box.append(card);
  }
}

// "Based on" row: each kind of source the answer cited, in order of first citation
function basedOn(sources, cited) {
  const counts = new Map();
  for (const n of cited) {
    const s = sources[n - 1];
    if (s) counts.set(s.source, (counts.get(s.source) || 0) + 1);
  }
  if (!counts.size) return null;
  const row = el("div", "based", "Based on");
  for (const [source, n] of counts) row.append(srcTag(source, (SOURCE_NAMES[source] || source) + (n > 1 ? " ×" + n : "")));
  return row;
}

function renderAnswer(text, nSources, invalid, sources = [], cited = []) {
  const box = el("div", "answer");
  // A tiny, safe subset of markdown built with DOM nodes (never innerHTML):
  // [n] -> link to the source card, **bold** -> <strong>, `code` -> <code>.
  for (const part of text.split(/(\[\d+\]|\*\*[^*\n]+\*\*|`[^`\n]+`)/)) {
    if (!part) continue;
    const cite = part.match(/^\[(\d+)\]$/);
    if (cite && +cite[1] >= 1 && +cite[1] <= nSources) {
      const a = el("a", null, part);
      a.href = "#src-" + cite[1];
      box.append(a);
    } else if (/^\*\*[^*]+\*\*$/.test(part)) {
      box.append(el("strong", null, part.slice(2, -2)));
    } else if (/^`[^`]+`$/.test(part)) {
      box.append(el("code", null, part.slice(1, -1)));
    } else {
      box.append(document.createTextNode(part));
    }
  }
  const row = basedOn(sources, cited);
  if (row) box.append(row);
  if (invalid.length) box.append(el("div", "warn", "Cites sources that were not provided: " + invalid.join(", ")));
  $("answer").replaceChildren(box);
}

function answerPlaceholder() {
  const box = el("div", "answer loading", "Reading the top sources and writing a cited answer…");
  for (const w of ["92%", "78%", "85%", "60%"]) { const b = el("div", "bar"); b.style.width = w; box.append(b); }
  $("answer").replaceChildren(box);
}

async function search() {
  const q = $("q").value.trim();
  if (!q) return;
  busy("Searching…");
  $("answer").replaceChildren();
  const t0 = performance.now();
  try {
    const r = await fetch("/api/search?" + new URLSearchParams({ q, mode: $("mode").value, k: 8 }));
    const data = await r.json().catch(() => ({ error: "The server took too long or failed. Please try again." }));
    if (!r.ok) return done(data.error);
    done(`${data.hits.length} passages · ${Math.round(performance.now() - t0)} ms`);
    renderHits(data.hits);
  } catch (e) {
    done("Request failed: " + e.message);
  }
}

async function ask() {
  const q = $("q").value.trim();
  if (!q) return;
  busy("Finding sources and writing the answer…", true);
  answerPlaceholder();
  $("hits").replaceChildren();
  const t0 = performance.now();
  try {
    const r = await fetch("/api/answer", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ q }) });
    const data = await r.json().catch(() => ({ error: "The server took too long or failed. Please try again." }));
    if (!r.ok || data.error) { $("answer").replaceChildren(); return done(data.error); }
    done(`Answer in ${((performance.now() - t0) / 1000).toFixed(1)} s · cites ${data.cited.length} of ${data.sources.length} sources`);
    renderAnswer(data.answer, data.sources.length, data.invalid, data.sources, data.cited);
    renderHits(data.sources, data.cited);
  } catch (e) {
    $("answer").replaceChildren();
    done("Request failed: " + e.message);
  }
}

function renderStats(cfg) {
  const box = $("stats");
  const item = (strong, rest) => { const s = el("span"); s.append(el("b", null, strong), document.createTextNode(" " + rest)); box.append(s); };
  if (cfg.chunks) item(cfg.chunks.toLocaleString("en-US"), "passages indexed");
  if (cfg.model) item(cfg.model, "embeddings");
  const h = cfg.eval && cfg.eval.heldout;
  if (h) item(h.hit10.toFixed(2), `hit@10 on ${h.n} held-out Thai → English questions`);
}

(async () => {
  const cfg = await (await fetch("/api/config")).json();
  renderStats(cfg);
  for (const m of cfg.modes) {
    const o = el("option", null, m + (m === cfg.default_mode ? " (default)" : ""));
    o.value = m;
    if (m === cfg.default_mode) o.selected = true;
    $("mode").append(o);
  }
  $("modeNote").textContent = "Applies to Search. Ask always uses the default.";
  window.LLM_ON = cfg.llm;
  $("askBtn").disabled = !cfg.llm;
  if (!cfg.llm) $("askBtn").title = "Set LLM_API_KEY in sec-rag/.env to enable answers";
  for (const ex of EXAMPLES) {
    const b = el("button", null, ex);
    b.type = "button";
    b.onclick = () => { $("q").value = ex; search(); };
    $("examples").append(b);
  }
  $("f").onsubmit = (e) => { e.preventDefault(); search(); };
  $("askBtn").onclick = ask;
  $("q").focus();
})();
