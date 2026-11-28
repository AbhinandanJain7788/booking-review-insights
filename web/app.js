/* Guest Review Insights - vanilla JS, no external dependencies (works offline). */
const $ = (s, el = document) => el.querySelector(s);
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const api = async (path, params = {}) => {
  const q = new URLSearchParams(Object.entries(params).filter(([, v]) => v !== "" && v != null));
  const r = await fetch(`${path}?${q}`);
  if (!r.ok) throw new Error(`${path} failed (${r.status})`);
  return r.json();
};

const state = { property: "", range: "week", from: "", to: "", sent: "", topic: "", sort: "newest", q: "", page: 1, meta: null };
const iso = d => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
const fmtDate = s => new Date(s + "T00:00:00").toLocaleDateString("en-AU", { day: "numeric", month: "short", year: "numeric" });
const fmtShort = s => new Date(s + "T00:00:00").toLocaleDateString("en-AU", { day: "numeric", month: "short" });
const num = v => (v == null ? "–" : v.toFixed(1));

function rangeDates() {
  const today = new Date();
  const mon = new Date(today); mon.setDate(today.getDate() - ((today.getDay() + 6) % 7));
  switch (state.range) {
    case "week": return { from: iso(mon), to: "" };
    case "30": { const d = new Date(today); d.setDate(d.getDate() - 29); return { from: iso(d), to: "" }; }
    case "90": { const d = new Date(today); d.setDate(d.getDate() - 89); return { from: iso(d), to: "" }; }
    case "custom": return { from: state.from, to: state.to };
    default: return { from: "", to: "" };
  }
}
const baseParams = () => ({ property: state.property, ...rangeDates() });
const rangeLabel = () => ({ week: "this week", 30: "the last 30 days", 90: "the last 90 days", all: "all time", custom: "the chosen dates" }[state.range]);

/* ---------- header / meta ---------- */
async function loadMeta() {
  const m = state.meta = await api("/api/meta");
  const sel = $("#fProperty");
  m.properties.forEach(p => sel.add(new Option(p.name, p.slug)));
  const tsel = $("#fTopic");
  Object.entries(m.topics).forEach(([k, v]) => tsel.add(new Option(v, k)));
  if (m.readonly) $("#refreshBtn").hidden = true;
  renderUpdated();
}
function renderUpdated() {
  const m = state.meta;
  let t = `${m.total_reviews} reviews`;
  if (m.latest_review) t += ` · latest ${fmtDate(m.latest_review)}`;
  if (m.last_updated) t += ` · updated ${new Date(m.last_updated).toLocaleString("en-AU", { dateStyle: "medium", timeStyle: "short" })}`;
  $("#updatedText").textContent = t;
  const bad = (m.recent_runs || []).filter(r => r.status === "failed" || r.status === "partial");
  const b = $("#banner");
  if (bad.length) {
    const names = bad.map(r => (m.properties.find(p => p.slug === r.property_slug) || {}).short || r.property_slug).join(", ");
    b.hidden = false; b.className = "banner";
    b.textContent = `Heads-up: the latest update didn't finish cleanly for ${names}, so those figures may be slightly behind. Try "Check for new reviews" again.`;
  } else if (!$("#refreshBtn").disabled) b.hidden = true;
}

/* ---------- KPIs ---------- */
function renderKpis(d) {
  const w = d.week, t = w.this, l = w.last;
  $("#kpiAvg").innerHTML = t.avg == null ? "–" : `${t.avg.toFixed(1)}<small> / 10</small>`;
  const de = $("#kpiDelta");
  if (w.delta == null) {
    de.className = "delta"; de.textContent = l.count ? "No reviews yet this week" : "Not enough data to compare";
  } else {
    const up = w.delta > 0.05, down = w.delta < -0.05;
    de.className = "delta " + (up ? "up" : down ? "down" : "");
    de.textContent = `${up ? "▲" : down ? "▼" : "●"} ${up ? "up" : down ? "down" : "no change"}${up || down ? " " + Math.abs(w.delta).toFixed(1) : ""} vs last week (${l.avg.toFixed(1)})`;
  }
  $("#kpiWeekRange").textContent = `Week of ${fmtShort(w.start)} · ${t.count} review${t.count === 1 ? "" : "s"}` + (t.count > 0 && t.count < 5 ? " — small sample, treat with care" : "");
  $("#kpiCount").textContent = t.count;
  $("#kpiCountNote").textContent = `Last week: ${l.count}`;
  $("#kpiNeg").textContent = t.count ? t.negative : "–";
  $("#kpiNegNote").textContent = t.count ? `${t.negative_share}% of this week's reviews (last week: ${l.count ? l.negative_share + "%" : "–"})` : "Waiting for new reviews";
  $("#kpi30").innerHTML = w.last30.avg == null ? "–" : `${w.last30.avg.toFixed(1)}`;
  $("#kpi30Note").textContent = `${w.last30.count} reviews · all-time ${num(w.all_time.avg)}`;
}

function renderInsights(d) {
  $("#insWeek").innerHTML = d.week_insights.map(s => `<li>${esc(s)}</li>`).join("");
  $("#insPeriodTitle").textContent = `Selected period (${rangeLabel()})`;
  $("#insPeriod").innerHTML = d.period_insights.map(s => `<li>${esc(s)}</li>`).join("");
}

/* ---------- property table ---------- */
function renderProps(d) {
  const rows = d.breakdown.map(p => {
    const t = p.this_week, l = p.last_week, per = p.period;
    let chg = `<span class="chg flat na">–</span>`;
    if (t.avg != null && l.avg != null) {
      const x = +(t.avg - l.avg).toFixed(1);
      chg = `<span class="chg ${x > 0 ? "up" : x < 0 ? "down" : "flat"}">${x > 0 ? "▲ +" : x < 0 ? "▼ " : "● "}${x.toFixed(1)}</span>`;
    }
    const scoreCell = (a, n) => a == null ? `<span class="na">no reviews</span>`
      : `<span class="score"><b>${a.toFixed(1)}</b><small>${n} review${n === 1 ? "" : "s"}</small></span><span class="mini"><i style="width:${a * 10}%"></i></span>`;
    const negPill = per.count ? `<span class="pill ${per.negative_share >= 25 ? "neg" : ""}">${per.negative} (${per.negative_share}%)</span>` : `<span class="na">–</span>`;
    const top = p.top_issue ? `<span class="pill neg">${esc(p.top_issue.label)}</span> <small class="na">${p.top_issue.count}×</small>` : `<span class="na">–</span>`;
    return `<tr class="prop ${state.property === p.slug ? "sel" : ""}" data-slug="${p.slug}" tabindex="0">
      <td class="pname">${esc(p.name)}</td><td>${scoreCell(t.avg, t.count)}</td><td>${scoreCell(l.avg, l.count)}</td><td>${chg}</td>
      <td>${scoreCell(per.avg, per.count)}</td><td>${per.count}</td><td>${negPill}</td><td>${top}</td></tr>`;
  });
  $("#propRows").innerHTML = rows.join("");
}

/* ---------- charts (inline SVG) ---------- */
function renderTrend(d) {
  const el = $("#trendChart");
  const data = d.trend;
  const monthly = data.length > 1 && (new Date(data[1].week_start) - new Date(data[0].week_start)) / 864e5 > 20;
  const lbl = s => monthly ? new Date(s + "T00:00:00").toLocaleDateString("en-AU", { month: "short", year: "2-digit" }) : fmtShort(s);
  if (!data.length) { el.innerHTML = `<div class="empty">No reviews in this period.</div>`; return; }
  const W = 640, H = 270, L = 34, R = 34, T = 14, B = 34;
  const iw = W - L - R, ih = H - T - B;
  const maxC = Math.max(4, ...data.map(x => x.count));
  const step = iw / data.length, bw = Math.max(3, Math.min(34, step * 0.66));
  const y = c => T + ih - (c / maxC) * ih;
  const ys = s => T + ih - (s / 10) * ih;
  let g = "";
  for (let i = 0; i <= 4; i++) {
    const v = Math.round((maxC / 4) * i), yy = y(v);
    g += `<line x1="${L}" x2="${W - R}" y1="${yy}" y2="${yy}" stroke="#e8efed"/><text x="${L - 6}" y="${yy + 4}" text-anchor="end">${v}</text>`;
  }
  for (const s of [0, 5, 10]) g += `<text x="${W - R + 6}" y="${ys(s) + 4}" fill="#5a6c91" style="fill:#5a6c91">${s}</text>`;
  let bars = "", pts = [];
  const every = Math.ceil(data.length / 8);
  data.forEach((x, i) => {
    const cx = L + step * i + step / 2, x0 = cx - bw / 2;
    let base = T + ih;
    for (const [k, col] of [["negative", "#d48478"], ["neutral", "#e3c27f"], ["positive", "#3f8f8b"]]) {
      const h = (x[k] / maxC) * ih;
      if (h > 0) { base -= h; bars += `<rect x="${x0}" y="${base}" width="${bw}" height="${h}" rx="3" fill="${col}"><title>${lbl(x.week_start)}: ${x[k]} ${k}</title></rect>`; }
    }
    if (x.avg != null) pts.push([cx, ys(x.avg), x]);
    if (i % every === 0) g += `<text x="${cx}" y="${H - 12}" text-anchor="middle">${lbl(x.week_start)}</text>`;
  });
  const path = pts.map((p, i) => `${i ? "L" : "M"}${p[0].toFixed(1)},${p[1].toFixed(1)}`).join(" ");
  const dots = pts.map(p => `<circle cx="${p[0]}" cy="${p[1]}" r="3.6" fill="#fff" stroke="#5a6c91" stroke-width="2"><title>${lbl(p[2].week_start)}: average ${p[2].avg}</title></circle>`).join("");
  el.innerHTML = `<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="Weekly positive and negative reviews">${g}${bars}<path d="${path}" fill="none" stroke="#5a6c91" stroke-width="2.4" stroke-linejoin="round"/>${dots}</svg>`;
}

function renderDist(d) {
  const colors = ["#3f8f8b", "#8fc2bd", "#e3c27f", "#d48478"];
  const entries = d.distribution.map(x => [x.label, x.count]), max = Math.max(1, ...entries.map(e => e[1]));
  $("#distChart").innerHTML = entries.map(([k, v], i) =>
    `<div class="dist-row"><span>${k}</span><div class="track"><i style="width:${(v / max) * 100}%;background:${colors[i]}"></i></div><b>${v}</b></div>`).join("");
}

function renderBars(el, items, kind) {
  const shown = items.filter(i => i.count > 0).slice(0, 8);
  if (!shown.length) { el.innerHTML = `<div class="empty">No ${kind === "issue" ? "complaints" : "praise"} found in this period.</div>`; return; }
  el.innerHTML = shown.map(i => `<button class="bar" data-topic="${i.topic}" data-kind="${kind}" title="Read these reviews">
    <span>${esc(i.label)}</span><div class="track"><i style="width:${i.share}%"></i></div><span class="pct">${i.share}% <small>(${i.count})</small></span></button>`).join("");
}

/* ---------- feed ---------- */
function reviewHtml(r) {
  const tags = [...r.issue_topics.map(t => `<span class="tag issue" data-topic="${t}">${esc(state.meta.topics[t])}</span>`),
  ...r.praise_topics.filter(t => !r.issue_topics.includes(t)).map(t => `<span class="tag praise" data-topic="${t}">${esc(state.meta.topics[t])}</span>`)].join("");
  const long = s => s && s.length > 260;
  const block = (cls, ic, s) => s ? `<div class="txt ${cls}"><span class="ic">${ic}</span><div><div class="${long(s) ? "clamp" : ""}">${esc(s)}</div>${long(s) ? `<button class="rd">Read more</button>` : ""}</div></div>` : "";
  const meta = [r.traveler_type, r.room_name, r.nights ? `${r.nights} night${r.nights > 1 ? "s" : ""}` : null].filter(Boolean).map(esc).join(" · ");
  return `<article class="rev">
    <div class="badge ${r.sentiment}" title="Booking.com score out of 10">${r.score != null ? r.score.toFixed(1) : "–"}</div>
    <div>
      <div class="rev-top"><span class="who">${esc(r.reviewer_name || "Guest")}${r.reviewer_country ? ", " + esc(r.reviewer_country) : ""}</span>
        <span class="pill ${r.sentiment === "positive" ? "pos" : r.sentiment === "negative" ? "neg" : "neu"}">${r.sentiment === "neutral" ? "in between" : r.sentiment}</span>
        <span>${esc(r.property)}</span><span>${fmtDate(r.review_date)}</span></div>
      ${meta ? `<div class="rev-top">${meta}</div>` : ""}
      ${r.title ? `<div class="rev-title">${esc(r.title)}</div>` : ""}
      ${block("p", "＋", r.positive_text)}${block("n", "－", r.negative_text)}
      ${r.hotel_response ? `<div class="resp"><b>Hotel replied:</b> ${esc(r.hotel_response)}</div>` : ""}
      ${tags ? `<div class="tags">${tags}</div>` : ""}
    </div></article>`;
}

let feedToken = 0;
async function loadFeed(append = false) {
  const token = ++feedToken;
  const res = await api("/api/reviews", { ...baseParams(), sentiment: state.sent, topic: state.topic, q: state.q, sort: state.sort, page: state.page, size: 10 });
  if (token !== feedToken) return;
  const html = res.items.map(reviewHtml).join("");
  $("#feed").innerHTML = append ? $("#feed").innerHTML + html : (html || `<div class="empty">No reviews match these filters. Try a wider time period or clear a filter.</div>`);
  const shown = Math.min(res.total, state.page * res.size);
  $("#feedCount").textContent = `Showing ${shown} of ${res.total} review${res.total === 1 ? "" : "s"} · ${rangeLabel()}`;
  $("#moreBtn").hidden = shown >= res.total;
}

/* ---------- orchestration ---------- */
async function refreshAll() {
  state.page = 1;
  const [d] = await Promise.all([api("/api/dashboard", baseParams()), loadFeed()]);
  renderKpis(d); renderInsights(d); renderProps(d); renderTrend(d); renderDist(d);
  renderBars($("#issueBars"), d.topics_issue, "issue");
  renderBars($("#praiseBars"), d.topics_praise, "praise");
  const scope = state.property ? state.meta.properties.find(p => p.slug === state.property).name : "all properties";
  $("#issueHint").textContent = `Share of the ${d.topics_issue.length ? d.period.negative : 0} negative reviews (${scope}, ${rangeLabel()}) that mention each topic. Click a topic to read them.`;
  $("#praiseHint").textContent = `Share of the ${d.period.positive} positive reviews that mention each topic.`;
}

function setProperty(slug) { state.property = slug; $("#fProperty").value = slug; refreshAll(); }

function bind() {
  $("#fProperty").onchange = e => setProperty(e.target.value);
  $("#fRange").onclick = e => {
    const b = e.target.closest("button"); if (!b) return;
    state.range = b.dataset.r;
    [...$("#fRange").children].forEach(x => x.classList.toggle("on", x === b));
    $("#customDates").hidden = state.range !== "custom";
    if (state.range !== "custom") refreshAll();
  };
  $("#fFrom").onchange = e => { state.from = e.target.value; refreshAll(); };
  $("#fTo").onchange = e => { state.to = e.target.value; refreshAll(); };
  $("#fSent").onchange = e => { state.sent = e.target.value; state.page = 1; loadFeed(); };
  $("#fTopic").onchange = e => { state.topic = e.target.value; state.page = 1; loadFeed(); };
  $("#fSort").onchange = e => { state.sort = e.target.value; state.page = 1; loadFeed(); };
  let tm; $("#fSearch").oninput = e => { clearTimeout(tm); tm = setTimeout(() => { state.q = e.target.value; state.page = 1; loadFeed(); }, 250); };
  $("#moreBtn").onclick = () => { state.page++; loadFeed(true); };
  $("#propRows").onclick = e => { const tr = e.target.closest("tr.prop"); if (tr) setProperty(state.property === tr.dataset.slug ? "" : tr.dataset.slug); };
  $("#propRows").onkeydown = e => { if (e.key === "Enter") e.target.click(); };
  const topicJump = e => {
    const el = e.target.closest("[data-topic]"); if (!el) return;
    state.topic = el.dataset.topic; $("#fTopic").value = state.topic;
    state.sent = el.dataset.kind === "issue" ? "negative" : el.dataset.kind === "praise" ? "positive" : state.sent;
    $("#fSent").value = state.sent; state.page = 1; loadFeed();
    $("#feedCard").scrollIntoView({ behavior: "smooth" });
  };
  $("#issueBars").onclick = topicJump; $("#praiseBars").onclick = topicJump; $("#feed").onclick = e => {
    const rd = e.target.closest(".rd");
    if (rd) { const c = rd.previousElementSibling; const open = c.classList.toggle("clamp"); rd.textContent = open ? "Read more" : "Show less"; return; }
    if (e.target.classList.contains("tag")) { state.topic = e.target.dataset.topic; $("#fTopic").value = state.topic; state.page = 1; loadFeed(); }
  };
  $("#aboutLink").onclick = e => { e.preventDefault(); $("#about").showModal(); };
  $("#refreshBtn").onclick = startRefresh;
}

async function startRefresh() {
  const btn = $("#refreshBtn"), b = $("#banner");
  btn.disabled = true; btn.textContent = "Checking Booking.com…";
  b.hidden = false; b.className = "banner"; b.textContent = "Looking for new reviews. A Chrome window will open and close by itself — this takes a few minutes.";
  await fetch("/api/refresh", { method: "POST" });
  const poll = setInterval(async () => {
    const s = await (await fetch("/api/refresh")).json();
    if (s.running) return;
    clearInterval(poll);
    btn.disabled = false; btn.textContent = "↻ Check for new reviews";
    b.className = "banner " + (s.ok ? "ok" : ""); b.textContent = s.ok ? "Done — dashboard updated with the latest reviews." : "The update ran into a problem. Existing data is unchanged; try again later.";
    await loadMeta2(); refreshAll();
  }, 4000);
}
async function loadMeta2() { state.meta = await api("/api/meta"); renderUpdated(); }

(async function init() {
  bind();
  try { await loadMeta(); await refreshAll(); }
  catch (e) { const b = $("#banner"); b.hidden = false; b.textContent = "Could not load data: " + e.message; }
})();
