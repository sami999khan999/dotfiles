// dress.js — a drawn diagram in this desktop's look. Pele (and Graphviz) decide where things are, this how they look, from the
// theme's own colours: surfaces with a hairline, the accent only on a decision and on what's going on now. The style is the cut:
// Modern has round corners and lines with soft turns, Terminal square ones and right angles, in its own font.
// What the agent coloured itself stays.
const NS = "http://www.w3.org/2000/svg";
const rgb = (h) => [1, 3, 5].map((i) => parseInt(h.slice(i, i + 2), 16));
const mix = (a, b, t) => "#" + rgb(a).map((v, i) => Math.round(v + (rgb(b)[i] - v) * t).toString(16).padStart(2, "0")).join("");
const num = (e, k) => parseFloat(e.getAttribute(k)) || 0;
const near = (a, b) => Math.abs(a - b) < 1;

// what a drawing's page sets for Pele: its colours are CSS variables
function peleCSS(look) {
  const { card, text, sub, muted, line, surface, accent, alert, sharp } = look;
  // charts: the accent and the theme's grey in turn, so two beside each other differ
  const series = [accent, mix(card, sub, .7), mix(card, accent, .55), mix(card, sub, .38), mix(accent, text, .5), mix(card, accent, .32), sub, mix(card, sub, .24)];
  return `.pele { --pele-bg: ${card}; --pele-fg: ${text}; --pele-muted: ${mix(muted, sub, .35)}; --pele-line: ${mix(card, sub, .55)}; --pele-surface: ${surface};
    --pele-surface-alt: ${mix(card, surface, .6)}; --pele-border: ${mix(line, sub, sharp ? .12 : .06)}; --pele-accent: ${accent}; --pele-critical: ${alert}; --pele-font: ${look.font};
    --pele-font-mono: ${look.mono}; --pele-radius: ${sharp ? 0 : 9}px; --pele-heading-weight: 600; --pele-title-weight: 600;
    ${series.map((c, i) => `--pele-series-${i + 1}: ${c};`).join(" ")} }`;
}

// a line through these points, its corners as round as r
function through(p, r) {
  const at = (a, b) => { const l = Math.hypot(b[0] - a[0], b[1] - a[1]) || 1, d = Math.min(r, l / 2); return `${a[0] + (b[0] - a[0]) * d / l},${a[1] + (b[1] - a[1]) * d / l}`; };
  return p.map((c, i) => !i ? `M${c}` : i === p.length - 1 || !r ? `L${c}` : `L${at(c, p[i - 1])}Q${c} ${at(c, p[i + 1])}`).join("");
}

// the same points with right angles: along the way it flows (across: left to right), a turn, and on
function angles(p, across) {
  const out = [p[0]];
  for (let i = 1; i < p.length; i++) {
    const [x, y] = p[i - 1], [u, v] = p[i];
    if (!near(x, u) && !near(y, v)) across ? out.push([(x + u) / 2, y], [(x + u) / 2, v]) : out.push([x, (y + v) / 2], [u, (y + v) / 2]);
    out.push([u, v]);
  }
  return out.filter((c, i) => {   // without the ones on a straight stretch
    const a = out[i - 1], b = out[i + 1];
    return !a || !b || !((near(a[0], c[0]) && near(c[0], b[0])) || (near(a[1], c[1]) && near(c[1], b[1])));
  });
}

// a drawn curve as right angles: each stretch where it moves aside becomes one turn, in its middle. null: it goes back on itself
function straight(path, across) {
  const all = path.getTotalLength(), n = Math.max(24, Math.round(all / 4)), a = across ? 0 : 1, b = 1 - a, p = [];
  for (let i = 0; i <= n; i++) { const c = path.getPointAtLength(all * i / n); p.push([c.x, c.y]); }
  const way = Math.sign(p.at(-1)[a] - p[0][a]), at = (main, side) => a ? [side, main] : [main, side];
  const out = [p[0]];
  let from = null;
  for (let i = 1; i <= n; i++) {
    const on = (p[i][a] - p[i - 1][a]) * way, aside = p[i][b] - p[i - 1][b], moves = Math.abs(aside) > Math.abs(on) * .12;
    if (on < -.5) return null;
    if (moves && from && Math.sign(aside) !== from.sign) { turnAt(i - 1); from = null; }
    if (moves && !from) from = { i: i - 1, sign: Math.sign(aside) };
    if (!moves && from) { turnAt(i - 1); from = null; }
  }
  if (from) turnAt(n);
  function turnAt(end) { const main = (p[from.i][a] + p[end][a]) / 2, was = out.at(-1)[b]; out.push(at(main, was), at(main, p[end][b])); }
  out.push(at(p[n][a], out.at(-1)[b]));
  if (Math.abs(out.at(-1)[b] - p[n][b]) > 3) return null;
  return out;
}

const points = (d) => /^[ML\d.,\s-]+$/.test(d) ? [...d.matchAll(/(-?[\d.]+),(-?[\d.]+)/g)].map((m) => [+m[1], +m[2]]) : null;

window.dress = function dress(svg, look) {
  const { card, text, accent, line, surface, sharp } = look;
  const all = (q, from = svg) => [...from.querySelectorAll(q)];
  const ours = (e, k = "fill") => { const f = e.getAttribute(k); return !e.style[k] && (!f || f.startsWith("var(")); };
  const turn = sharp ? 0 : 9;
  const now = { fill: mix(card, accent, .16), stroke: mix(card, accent, sharp ? .9 : .65) };

  // ---- the lines: right angles where Pele drew them slanted ----
  const across = look.across;
  for (const e of svg.matches(".pele-flowchart, .pele-state, .pele-class") ? all("g.pele-edge") : []) {
    const path = e.querySelector("path:not(.pele-marker)"), heads = all(".pele-marker", e);
    const p = path && points(path.getAttribute("d"));
    if (path && !p) {   // (its ends already go the right way: the heads stay)
      const q = straight(path, across);
      if (q) path.setAttribute("d", through(q, turn));
    }
    if (!p || p.length < 2) continue;
    const tips = heads.map((h) => (h.getAttribute("d") ?? "").match(/^M(-?[\d.]+),(-?[\d.]+)/)?.slice(1).map(Number));
    if (tips.some((t) => !t)) continue;
    const was = [], ends = heads.map((_h, i) => Math.hypot(tips[i][0] - p[0][0], tips[i][1] - p[0][1]) < Math.hypot(tips[i][0] - p.at(-1)[0], tips[i][1] - p.at(-1)[1]) ? 0 : 1);
    heads.forEach((_h, i) => { const from = ends[i] ? p.at(-1) : p[0]; was[i] = Math.atan2(tips[i][1] - from[1], tips[i][0] - from[0]); });
    ends.forEach((end, i) => { p[end ? p.length - 1 : 0] = tips[i]; });
    const q = angles(p, across);
    heads.forEach((h, i) => {
      const tip = tips[i], from = ends[i] ? q.at(-2) : q[1], is = Math.atan2(tip[1] - from[1], tip[0] - from[0]);
      h.setAttribute("transform", `rotate(${(is - was[i]) * 180 / Math.PI} ${tip})`);
      const l = Math.hypot(tip[0] - from[0], tip[1] - from[1]) || 1, back = Math.min(7, l);
      q[ends[i] ? q.length - 1 : 0] = [tip[0] - (tip[0] - from[0]) * back / l, tip[1] - (tip[1] - from[1]) * back / l];
    });
    path.setAttribute("d", through(q, turn));
  }
  // a mind map's and Git's bends: their two handles are the corners
  if (svg.matches(".pele-mindmap, [class*=pele-git]")) for (const e of all("path.pele-edge")) {
    const p = points(e.getAttribute("d").replace(/C/g, "L"));
    if (p) e.setAttribute("d", through(p.filter((c, i) => !i || !near(c[0], p[i - 1][0]) || !near(c[1], p[i - 1][1])), svg.matches("[class*=pele-git]") ? turn * 1.6 : turn));
  }
  if (sharp) all("[stroke-linecap]").forEach((e) => e.setAttribute("stroke-linecap", "butt"));

  // ---- the boxes ----
  for (const r of all("rect")) {
    if (sharp) { r.setAttribute("rx", 0); r.style.rx = "0"; }
    else if (r.closest(".pele-edge-label")) r.setAttribute("rx", 6);
    else if (r.closest(".pele-task")) r.style.rx = "6px";
  }
  if (!sharp) for (const s of all(".pele-node > polygon")) {
    const p = s.getAttribute("points").trim().split(/\s+/).map((c) => c.split(",").map(Number)), a = [(p[0][0] + p.at(-1)[0]) / 2, (p[0][1] + p.at(-1)[1]) / 2];
    const path = document.createElementNS(NS, "path");
    for (const { name, value } of s.attributes) if (name !== "points") path.setAttribute(name, value);
    path.setAttribute("d", through([a, ...p, a], 7) + "Z");
    s.replaceWith(path);
  }
  for (const s of all(".pele-shape-diam > :first-child, .pele-root > circle, .pele-root > rect"))
    if (ours(s)) Object.assign(s.style, now);
  all(".pele-node .pele-label, .pele-task .pele-label").forEach((t) => { t.style.fontWeight = 500; });
  all(".pele-entity > .pele-label, .pele-class > .pele-label, .pele-actor .pele-label").forEach((t) => { t.style.fontWeight = 600; });
  all(".pele-lifeline").forEach((l) => { l.style.strokeDasharray = "3 5"; });
  all(".pele-edge-label text").forEach((t) => { if (!t.closest(".pele-message, .pele-sequence")) t.style.fill = look.sub; });
  // a group: the page's darker colour, its name small at the left
  for (const c of all(".pele-cluster")) {
    const r = c.querySelector("rect"), t = c.querySelector("text");
    if (r && ours(r)) Object.assign(r.style, { fill: look.page, fillOpacity: 1, stroke: mix(card, line, .8) });
    if (r && t && !t.querySelector("tspan")) { t.setAttribute("x", num(r, "x") + 14); t.setAttribute("text-anchor", "start"); t.style.fontSize = "12px"; t.style.fontWeight = 600; }
  }
  // a timeline: what's done stands back, what must not slip is a tint of red with a readable name
  all(".pele-section").forEach((s) => { s.style.fill = "none"; });
  for (const t of all(".pele-task")) {
    const r = t.querySelector("rect"), name = t.querySelector("text");
    if (!r) continue;
    const c = t.matches(".pele-crit") ? look.alert : t.matches(".pele-active") ? accent : null;
    Object.assign(r.style, c ? { fill: mix(card, c, .18), fillOpacity: 1, stroke: mix(card, c, .7) } : t.matches(".pele-done") ? { fill: card } : { fill: surface, stroke: line });
    if (name) name.style.fill = t.matches(".pele-done") ? look.sub : text;
  }
  for (const t of all(".pele-axis text")) {
    const day = svg.matches(".pele-gantt") && t.textContent.match(/^\d{4}-(\d\d)-(\d\d)$/);
    if (day) t.textContent = `${+day[2]} ${"Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split(" ")[day[1] - 1]}`;
  }
  // Git: a branch's name as a box like the others; not the numbers Mermaid makes up
  for (const b of all(".pele-branch > rect")) { const c = b.getAttribute("fill"); Object.assign(b.style, { fill: surface, stroke: c }); b.parentNode.querySelector("text").style.fill = text; }
  all(".pele-commit-label").forEach((l) => { if (/^\d+-[0-9a-f]{7}$/.test(l.textContent.trim())) l.remove(); });
  // a pie: a ring, its numbers in it
  const slices = svg.querySelector(".pele-slices"), first = slices?.querySelector("path");
  if (first) {
    const r = +first.getAttribute("d").match(/A([\d.]+)/)?.[1] || 0;
    slices.style.strokeWidth = sharp ? "2px" : "4px";
    const hole = document.createElementNS(NS, "circle");
    hole.setAttribute("r", r * .6);
    hole.style.cssText = `fill:${card};stroke:none`;
    slices.append(hole);
    for (const t of all(".pele-slice-labels text")) {
      const x = num(t, "x"), y = num(t, "y") - 5, k = r * .8 / (Math.hypot(x, y) || 1);
      t.setAttribute("x", x * k);
      t.setAttribute("y", y * k + 5);
      t.style.fontWeight = 600;
    }
  }

  // ---- Graphviz's own shapes ----
  if (svg.querySelector("g.graph")) {
    for (const n of all("g.node")) {
      for (const s of all("polygon,ellipse,path", n)) if (s.getAttribute("fill") === "none") Object.assign(s.style, { fill: surface, stroke: mix(line, look.sub, .06) });
      if (!sharp) for (const s of all("polygon", n)) {
        const p = s.getAttribute("points").trim().split(/\s+/).map((c) => c.split(",").map(Number)), a = [(p[0][0] + p[1][0]) / 2, (p[0][1] + p[1][1]) / 2];
        const path = document.createElementNS(NS, "path");
        path.setAttribute("d", through([a, ...p.slice(1), a], 7) + "Z");
        path.style.cssText = s.style.cssText;
        if (s.getAttribute("fill") !== "none") { path.setAttribute("fill", s.getAttribute("fill")); path.setAttribute("stroke", s.getAttribute("stroke")); }
        s.replaceWith(path);
      }
    }
  }
};

// D2's and PlantUML's: what has their own usual colour gets the theme's, a colour the agent gave stays
window.dressOther = function dressOther(svg, look) {
  const wire = mix(look.card, look.sub, .55), edge = mix(look.line, look.sub, .06), plain = /^#(e7e7e7|181818)$/i;
  svg.style.backgroundColor = "";
  for (const e of svg.querySelectorAll("rect,path,polygon,line,ellipse,circle,polyline,text")) {
    if (e.closest("mask")) continue;
    const kind = e.getAttribute("class") ?? "", fill = e.getAttribute("fill") ?? "", stroke = e.getAttribute("stroke") ?? "";
    const line = /connection/.test(kind) || e.localName === "line" || e.localName === "polygon" || fill === "none" && !e.closest(".shape");
    if (e.localName === "text") { if (/^#(ffffff|000000)$/i.test(fill)) e.style.fill = look.text; continue; }
    if (/stroke-B/.test(kind) || plain.test(stroke)) e.style.stroke = line ? wire : edge;
    if (/connection fill-B/.test(kind) || plain.test(fill)) e.style.fill = wire;
    else if (/fill-(B|AA|AB)\d/.test(kind) || /^#(222222|313139|f1f1f1|e2e2f0)$/i.test(fill)) e.style.fill = look.surface;
    else if (/^#1b1b1b$/i.test(fill)) e.style.fill = "none";
    if (parseFloat(e.getAttribute("stroke-width")) < 1 && stroke) e.setAttribute("stroke-width", 1);
    if (e.localName === "rect" && num(e, "height") > 16) {
      const r = look.sharp ? 0 : Math.min(8, num(e, "height") / 2);
      e.setAttribute("rx", r);
      e.setAttribute("ry", r);
    }
  }
};
