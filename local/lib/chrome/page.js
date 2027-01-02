// page.js — what the agent sees of a page, and where its elements are. Put in a page's isolated world by
// background.js (the page's own scripts can't reach it), once per document and frame.
//
// lines(): the page as text, a line per element: `a12 button "Send" disabled`, indented under the region it's in;
// plain text without a ref. A ref is the document's prefix and a number, so one from an older page never names
// something else here. Fields for passwords, codes and cards say so and never give their value.
(() => {
  if (globalThis.__mc) return;
  const refs = new Map();           // number -> WeakRef(element)
  const ids = new WeakMap();        // element -> number
  // when anything changed, and when something came or went: a class or a focus ring alone may only be the press itself
  let prefix = "", next = 1, changed = performance.now(), grown = changed;
  const ours = (r) => [...r.addedNodes, ...r.removedNodes].every((n) => n === cursor?.host || n === edge?.host);      // the agent's own cursor and border
  new MutationObserver((all) => {
    const content = all.filter((r) => r.type !== "attributes" && !(r.type === "childList" && ours(r)));
    if (content.length) grown = performance.now();
    if (content.length || all.some((r) => r.type === "attributes")) changed = performance.now();
  })
    .observe(document, { subtree: true, childList: true, attributes: true, characterData: true });

  const TAGS = { BUTTON: "button", SUMMARY: "button", TEXTAREA: "textbox", NAV: "navigation", MAIN: "main", ASIDE: "aside",
    DIALOG: "dialog", FORM: "form", FOOTER: "footer", HEADER: "header", OPTION: "option", VIDEO: "video", AUDIO: "audio",
    CANVAS: "canvas", TR: "row", IFRAME: "frame" };
  const INPUTS = { checkbox: "checkbox", radio: "radio", range: "slider", submit: "button", button: "button", reset: "button",
    image: "button", search: "searchbox", file: "file", number: "spinbutton" };
  const SKIP = new Set(["SCRIPT", "STYLE", "NOSCRIPT", "TEMPLATE", "HEAD", "LINK", "META"]);
  // roles whose content is their name, so nothing under them is listed unless it can be used itself
  const NAMED = new Set(["button", "link", "heading", "option", "tab", "menuitem", "menuitemcheckbox", "menuitemradio",
    "checkbox", "radio", "switch", "treeitem", "clickable"]);
  const AREAS = new Set(["navigation", "main", "aside", "dialog", "alertdialog", "form", "footer", "header", "region", "search",
    "banner", "contentinfo", "complementary", "menu", "tablist", "toolbar", "alert", "status", "listbox", "tree", "grid"]);
  const USABLE = "a[href],button,input,select,textarea,summary,[role=button],[role=link],[role=checkbox],[role=switch]," +
    "[role=menuitem],[role=tab],[contenteditable=''],[contenteditable=true]";
  const clean = (s) => (s || "").replace(/\s+/g, " ").trim();
  const quote = (s, n = 160) => `"${(s.length > n ? s.slice(0, n) + "…" : s).replace(/"/g, "'")}"`;

  function role(el) {
    const given = (el.getAttribute("role") || "").trim().split(/\s+/)[0];
    if (given && given !== "presentation" && given !== "none" && given !== "generic") return given;
    const t = el.tagName;
    if (t === "A") return el.hasAttribute("href") ? "link" : "";
    if (t === "INPUT") return el.type === "hidden" ? "" : INPUTS[el.type] || "textbox";
    if (t === "SELECT") return el.multiple ? "listbox" : "combobox";
    if (/^H[1-6]$/.test(t)) return "heading";
    if (t === "IMG" || t === "svg") return name(el) ? "image" : "";
    if (el.isContentEditable && !(el.parentElement && el.parentElement.isContentEditable)) return "textbox";
    return TAGS[t] || "";
  }

  const field = (el) => /^(INPUT|TEXTAREA|SELECT)$/.test(el.tagName) || el.isContentEditable;

  // passwords, one-time codes, cards: not read, not typed into. Returns what it is
  function secret(el) {
    if (!field(el)) return "";
    if (el.type === "password") return "password";
    const auto = (el.getAttribute("autocomplete") || "").toLowerCase();
    if (/password/.test(auto)) return "password";
    if (/one-time-code/.test(auto)) return "code";
    if (/\bcc-/.test(auto)) return "card";
    const about = [el.name, el.id, el.getAttribute("aria-label"), el.placeholder, el.labels && el.labels[0]?.textContent]
      .join(" ").toLowerCase();
    if (/passw(or)?d|passphrase|\bpin( ?code)?\b/.test(about)) return "password";
    if (/\botp\b|one.?time|verification.?code|2fa|security.?code.*(sent|sms)|authenticator/.test(about)) return "code";
    if (/card.?(number|no\b)|cardnumber|\bcvv|\bcvc|\bcsc\b|\biban\b|security.?code/.test(about)) return "card";
    return "";
  }

  // a wrapper with display: contents has no box of its own, so checkVisibility() says no, though what's in it is there.
  // Asked from the top down: what such a wrapper is in was seen already
  const visible = (el) => el.checkVisibility() || getComputedStyle(el).display === "contents";

  function text(el, depth = 0) {       // an element's words as a reader hears them
    if (el.nodeType === 3) return el.data;
    if (el.nodeType !== 1 || SKIP.has(el.tagName) || depth > 12) return "";
    if (el.getAttribute("aria-hidden") === "true" || !visible(el)) return "";
    const label = el.getAttribute("aria-label");
    if (label && depth) return ` ${label} `;
    if (el.tagName === "IMG") return ` ${el.alt} `;
    if (el.tagName === "svg") return el.querySelector("title")?.textContent || "";
    if (depth && field(el)) return "";
    let out = "";
    const style = getComputedStyle(el), seen = style.visibility === "visible";
    for (const c of kids(el)) if (seen || c.nodeType !== 3) out += text(c, depth + 1);
    return depth && style.display !== "inline" ? ` ${out} ` : out;
  }

  function name(el) {
    const by = el.getAttribute("aria-labelledby");
    if (by) {
      const root = el.getRootNode();
      const words = clean(by.split(/\s+/).map((i) => root.getElementById?.(i)?.textContent || "").join(" "));
      if (words) return words;
    }
    const label = clean(el.getAttribute("aria-label"));
    if (label) return label;
    if (el.tagName === "IMG") return clean(el.alt);
    if (el.tagName === "svg") return clean(el.querySelector("title")?.textContent);
    if (el.tagName === "INPUT" && /^(submit|button|reset|image)$/.test(el.type))
      return clean(el.value || el.alt || el.title) || (el.type === "submit" ? "Submit" : "");
    if (field(el)) {
      const l = el.labels && [...el.labels].map((x) => text(x)).join(" ");
      return clean(l) || clean(el.getAttribute("placeholder") || el.getAttribute("title") || el.name);
    }
    return "";
  }

  // a component's inside, also when it's closed to the page's own scripts
  const shadow = (el) => el.shadowRoot || (el instanceof HTMLElement ? (globalThis.chrome?.dom?.openOrClosedShadowRoot(el) || null) : null);      // (no chrome.dom on an extension's page)

  function kids(el) {
    if (el.tagName === "SLOT") {
      const given = el.assignedNodes();
      if (given.length) return given;
    }
    const root = shadow(el);
    return root ? root.childNodes : el.childNodes;
  }

  function ref(el) {
    let n = ids.get(el);
    if (!n) {
      n = next++;
      ids.set(el, n);
      refs.set(n, new WeakRef(el));
    }
    return prefix + n;
  }

  function states(el, r) {
    const out = [];
    const what = secret(el);
    if (what) out.push(`(${what}: only the user fills this)`);
    else if (el.tagName === "SELECT") {
      out.push(`value=${quote(clean([...el.selectedOptions].map((o) => o.text).join(", ")), 80)}`);
      const all = [...el.options].map((o) => clean(o.text));
      out.push(`options=${quote(all.slice(0, 15).join(" | ") + (all.length > 15 ? ` | +${all.length - 15} more` : ""), 300)}`);
    } else if (field(el) && !/^(checkbox|radio|submit|button|reset|image|file)$/.test(el.type || "")) {
      const v = el.isContentEditable ? el.innerText : el.value;
      if (clean(v)) out.push(`value=${quote(clean(v), 300)}`);
    }
    const aria = (a) => el.getAttribute("aria-" + a);
    if (el.checked || aria("checked") === "true") out.push("checked");
    if (el.disabled || aria("disabled") === "true") out.push("disabled");
    if (el.required || aria("required") === "true") out.push("required");
    if (aria("invalid") === "true") out.push("invalid");
    if (aria("selected") === "true") out.push("selected");
    if (aria("pressed") === "true") out.push("pressed");
    if (aria("current") && aria("current") !== "false") out.push("current");
    if (aria("expanded")) out.push(aria("expanded") === "true" ? "open" : "closed");
    else if (el.tagName === "SUMMARY") out.push(el.parentElement?.open ? "open" : "closed");
    if (r === "heading") out.push("h" + (aria("level") || el.tagName.slice(1)));
    return out.length ? " " + out.join(" ") : "";
  }

  function lines(links) {
    const out = [];
    let words = "", at = 0;             // text gathered so far, and the depth it belongs to
    const flush = () => {
      const w = clean(words);
      if (w && /[^\s·•|,.:;/–—-]/.test(w)) out.push(" ".repeat(at) + `"${w.replace(/"/g, "'")}"`);
      words = "";
    };
    const walk = (node, depth, pointer) => {
      if (node.nodeType === 3) {
        if (!words) at = depth;
        words += node.data;
        return;
      }
      if (node.nodeType !== 1 || SKIP.has(node.tagName)) return;
      const el = node;
      if (el.tagName === "BR") { words += " "; return; }
      if (el.tagName !== "SLOT" && (el.getAttribute("aria-hidden") === "true" || !visible(el))) return;
      const style = getComputedStyle(el);
      if (aside(el, style)) return;
      const seen = style.visibility === "visible";
      const inline = style.display.startsWith("inline") || style.display === "contents";
      let r = seen ? role(el) : "";
      const points = style.cursor === "pointer";
      if (!r && seen && ((points && !pointer) || el.hasAttribute("onclick")) && el.tagName !== "LABEL" && el.tagName !== "BODY"
          && !el.querySelector(USABLE)) r = "clickable";
      if (r === "row") {                // a table's row on one line, unless there's something to use in it
        if (!el.querySelector(USABLE)) {
          flush();
          const cells = [...el.children].map((c) => clean(text(c)));
          if (cells.some(Boolean)) out.push(" ".repeat(depth) + `"${cells.join(" | ").replace(/( \| )+$/, "").replace(/"/g, "'")}"`);
          return;
        }
        r = "";
        flush();
      }
      if (NAMED.has(r) || field(el) || r === "image" || r === "canvas" || r === "video" || r === "frame") {
        const n = name(el) || (field(el) ? "" : clean(text(el))) || clean(el.title);
        if (!n && r === "clickable") { for (const c of kids(el)) walk(c, depth, true); return; }
        if (r === "frame") return;      // its own page.js says what's in it
        flush();
        const to = links && r === "link" ? ` url=${quote(el.getAttribute("href"), 200)}` : "";
        out.push(" ".repeat(depth) + ref(el) + " " + r + (n ? " " + quote(n) : "") + states(el, r) + to);
        if (r !== "image" && !field(el)) for (const c of el.querySelectorAll(USABLE)) {
          if (c.parentElement.closest(USABLE) === el || !c.parentElement.closest(USABLE)) {
            if (c.checkVisibility()) { walk(c, depth + 1, true); flush(); }
          }
        }
        return;
      }
      if (el.tagName === "LABEL" && el.control) {      // its words are its field's name already
        for (const c of el.querySelectorAll("input,select,textarea,button,a[href]")) walk(c, depth, true);
        return;
      }
      let d = depth;
      const own = out.length;
      if (AREAS.has(r)) {
        flush();
        const n = name(el);
        if (n || !/^(region|header|footer|banner|status|alert|grid)$/.test(r) || r === "alert") {
          out.push(" ".repeat(depth) + ref(el) + " " + r + (n ? " " + quote(n) : ""));
          d = depth + 1;
        }
      } else if (!inline) flush();
      for (const c of kids(el)) if (seen || c.nodeType !== 3) walk(c, d, pointer || points);
      if (!inline || d > depth) flush();
      if (d > depth && out.length === own + 1) out.pop();   // an area with nothing in it
    };
    if (document.body) for (const c of kids(document.body)) walk(c, 1, false);
    flush();
    return out;
  }

  const find = (r) => {
    const el = r.startsWith(prefix) && refs.get(Number(r.slice(prefix.length)))?.deref();
    return el && el.isConnected ? el : null;
  };
  const deep = () => {
    let el = document.activeElement;
    while (el && shadow(el)?.activeElement) el = shadow(el).activeElement;
    return el;
  };

  // what a step would be done to: for the rules (host.py), and compared again when it's done
  function about(el) {
    const own = el.closest(USABLE) || el;
    const r = role(own) || (own === el ? "" : "clickable");
    const form = own.form || own.closest("form");
    const type = (own.type || "").toLowerCase();
    let f = null;
    if (form) {
      const fields = [...form.elements].filter((e) => /^(INPUT|TEXTAREA|SELECT)$/.test(e.tagName)
        && !/^(hidden|submit|button|reset|image)$/.test(e.type));
      f = {
        search: form.getAttribute("role") === "search" || !!form.closest("[role=search],search")
          || (form.method === "get" && fields.some((e) => e.type === "search" || /^(q|query|search|s)$/i.test(e.name))),
        fields: fields.length, submits: (own.tagName === "BUTTON" && (type === "submit" || !type))
          || (own.tagName === "INPUT" && /^(submit|image)$/.test(type)),
      };
    }
    return {
      role: r, name: (name(own) || (field(own) ? "" : clean(text(own))) || clean(own.title)).slice(0, 200),
      tag: own.tagName.toLowerCase(), type, secret: secret(own), field: field(own), editable: own.isContentEditable,
      multiline: own.tagName === "TEXTAREA" || own.isContentEditable,
      href: own.tagName === "A" ? own.href : "", form: f, disabled: !!own.disabled, host: location.host, url: location.href,
    };
  }

  const same = (a, b) => !b || ["role", "name", "tag", "type", "href", "host"].every((k) => a[k] === b[k]);
  const holds = (el, hit) => {           // the click at a point would reach the element
    for (let n = hit; n; n = n.parentNode || n.host) if (n === el) return true;
    return !!hit && (hit.contains(el) && hit.tagName === "LABEL" || hit.closest?.("label")?.control === el);
  };
  const hitAt = (x, y) => {
    let hit = document.elementFromPoint(x, y);
    while (hit && shadow(hit)) {
      const inner = shadow(hit).elementFromPoint(x, y);
      if (!inner || inner === hit) break;
      hit = inner;
    }
    return hit;
  };

  // the element's middle, scrolled into view, checked to be what a click there reaches and still what was approved
  function place(r, approved) {
    const el = find(r);
    if (!el) return { error: "gone" };
    if (approved && !same(about(el), approved)) return { error: "changed", now: about(el) };
    if (window !== top) el.scrollIntoView({ block: "nearest", inline: "nearest", behavior: "instant" });   // the frame too
    let b = el.getBoundingClientRect(), box;
    const inWindow = b.top >= 0 && b.left >= 0 && b.bottom <= innerHeight && b.right <= innerWidth;
    // not reached where it is: it may be scrolled away in a list of its own, under what's below that
    for (const scroll of inWindow ? [false, true] : [true]) {
      if (scroll) {
        el.scrollIntoView({ block: "center", inline: "center", behavior: "instant" });
        b = el.getBoundingClientRect();
      }
      box = [...el.getClientRects()].find((q) => q.width > 1 && q.height > 1) || b;
      if (box.width < 1 || box.height < 1) return { error: "it has no size on the page" };
      for (const [fx, fy] of [[.5, .5], [.2, .5], [.8, .5], [.5, .2], [.5, .8]]) {
        const x = box.x + box.width * fx, y = box.y + box.height * fy;
        if (holds(el, hitAt(x, y))) return { x, y, box: [b.x, b.y, b.width, b.height] };
      }
    }
    const over = hitAt(box.x + box.width / 2, box.y + box.height / 2);
    return { error: `covered by ${over ? (role(over) || over.tagName.toLowerCase()) + " " + quote(clean(text(over)), 60) : "nothing visible"}` };
  }

  // where a frame is in its parent: the frame says hello, the parent finds which of its frames said it
  const waiting = new Map();
  addEventListener("message", (e) => {
    const done = typeof e.data === "string" && waiting.get(e.data);
    if (!done) return;
    const walk = (root) => {
      for (const el of root.querySelectorAll("*")) {
        if (el.tagName === "IFRAME" && el.contentWindow === e.source) return el;
        const inner = shadow(el) && walk(shadow(el));
        if (inner) return inner;
      }
      return null;
    };
    const el = walk(document);
    if (!el) return;
    e.stopImmediatePropagation();
    waiting.delete(e.data);
    const b = el.getBoundingClientRect();
    done([b.x + el.clientLeft, b.y + el.clientTop]);
  }, true);

  // the agent's cursor, for whoever watches: it goes to where the next step is, with the agent's name, and fades when
  // nothing more happens. In a closed shadow root, over dialogs too (popover), never in the way of a click or in what's
  // read (aria-hidden). Returns how long it takes to get there
  let cursor = null;
  function show(x, y, label, press) {
    if (x === null) { cursor?.host.remove(); glow(0); return 0; }
    if (!cursor) {
      const host = document.createElement("div"), move = document.createElement("div"), tag = document.createElement("div");
      host.setAttribute("aria-hidden", "true");
      host.popover = "manual";
      host.style.cssText = "all:initial!important;position:fixed!important;inset:0 auto auto 0!important;width:0!important;" +
        "height:0!important;overflow:visible!important;pointer-events:none!important;z-index:2147483647!important";
      move.style.cssText = "position:absolute;left:0;top:0;pointer-events:none;will-change:transform";
      const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg"), path = document.createElementNS(svg.namespaceURI, "path");
      svg.setAttribute("width", "32"); svg.setAttribute("height", "32"); svg.setAttribute("viewBox", "0 0 24 24");
      svg.style.cssText = "position:absolute;left:-4px;top:-3px;filter:drop-shadow(0 1px 2px rgba(0,0,0,.5))";
      path.setAttribute("d", "M3 2 L3 19 L7.6 14.8 L10.6 21.4 L13.6 20 L10.7 13.6 L17 13.2 Z");
      path.setAttribute("fill", "#bb9af7"); path.setAttribute("stroke", "#fff"); path.setAttribute("stroke-width", "1.5");
      path.setAttribute("stroke-linejoin", "round");
      tag.style.cssText = "position:absolute;left:20px;top:26px;padding:2px 7px;background:#bb9af7;color:#1a1b26;border-radius:4px;" +
        "font:600 12px/17px sans-serif;white-space:nowrap;box-shadow:0 1px 3px rgba(0,0,0,.4)";
      svg.append(path);
      move.append(svg, tag);
      host.attachShadow({ mode: "closed" }).append(move);
      cursor = { host, move, tag, x: innerWidth / 2, y: innerHeight / 2, fade: null, trip: null };
    }
    const c = cursor;
    if (!c.host.isConnected) document.documentElement.append(c.host);
    try { c.host.hidePopover(); c.host.showPopover(); } catch (e) { /* a page without popovers: z-index will do */ }
    c.tag.textContent = label;
    const far = Math.hypot(x - c.x, y - c.y), ms = far < 2 ? 0 : Math.min(260, 120 + far / 5);
    c.trip = c.move.animate([{ transform: `translate(${c.x}px,${c.y}px)` }, { transform: `translate(${x}px,${y}px)` }],
      { duration: ms, easing: "cubic-bezier(.3,.7,.3,1)", fill: "forwards" });
    c.x = x; c.y = y;
    c.fade?.cancel();
    c.fade = c.move.animate([{ opacity: 1 }, { opacity: 1, offset: .9 }, { opacity: 0 }], { duration: 6000, fill: "forwards" });
    if (press) {
      const ring = document.createElement("div");
      ring.style.cssText = "position:absolute;left:-14px;top:-14px;width:28px;height:28px;box-sizing:border-box;border:2px solid #bb9af7;border-radius:50%";
      c.move.append(ring);
      ring.animate([{ transform: "scale(.3)", opacity: 1 }, { transform: "scale(1.5)", opacity: 0 }], { duration: 400 }).onfinish = () => ring.remove();
    }
    return ms;
  }

  // a thin border round the page while an agent works in it: `ms` from now it fades, unless there's another step (0: now)
  let edge = null;
  function glow(ms) {
    clearTimeout(edge?.timer);
    if (!ms) { edge?.host.remove(); return; }
    if (!edge) {
      const host = document.createElement("div"), line = document.createElement("div");
      host.popover = "manual";
      host.style.cssText = "all:initial!important;position:fixed!important;inset:0!important;pointer-events:none!important;z-index:2147483646!important";
      line.style.cssText = "position:absolute;inset:0;box-sizing:border-box;border:2px solid #bb9af7;box-shadow:inset 0 0 10px rgba(187,154,247,.45);" +
        "pointer-events:none;transition:opacity .3s";
      host.attachShadow({ mode: "closed" }).append(line);
      edge = { host, line, timer: 0 };
    }
    const { host, line } = edge;
    if (!host.isConnected) document.documentElement.append(host);
    // again on top: the page may have opened a dialog since. The cursor stays over it
    for (const h of [host, cursor?.host]) if (h?.isConnected) try { h.hidePopover(); h.showPopover(); } catch (e) { /* as for the cursor */ }
    line.style.opacity = 1;
    edge.timer = setTimeout(() => {
      line.style.opacity = 0;
      edge.timer = setTimeout(() => host.remove(), 400);
    }, ms);
  }

  // out of the window for good: a panel some extension or page keeps beside the page until it's opened. Nobody can see
  // it, and nothing scrolls it in
  function aside(el, style) {
    if (style.position !== "fixed") return false;
    const b = el.getBoundingClientRect();
    return b.width > 1 && b.height > 1 && (b.right <= 0 || b.left >= innerWidth || b.bottom <= 0 || b.top >= innerHeight);
  }

  globalThis.__mc = {
    show, glow,
    begin(p) { if (!prefix) prefix = p; return prefix; },
    read: (links) => ({ prefix, url: location.href, title: document.title, w: innerWidth, h: innerHeight, lines: lines(links) }),
    about(r) { const el = find(r); return el ? about(el) : null; },
    aboutAt(x, y) { const el = hitAt(x, y); return el ? about(el) : null; },
    aboutFocus() { const el = deep(); return el && el !== document.body ? about(el) : null; },
    sameAt: (x, y, approved) => { const el = hitAt(x, y); return !!el && same(about(el), approved); },
    sameFocus: (approved) => { const el = deep(); return approved ? !!el && same(about(el), approved) : true; },
    place,
    idle: () => [performance.now() - changed, performance.now() - grown],
    ready: () => document.readyState !== "loading" && lines().length > 0,
    where: (token) => new Promise((ok) => { waiting.set(token, ok); setTimeout(() => ok(null), 1500); }),
    hello(token) { parent.postMessage(token, "*"); },
    // focus a field and select what's in it, so what's typed replaces it
    focus(r, all) {
      const el = find(r);
      if (!el) return "gone";
      const what = secret(el);
      if (what) return "secret:" + what;
      if (!field(el)) return "not a field";
      el.focus();
      if (all) {
        if (el.select) el.select();
        else { const s = getSelection(); s.selectAllChildren(el); }
      } else if (el.isContentEditable) getSelection().collapse(el, el.childNodes.length);
      else if (el.setSelectionRange && /^(text|search|url|tel|)$/.test(el.type || "")) el.setSelectionRange(el.value.length, el.value.length);
      return deep() === el || el.contains(deep()) ? "" : "it didn't take the focus";
    },
    select(r, want) {
      const el = find(r);
      if (!el) return "gone";
      if (el.tagName !== "SELECT") return "not a list: click it, then the option";
      const w = clean(String(want)).toLowerCase();
      const all = [...el.options];
      const o = all.find((x) => clean(x.text).toLowerCase() === w || x.value === want) || all.find((x) => clean(x.text).toLowerCase().includes(w));
      if (!o) return `no such option; there are: ${all.slice(0, 30).map((x) => clean(x.text)).join(" | ")}`;
      el.focus();
      o.selected = true;
      el.dispatchEvent(new Event("input", { bubbles: true }));
      el.dispatchEvent(new Event("change", { bubbles: true }));
      return "";
    },
    scroll(r, dy) {
      if (r) { const el = find(r); if (!el) return "gone"; if (!dy) { el.scrollIntoView({ block: "center", behavior: "instant" }); return ""; }
        let s = el; while (s && !(s.scrollHeight > s.clientHeight + 4 && /auto|scroll/.test(getComputedStyle(s).overflowY))) s = s.parentElement;
        (s || document.scrollingElement).scrollBy({ top: dy, behavior: "instant" }); return ""; }
      scrollBy({ top: dy, behavior: "instant" }); return "";
    },
    // in its words, or in the name of something on it (a button that's only a picture)
    has(words) {
      const w = words.toLowerCase();
      return (document.body?.innerText || "").toLowerCase().includes(w) || [...document.querySelectorAll("[aria-label]")]
        .some((el) => el.getAttribute("aria-label").toLowerCase().includes(w) && el.checkVisibility());
    },
    mark(r, on) { const el = find(r); if (!el) return false; if (on) el.setAttribute("data-my-chrome", on); else el.removeAttribute("data-my-chrome"); return true; },
  };
})();
