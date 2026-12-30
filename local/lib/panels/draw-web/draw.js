// draw.js — draws one diagram or React component in the page drawgui.py serves (draw://app/), from window.SOURCE:
// {kind, text, look: {the theme's colours, font}, fit: [w, h] or null, live}. fit: a picture for the chat, at most that size.
// live: in the viewer, to drag and zoom. It says how it went with one message: done {ok, w, h} or {error}.
const { kind, text, look, fit, live } = window.SOURCE;
const out = document.getElementById("out");
const lib = (name) => new Promise((ok, no) => {
  const s = document.createElement("script");
  s.src = "/lib/" + name;
  s.onload = ok;
  s.onerror = () => no(new Error("The drawing libraries aren't installed: run setup/draw-libs.sh"));
  document.head.append(s);
});
const say = (what) => window.webkit.messageHandlers.done.postMessage(JSON.stringify(what));

const DRAW = {
  async mermaid() {
    // Pele draws it (compact, coloured by CSS); Mermaid itself what Pele can't
    try {
      for (const n of ["pele", "../dress"]) await lib(n + ".js");
      const made = pele.render(text, { fontFamily: look.font, fontFamilyMono: look.mono, fontSize: 14, links: false, images: false, maxWidth: fit ? fit[0] : 1100, autoDirection: false,
                                       config: { flowchart: { curve: "linear" }, state: { curve: "linear" }, class: { curve: "linear" }, er: { curve: "linear" } } });
      look.across = /^\s*(?:flowchart|graph)(?:-elk)?\s+(?:LR|RL)\b/m.test(text) || /^\s*direction\s+(?:LR|RL)\s*$/m.test(text) && !/^\s*(?:flowchart|graph)\b/m.test(text);
      const css = document.createElement("style");
      css.textContent = peleCSS(look);
      document.head.append(css);
      out.innerHTML = made.svg;
    } catch (_e) {
      await this.plain();
    }
  },
  async plain() {
    await lib("mermaid.js");
    const curves = look.sharp ? "linear" : "basis";
    mermaid.initialize({
      startOnLoad: false, securityLevel: "strict", theme: "base", fontFamily: look.font, suppressErrorRendering: true, gantt: { useWidth: fit ? fit[0] : 1100 }, flowchart: { curve: curves },
      themeVariables: {
        darkMode: look.dark, background: look.card, fontFamily: look.font,
        primaryColor: look.surface, primaryTextColor: look.text, primaryBorderColor: look.line, secondaryColor: look.surface, tertiaryColor: look.card,
        lineColor: look.muted, textColor: look.text, mainBkg: look.surface, nodeBorder: look.line, clusterBkg: look.page, clusterBorder: look.line, titleColor: look.text,
        edgeLabelBackground: look.card, noteBkgColor: look.page, noteTextColor: look.sub, noteBorderColor: look.line, actorBkg: look.surface, actorBorder: look.line,
        actorTextColor: look.text, signalColor: look.sub, signalTextColor: look.text, labelBoxBkgColor: look.surface, labelBoxBorderColor: look.line,
        ...Object.fromEntries(look.hues.flatMap((c, i) => [[`pie${i + 1}`, c], [`cScale${i}`, c], [`git${i}`, c], [`cScaleLabel${i}`, look.page], [`gitBranchLabel${i}`, look.page]])),
      },
    });
    out.innerHTML = (await mermaid.render("drawing", text)).svg;
    for (const r of out.querySelectorAll("rect")) {
      if (r.closest(".edgeLabel")) r.style.stroke = "none";
      if (r.closest("[class^=row-rect]")) continue;
      const round = look.sharp ? 0 : Math.max(+r.getAttribute("rx") || 0, 9);
      r.setAttribute("rx", round);
      r.setAttribute("ry", round);
    }
  },
  async dot() {
    await lib("viz.js");
    const viz = await Viz.instance();
    const r = viz.render(text, {
      format: "svg", graphAttributes: { bgcolor: "transparent", fontcolor: look.text, color: look.line, fontname: look.font },
      nodeAttributes: { color: look.line, fontcolor: look.text, fontname: look.font, fontsize: 12 },
      edgeAttributes: { color: look.muted, fontcolor: look.sub, fontname: look.font, fontsize: 11, arrowsize: 0.7 },
    });
    if (r.status !== "success") throw new Error(r.errors.map((e) => e.message).join("\n"));
    out.innerHTML = r.output;
  },
  async d2() {
    const { D2 } = await import("/lib/d2.js");
    const d2 = new D2();
    const made = await d2.compile(text);
    out.innerHTML = await d2.render(made.diagram, { ...made.renderOptions, themeID: look.dark ? 200 : 0, pad: 8, noXMLTag: true, themeOverrides: {
      n1: look.text, n2: look.sub, n3: look.muted, n4: look.line, n5: look.raised, n6: look.raised, n7: look.card,
      b1: look.sub, b2: look.muted, b3: look.line, b4: look.page, b5: look.raised, b6: look.raised,
      aa2: look.muted, aa4: look.raised, aa5: look.raised, ab4: look.raised, ab5: look.raised } });
  },
  async plantuml() {
    await lib("plantuml/viz-global.js");
    const { renderToString } = await import("/lib/plantuml/plantuml.js");
    const whole = /^\s*@start/m.test(text) ? text : `@startuml\n${text}\n@enduml`;
    out.innerHTML = await new Promise((ok, no) =>
      renderToString(whole.split("\n"), ok, (e) => no(new Error(e)), { dark: look.dark }));
  },
  async vega() {
    for (const n of ["vega", "vega-lite", "vega-embed"]) await lib(n + ".js");
    const axis = { domainColor: look.line, gridColor: look.line, tickColor: look.line, labelColor: look.sub, titleColor: look.sub };
    const spec = JSON.parse(text);
    if (!spec.$schema) spec.$schema = "https://vega.github.io/schema/vega-lite/v6.json";
    if (spec.width === "container") spec.width = 600;
    await vegaEmbed(out, spec, {
      actions: false, renderer: "svg", tooltip: false,
      config: { background: "transparent", font: look.font, title: { color: look.text }, axis, legend: { labelColor: look.sub, titleColor: look.sub },
                view: { stroke: look.line }, range: { category: look.hues }, mark: { color: look.accent }, bar: { cornerRadiusEnd: look.sharp ? 0 : 4 }, arc: { cornerRadius: look.sharp ? 0 : 4 }, text: { color: look.text } },
    });
  },
  async svg() {
    const doc = new DOMParser().parseFromString(text, "image/svg+xml");
    let el = doc.documentElement;
    if (doc.querySelector("parsererror") || !(el instanceof SVGSVGElement)) {   // written loosely: as a browser reads it in a page
      const t = document.createElement("template");
      t.innerHTML = text;
      el = t.content.querySelector("svg");
      if (!el) throw new Error("There is no <svg> in it");
    }
    out.append(document.importNode(el, true));
    // made for paper: dark lines and nothing behind them can't be seen on a dark page
    const dark = (c) => { const m = c.match(/[\d.]+/g)?.map(Number); return m && (m[3] ?? 1) > .2 ? (m[0] * .3 + m[1] * .59 + m[2] * .11) < 70 : null; };
    const svg = out.querySelector("svg"), all = svg.getBoundingClientRect(), seen = [];
    let behind = false;
    for (const s of svg.querySelectorAll("path,rect,circle,ellipse,line,polyline,polygon,text")) {
      const css = getComputedStyle(s), b = s.getBoundingClientRect();
      if (css.fill !== "none" && b.width > all.width * .9 && b.height > all.height * .9) behind = true;
      for (const c of s.localName === "line" ? [css.stroke] : [css.fill, css.stroke]) if (c !== "none" && dark(c) !== null) seen.push(dark(c));
    }
    if (look.dark && !behind && seen.filter(Boolean).length > seen.length / 2) out.classList.add("paper");
  },
  async react() {
    for (const n of ["react", "react-dom", "babel", "tailwind"]) await lib(n + ".js");
    const missing = new Set();
    // what isn't here (an icon set, the project's own components): a place for it, so the rest still shows
    const stand = (from) => new Proxy({}, {
      get(_t, name) {
        if (name === "__esModule") return true;
        if (typeof name !== "string") return undefined;
        missing.add(from);
        if (name === "cn" || name === "clsx") return (...a) => a.flat().filter((x) => typeof x === "string").join(" ");
        const icon = /icon|lucide|heroicons|phosphor|tabler/.test(from);
        return function Stand({ children, className, size, onClick, placeholder, value }) {
          return icon ? React.createElement("span", { className, style: { display: "inline-block", width: size ?? (className ? undefined : 16), height: size ?? (className ? undefined : 16), minWidth: 8, minHeight: 8, borderRadius: 4, background: "currentColor", opacity: .35 } })
            : /input/i.test(name) ? React.createElement("input", { className, placeholder, defaultValue: value })
              : React.createElement(/button/i.test(name) ? "button" : "div", { className, onClick }, children);
        };
      },
    });
    const require = (name) => name === "react" ? { __esModule: true, default: React, ...React }
      : name.startsWith("react-dom") ? { __esModule: true, default: ReactDOM, ...ReactDOM }
        : name.endsWith(".css") ? {} : stand(name);
    const code = Babel.transform(text, {
      filename: "ui.tsx", presets: [["react", { runtime: "classic" }], "typescript"], plugins: ["transform-modules-commonjs"],
    }).code;
    const names = [...text.matchAll(/(?:function|class|const|let|var)\s+([A-Z]\w*)/g)].map((m) => m[1]);
    const last = names.length ? `;exports.default ??= typeof ${names.at(-1)} === "undefined" ? undefined : ${names.at(-1)};` : "";
    const module = { exports: {} };
    let mounted = false;
    const root = ReactDOM.createRoot(out), render = root.render.bind(root);
    const real = ReactDOM.createRoot;
    ReactDOM.createRoot = () => ({ render: (x) => { mounted = true; render(x); }, unmount() {} });   // it mounts itself: here
    new Function("React", "require", "module", "exports", ...(names.includes("useState") ? [] : ["useState", "useEffect", "useRef", "useMemo", "useCallback", "useReducer"].filter((h) => !new RegExp(`import[^;]*\\b${h}\\b|\\b${h}\\b[^=(]*}?\\s*=\\s*React`).test(text))), code + last)(
      React, require, module, module.exports,
      ...["useState", "useEffect", "useRef", "useMemo", "useCallback", "useReducer"].filter((h) => !new RegExp(`import[^;]*\\b${h}\\b|\\b${h}\\b[^=(]*}?\\s*=\\s*React`).test(text)).map((h) => React[h]));
    ReactDOM.createRoot = real;
    if (!mounted) {
      const Made = module.exports.default ?? Object.values(module.exports).find((x) => typeof x === "function");
      if (!Made) throw new Error("There is no component in it to show");
      let failed;
      class Guard extends React.Component {
        state = {};
        static getDerivedStateFromError(e) { failed = e; return { e }; }
        render() { return this.state.e ? null : this.props.children; }
      }
      render(React.createElement(Guard, null, React.createElement(Made)));
      await new Promise((r) => setTimeout(r, 250));
      if (failed) throw failed;
    }
    return { missing: [...missing] };
  },
};

// the drawing at its own size, or as large as fits; its lines and letters are drawn at that size, not shrunk as a picture
function sized(svg) {
  const box = svg.viewBox?.baseVal, r = svg.getBoundingClientRect();
  const px = (a) => { const v = svg.getAttribute(a) ?? ""; return /^[\d.]+(px)?$/.test(v) ? parseFloat(v) : /^[\d.]+pt$/.test(v) ? parseFloat(v) * 4 / 3 : 0; };
  let w = px("width") || box?.width || r.width || 300, h = px("height") || (box?.width ? w * box.height / box.width : 0) || r.height || 150;
  if (!box?.width) svg.setAttribute("viewBox", `0 0 ${w} ${h}`);
  const k = fit ? Math.min(1, fit[0] / w, fit[1] / h) : 1;
  [w, h] = [w * k, h * k];
  svg.style.maxWidth = "none";
  svg.setAttribute("width", w);
  svg.setAttribute("height", h);
  svg.style.width = w + "px";
  svg.style.height = h + "px";
  svg.style.display = "block";
  return [w, h];
}

// drag to move, the wheel to zoom at the pointer, a double click (or 0) fits it again
function movable(w, h) {
  let k = 1, x = 0, y = 0, from = null;
  const put = () => { out.style.transform = `translate(${x}px, ${y}px) scale(${k})`; };
  window.fitted = () => { k = Math.min(3, (innerWidth - 48) / w, (innerHeight - 48) / h); x = (innerWidth - w * k) / 2; y = (innerHeight - h * k) / 2; put(); };
  window.zoomed = (by, px = innerWidth / 2, py = innerHeight / 2) => {
    const to = Math.min(12, Math.max(.05, k * by));
    x = px - (px - x) * to / k; y = py - (py - y) * to / k; k = to; put();
  };
  addEventListener("wheel", (e) => { e.preventDefault(); zoomed(Math.exp(-e.deltaY * .0015), e.clientX, e.clientY); }, { passive: false });
  addEventListener("pointerdown", (e) => { if (!e.button) { from = [e.clientX - x, e.clientY - y]; document.body.classList.add("held"); } });
  addEventListener("pointermove", (e) => { if (from) { x = e.clientX - from[0]; y = e.clientY - from[1]; put(); } });
  addEventListener("pointerup", () => { from = null; document.body.classList.remove("held"); });
  addEventListener("dblclick", () => fitted());
  addEventListener("resize", () => fitted());
  document.body.classList.add("moves");
  fitted();
}

(async () => {
  try {
    const more = await DRAW[kind]() ?? {};
    if (kind === "react") return say({ ok: true, ...more });
    const svg = out.querySelector("svg");
    if (!svg) throw new Error("Nothing was drawn");
    if (["dot", "d2", "plantuml"].includes(kind)) await lib("../dress.js");
    if (kind === "d2" || kind === "plantuml") dressOther(svg, look);
    else if (kind === "dot" || svg.matches(".pele")) dress(svg, look);
    let [w, h] = sized(svg);
    if (out.classList.contains("paper")) { w += 24; h += 24; }
    if (live) movable(w, h);
    say({ ok: true, w: Math.ceil(w), h: Math.ceil(h) });
  } catch (e) {
    say({ error: String(e?.message ?? e).slice(0, 600) });
  }
})();
