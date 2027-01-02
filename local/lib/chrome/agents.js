// agents.js — the extension's side of my-chrome (local/lib/mychrome): the agents' hands in this Chrome. It does what
// host.py asks over native messaging and decides nothing itself, but keeps to three things whatever it's asked:
// only tabs it opened or was handed, in the agent's group; a step only on the site (and the very element) that was
// approved; and Stop (the button, Alt + Shift + Q, Cancel on Chrome's debugging bar) detaches from everything first.
//
// The port keeps this worker alive, and host.py alive with it. Reading goes through chrome.scripting (page.js); clicks,
// keys and pictures through chrome.debugger, because only those are real to a page, also in a tab that isn't in front.
//
// Another extension's pages (chrome-extension://) work too, if Chrome was started with --extensions-on-extension-urls
// (config/chrome-flags.conf). chrome.scripting stays closed there, so page.js goes in through the debugger: inWorld().
const HOST = "sami.my_chrome";
const mine = new Map();          // tab id -> { session, attached, dialog, frames: prefix -> frame id, loading: request -> when }
const groups = new Map();        // session -> group id
let port = null, retry = 1000, letters = 0;
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const isExt = (url) => /^chrome-extension:\/\//i.test(url || "");
const within = (p, ms, what) => Promise.race([p, sleep(ms).then(() => { throw new Error(what || "Chrome took too long"); })]);

// ---- the connection ---------------------------------------------------------------------------------------------
function connect() {
  if (port) return;
  const p = chrome.runtime.connectNative(HOST);
  port = p;
  p.onMessage.addListener(async (m) => {
    retry = 1000;
    let reply;
    try {
      if (!Object.hasOwn(OPS, m.op)) throw new Error("no such op");
      if (WORKING.has(m.op)) working(m.tab);
      reply = { id: m.id, result: (await OPS[m.op](m)) ?? null };
    } catch (e) {
      reply = { id: m.id, error: String(e?.message || e) };
    }
    if (port === p) p.postMessage(reply);
  });
  p.onDisconnect.addListener(() => {
    void chrome.runtime.lastError;
    if (port === p) port = null;
    release();
    setTimeout(connect, retry);
    retry = Math.min(retry * 2, 60000);
  });
}
const tell = (event, more) => port?.postMessage({ event, ...more });
chrome.runtime.onStartup.addListener(connect);
chrome.runtime.onInstalled.addListener(connect);
connect();

// ---- the border round a page an agent works in --------------------------------------------------------------------
// From a step until GLOW after the last one, so it stays while the agent thinks about the next. Nothing waits for it, and
// it's drawn only in a tab that's in front
const WORKING = new Set(["go", "read", "click", "drag", "type", "key", "select", "scroll", "upload", "dialog"]);      // look() does it itself, after
const GLOW = 30000;
function working(tab) {
  const t = mine.get(tab);
  if (t) { t.worked = performance.now(); glow(tab); }
}
async function glow(tab) {
  const t = mine.get(tab);
  const left = t ? t.worked + GLOW - performance.now() : 0;
  if (left <= 0 || t.looking) return;
  try {
    if ((await chrome.tabs.get(tab)).active && mine.has(tab) && !t.looking) await run(tab, 0, "glow", left);
    if (!mine.has(tab)) unglow(tab);      // stopped meanwhile
  } catch (e) { /* only for show */ }
}
function unglow(tab) {
  chrome.scripting.executeScript({ target: { tabId: tab }, func: () => { globalThis.__mc?.show(null); } }).catch(() => {});
}

// ---- its tabs ---------------------------------------------------------------------------------------------------
const cdp = (tab, method, params, ms = 10000) =>
  within(chrome.debugger.sendCommand({ tabId: tab }, method, params || {}), ms, `${method} took too long`);

function own(tab) {
  const t = mine.get(tab);
  if (!t) throw new Error("not the agent's tab");
  return t;
}

async function attach(tab) {
  const t = own(tab);
  if (t.attached) return;
  try { await chrome.debugger.attach({ tabId: tab }, "1.3"); } catch (e) {
    if (!/URL of different extension/.test(e.message)) throw e;
    throw new Error("Chrome doesn't let agents on extensions' pages yet: the user has to close it and open it again once, "
      + "so that it starts with --extensions-on-extension-urls (chrome-flags.conf)");
  }
  t.attached = true;
  badge();
  await cdp(tab, "Page.enable");
  own(tab).top = (await cdp(tab, "Page.getFrameTree")).frameTree.frame.id;
  await cdp(tab, "Network.enable", { maxTotalBufferSize: 0, maxResourceBufferSize: 0 });      // only what's under way: settle()
  // the page behaves as if in front: its timers run at full speed and it takes the keyboard
  await cdp(tab, "Emulation.setFocusEmulationEnabled", { enabled: true });
}

async function detach(tab) {
  const t = mine.get(tab);
  if (!t?.attached) return;
  t.attached = false;
  // on an extension's page unglow() can't get in once this is gone
  if (t.world) cdp(tab, "Runtime.evaluate", { contextId: t.world, expression: "globalThis.__mc?.show(null)" }).catch(() => {});
  t.world = 0;
  await chrome.debugger.detach({ tabId: tab }).catch(() => {});
}

function badge() {
  const on = [...mine.values()].some((t) => t.attached);
  chrome.action.setBadgeBackgroundColor({ color: "#f7768e" });
  chrome.action.setBadgeText({ text: on ? "on" : "" });
}

function release(session) {
  for (const [id, t] of [...mine]) {
    if (session && t.session !== session) continue;
    detach(id);
    held.delete(id);
    mine.delete(id);
    unglow(id);
  }
  for (const m of [groups, names]) if (session) m.delete(session); else m.clear();
  badge();
}

function stop() {
  release();
  tell("stop");
}
chrome.action.onClicked.addListener(stop);
chrome.commands.onCommand.addListener((c) => { if (c === "stop") stop(); });
chrome.debugger.onDetach.addListener(({ tabId }, reason) => {
  const t = mine.get(tabId);
  if (!t) return;
  t.attached = false;
  t.world = 0;
  if (reason === "canceled_by_user") stop(); else badge();
});
chrome.debugger.onEvent.addListener(({ tabId }, method, p) => {
  const t = mine.get(tabId);
  if (!t) return;
  if (method === "Page.javascriptDialogOpening") t.dialog = { type: p.type, message: p.message };
  if (method === "Page.javascriptDialogClosed") t.dialog = null;
  // on its way to another page: until that one is there, what's read is still the old one
  if (/^Page\.frame(RequestedNavigation|StartedNavigating)$/.test(method) && p.frameId === t.top
      && !/^(sameDocument|historySameDocument)$/.test(p.navigationType || "") && !/^new/.test(p.disposition || "")) t.going = performance.now();
  if ((method === "Page.frameNavigated" && !p.frame.parentId) || (method === "Page.frameStoppedLoading" && p.frameId === t.top)) t.going = 0;
  if (method === "Page.frameNavigated" && !p.frame.parentId) t.world = 0;
  if (method === "Page.domContentEventFired") glow(tabId);      // another page
  if (method === "Network.requestWillBeSent" && /^(XHR|Fetch|Document|Script)$/.test(p.type)) t.loading.set(p.requestId, performance.now());
  if (method === "Network.loadingFinished" || method === "Network.loadingFailed") t.loading.delete(p.requestId);
});

// a picture of the tab: a frame of a screencast, which comes also behind another tab and on a workspace that isn't on the
// screen. Page.captureScreenshot waits there for the window to be drawn, and the desktop asks a hidden one for nothing
async function frame(tab, ms) {
  let last = null, came;
  const first = new Promise((r) => { came = r; });
  const on = (from, method, p) => {
    if (from.tabId !== tab || method !== "Page.screencastFrame") return;
    last = p.data;
    came();
    cdp(tab, "Page.screencastFrameAck", { sessionId: p.sessionId }).catch(() => {});      // or no more come
  };
  chrome.debugger.onEvent.addListener(on);
  try {
    await cdp(tab, "Page.startScreencast", { format: "jpeg", quality: 92 }, ms);
    await within(first, ms, "no frame came");
    // the first can be from before the last step: the one after the page has drawn twice isn't
    await cdp(tab, "Runtime.evaluate", { awaitPromise: true,
      expression: "new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(() => r())))" }, 400).catch(() => {});
    await sleep(60);
    return last;
  } finally {
    chrome.debugger.onEvent.removeListener(on);
    await cdp(tab, "Page.stopScreencast", {}, ms).catch(() => {});
  }
}

const names = new Map();         // session -> the agent's name, on its cursor
async function join(tab, session, title) {
  if (title) names.set(session, title);
  // not to be discarded: Memory Saver would, and so would tabs.js (it skips these)
  await chrome.tabs.update(tab, { autoDiscardable: false });
  const { windowId } = await chrome.tabs.get(tab);
  let group = groups.get(session);
  if (group !== undefined) {
    const g = await chrome.tabGroups.get(group).catch(() => null);
    if (!g || g.windowId !== windowId) group = undefined;
  }
  const id = await chrome.tabs.group({ tabIds: [tab], ...(group === undefined ? { createProperties: { windowId } } : { groupId: group }) });
  if (group === undefined) {
    groups.set(session, id);
    await chrome.tabGroups.update(id, { title, color: "purple" });
  }
  mine.set(tab, { session, label: title || names.get(session) || "Agent", attached: false, dialog: null, frames: {}, group: id, loading: new Map(), acted: 0, top: "", world: 0, going: 0, worked: -Infinity, looking: false });
}

chrome.tabs.onRemoved.addListener((id) => { held.delete(id); if (mine.delete(id)) { badge(); tell("closed", { tab: id }); } });
chrome.tabs.onUpdated.addListener((id, change) => {
  const t = mine.get(id);      // dragged out of the group: yours again
  if (t && "groupId" in change && change.groupId !== t.group) {
    detach(id);
    mine.delete(id);
    unglow(id);
    badge();
    tell("closed", { tab: id });
  }
});
// a tab its page opened is the agent's too, and doesn't take over the window
let front = null;
chrome.tabs.onActivated.addListener(({ tabId, windowId }) => { if (mine.has(tabId)) glow(tabId); else front = { tabId, windowId }; });
// sourceTabId, never the tab's openerTabId: that one is whatever tab you had in front
chrome.webNavigation.onCreatedNavigationTarget.addListener(async ({ tabId, sourceTabId }) => {
  const from = mine.get(sourceTabId);
  if (!from) return;
  const before = front;
  try {
    const tab = await chrome.tabs.get(tabId);
    await join(tabId, from.session, "");
    if (tab.active && before && before.windowId === tab.windowId) await chrome.tabs.update(before.tabId, { active: true });
    tell("opened", { tab: tabId, session: from.session });
  } catch (e) { /* closed again already */ }
});

// ---- the page ---------------------------------------------------------------------------------------------------
// the same as run() on an extension's page, in an isolated world made through the debugger: one per document
let pageJs = null;
async function inWorld(tab, name, args) {
  await attach(tab);
  const t = own(tab);
  const ask = async (expression) => {
    const r = await cdp(tab, "Runtime.evaluate", { contextId: t.world, expression, returnByValue: true, awaitPromise: true });
    if (r.exceptionDetails) throw new Error(r.exceptionDetails.exception?.description?.split("\n")[0] || r.exceptionDetails.text);
    return r.result.value;
  };
  const call = `(async () => globalThis.__mc ? { v: await __mc[${JSON.stringify(name)}](...${JSON.stringify(args)}) } : null)()`;
  let r = t.world ? await ask(call).catch((e) => { if (/context/i.test(e.message)) return null; throw e; }) : null;
  if (!r) {
    pageJs ||= await (await fetch(chrome.runtime.getURL("page.js"))).text();
    t.world = (await cdp(tab, "Page.createIsolatedWorld", { frameId: t.top, worldName: "my-chrome-page" })).executionContextId;
    await ask(pageJs + "\n;0");
    r = await ask(call);
  }
  return r?.v;
}

async function run(tab, frame, name, ...args) {
  if (!frame && mine.has(tab) && isExt((await chrome.tabs.get(tab)).url)) return inWorld(tab, name, args);
  const target = { tabId: tab, frameIds: [frame] };
  const go = () => chrome.scripting.executeScript({
    target, args: [name, args], func: (n, a) => (globalThis.__mc ? { v: globalThis.__mc[n](...a) } : null),
  });
  const go2 = () => chrome.scripting.executeScript({      // the ones that answer later
    target, args: [name, args], func: async (n, a) => ({ v: await globalThis.__mc[n](...a) }),
  });
  if (name === "where") return (await go2())[0]?.result?.v;
  let [r] = await go();
  if (!r?.result) {
    await chrome.scripting.executeScript({ target, files: ["page.js"] });
    [r] = await go();
  }
  return r?.result?.v;
}

// a, b … z, aa …: a new one for every document, so an old page's refs never fit
function letter() {
  let n = letters++, s = "";
  do { s = String.fromCharCode(97 + (n % 26)) + s; n = Math.floor(n / 26) - 1; } while (n >= 0);
  return s;
}

async function read(tab, links) {
  const t = own(tab);
  const frames = (await chrome.webNavigation.getAllFrames({ tabId: tab })) || [];
  if (!frames.some((f) => !f.frameId)) frames.unshift({ frameId: 0 });      // an extension's page isn't in that list
  const out = await Promise.all(frames.map(async (f) => {
    if (f.frameId && !/^https?:|^about:(blank|srcdoc)/.test(f.url)) return null;
    try {
      const p = await within(run(tab, f.frameId, "begin", letter()), 4000);
      const r = await within(run(tab, f.frameId, "read", !!links), 8000);
      if (f.frameId && (r.w * r.h < 5000 || !r.lines.length)) return null;      // a tracker, an empty ad
      t.frames[p] = f.frameId;
      return { frame: f.frameId, ...r };
    } catch (e) {
      if (!f.frameId) throw e;
      return null;
    }
  }));
  return { frames: out.filter(Boolean), dialog: t.dialog };
}

function frameOf(tab, ref) {
  const p = /^([a-z]+)\d+$/.exec(ref || "");
  const f = p && own(tab).frames[p[1]];
  if (f === undefined || f === null) throw new Error(`no element ${ref}: read the page again`);
  return f;
}

async function offset(tab, frame) {      // of a frame in the tab, through its parents
  let x = 0, y = 0;
  const all = new Map((await chrome.webNavigation.getAllFrames({ tabId: tab })).map((f) => [f.frameId, f]));
  while (frame) {
    const parent = all.get(frame).parentFrameId;
    await run(tab, parent, "idle");
    const token = "my-chrome-" + crypto.randomUUID();
    const at = run(tab, parent, "where", token);
    await sleep(5);
    await run(tab, frame, "hello", token);
    const p = await at;
    if (!p) throw new Error("can't find where that frame is on the page");
    x += p[0]; y += p[1];
    frame = parent;
  }
  return [x, y];
}

async function onSite(tab, site) {      // still the site the step was approved for
  const { url, pendingUrl } = await chrome.tabs.get(tab);
  const now = new URL(url);
  if (!/^(https?|chrome-extension):$/.test(now.protocol) || now.host !== site) throw new Error("the tab is on another site now");
  return pendingUrl || url;
}

async function point(m) {
  const frame = frameOf(m.tab, m.ref);
  let p = await run(m.tab, frame, "place", m.ref, m.approved || null);
  // still moving, or something fading over it: a moment
  for (let n = 0; n < 6 && p?.error?.startsWith("covered"); n++) {
    await sleep(150);
    p = await run(m.tab, frame, "place", m.ref, m.approved || null);
  }
  if (!p || p.error) throw new Error(p?.error === "gone" ? `${m.ref} is gone from the page: read it again`
    : p?.error === "changed" ? `${m.ref} changed since it was looked at (now ${p.now.role} "${p.now.name}"): read the page again` : `${m.ref}: ${p?.error}`);
  const [dx, dy] = await offset(m.tab, frame);
  return [p.x + dx, p.y + dy, p.box && [p.box[0] + dx, p.box[1] + dy, p.box[2], p.box[3]]];
}

// the agent's cursor goes to where the step will be, if that tab is in front (someone may be watching; behind another
// tab it would only cost time). What the step is done to is checked after this, not before
async function show(tab, x, y, press) {
  try {
    if (!(await chrome.tabs.get(tab)).active) return;
    const ms = await run(tab, 0, "show", x, y, own(tab).label, !!press);
    if (!press) await sleep(ms);
  } catch (e) { /* only for show */ }
}
async function mouse(tab, type, x, y, more) {
  const t = own(tab);
  const done = cdp(tab, "Input.dispatchMouseEvent", { type, x, y, ...more });
  // a click that opens a dialog doesn't come back until the dialog is answered
  const asked = (async () => { while (!t.dialog) await sleep(30); })();
  await Promise.race([done, asked]);
  done.catch(() => {});
}

const KEYS = { enter: ["Enter", 13, "\r"], tab: ["Tab", 9], escape: ["Escape", 27], esc: ["Escape", 27], backspace: ["Backspace", 8],
  delete: ["Delete", 46], space: [" ", 32, " "], up: ["ArrowUp", 38], down: ["ArrowDown", 40], left: ["ArrowLeft", 37],
  right: ["ArrowRight", 39], arrowup: ["ArrowUp", 38], arrowdown: ["ArrowDown", 40], arrowleft: ["ArrowLeft", 37],
  arrowright: ["ArrowRight", 39], home: ["Home", 36], end: ["End", 35], pageup: ["PageUp", 33], pagedown: ["PageDown", 34] };
const MODS = { alt: 1, ctrl: 2, control: 2, meta: 4, shift: 8 };

async function press(tab, combo) {
  const parts = combo === "+" ? ["+"] : combo.split("+").map((s) => s.trim()).filter(Boolean);
  const last = parts.pop() || "";
  let mods = 0;
  for (const p of parts) { const v = MODS[p.toLowerCase()]; if (!v) throw new Error(`no such key: ${combo}`); mods |= v; }
  const known = KEYS[last.toLowerCase()];
  if (!known && last.length !== 1 && !/^F\d{1,2}$/i.test(last)) throw new Error(`no such key: ${combo}`);
  const [key, code, txt] = known || (last.length === 1
    ? [mods & 8 ? last.toUpperCase() : last, last.toUpperCase().charCodeAt(0), mods & 3 ? undefined : last]
    : [last.toUpperCase(), 111 + Number(last.slice(1))]);
  const base = { key, windowsVirtualKeyCode: code, modifiers: mods,
    code: /^[a-z]$/i.test(last) ? "Key" + last.toUpperCase() : /^\d$/.test(last) ? "Digit" + last : key === " " ? "Space" : key };
  const commands = mods === 2 && last.toLowerCase() === "a" ? ["selectAll"] : undefined;
  const t = own(tab);
  const down = cdp(tab, "Input.dispatchKeyEvent", { type: txt && !(mods & 6) ? "keyDown" : "rawKeyDown", text: mods & 6 ? undefined : txt, commands, ...base });
  await Promise.race([down, (async () => { while (!t.dialog) await sleep(30); })()]);
  down.catch(() => {});
  if (!t.dialog) await cdp(tab, "Input.dispatchKeyEvent", { type: "keyUp", ...base }, 3000).catch(() => {});
}

// until what a step did is on the page. acted() is called right before the step itself, so that what's counted is the
// step's: once the page has got something new since then, has been quiet for a moment and has what it asked the network
// for, it's done; with nothing new yet it gets a fifth of a second to begin. Or it's been long enough: some requests
// never end. `fresh`, another page: not before there's something on it to read, since an app often comes as an empty
// page that is complete to Chrome and fetches the rest
const acted = (tab) => { own(tab).acted = performance.now(); };
async function settle(tab, most = 1000, fresh = false) {
  const began = own(tab).acted || performance.now();
  const end = performance.now() + most;
  let blank = performance.now() + 5000;      // how long an empty page is waited for
  await sleep(40);
  for (;;) {
    if (own(tab).dialog) return;
    const { status } = await chrome.tabs.get(tab);
    const now = performance.now();
    const [idle, grown] = await run(tab, 0, "idle").catch(() => null) || [0, 0];
    const waits = own(tab).going >= began || [...own(tab).loading.values()].some((at) => at >= began);
    if (status === "loading" && now < end + 14000) {
      // most of a page is there long before its last picture: quiet for half a second is enough
      if (!own(tab).going && idle > 500 && (!waits || now >= end) && (await ready(tab))) return;
      blank = now + 5000;
      await sleep(80);
      continue;
    }
    const done = now >= end || (idle >= 100 && !waits && (grown < now - began || now - began >= 200));
    // empty, and nothing on its way: a page that's only a picture
    if (done && (!fresh || now >= blank || (idle >= 1000 && !waits) || (await ready(tab)))) return;
    await sleep(waits || done ? 30 : Math.max(20, 105 - idle));
  }
}
const ready = (tab) => run(tab, 0, "ready").catch(() => false);

// `area` of a picture of the whole view (`view` CSS pixels wide), at most `most` pixels wide
async function cut(data, area, view, most) {
  const all = await createImageBitmap(new Blob([Uint8Array.from(atob(data), (c) => c.charCodeAt(0))]));
  const k = all.width / view;      // the screen's scale and the page's zoom
  const scale = Math.min(1, most / area.width);
  const to = new OffscreenCanvas(Math.max(1, Math.round(area.width * scale)), Math.max(1, Math.round(area.height * scale)));
  const g = to.getContext("2d");
  g.imageSmoothingQuality = "high";
  g.drawImage(all, area.x * k, area.y * k, area.width * k, area.height * k, 0, 0, to.width, to.height);
  all.close();
  const bytes = new Uint8Array(await (await to.convertToBlob({ type: "image/webp", quality: 0.75 })).arrayBuffer());
  let s = "";
  for (let i = 0; i < bytes.length; i += 32768) s += String.fromCharCode(...bytes.subarray(i, i + 32768));
  return { data: btoa(s), scale };
}

async function windowFor() {
  const w = await chrome.windows.getLastFocused({ windowTypes: ["normal"] }).catch(() => null);
  if (w && w.type === "normal" && !w.incognito) return w.id;
  const any = (await chrome.windows.getAll({ windowTypes: ["normal"] })).find((x) => !x.incognito);
  return any ? any.id : (await chrome.windows.create({ focused: false })).id;
}

// The files to upload come from host.py, read there once the user has said yes to them: Chrome lets an extension name a
// file by its path only if it may read every file here ("Not allowed"), and this one needn't
const held = new Map();          // tab -> its files: [{ name, type, at, parts: base64 }]
async function put(tab, frameId, node) {
  const files = held.get(tab);
  if (!files?.length) throw new Error("the files didn't arrive");
  const call = async (objectId, fn, ...args) => {
    const r = await cdp(tab, "Runtime.callFunctionOn", { objectId, functionDeclaration: String(fn), arguments: args }, 30000);
    if (r.exceptionDetails) throw new Error(`the file couldn't be handed over: ${r.exceptionDetails.exception?.description?.split("\n")[0] || r.exceptionDetails.text}`);
    return r.result;
  };
  // a world of our own: the page's scripts can't change what these do
  const { executionContextId } = await cdp(tab, "Page.createIsolatedWorld", { frameId, worldName: "my-chrome" });
  const { object } = await cdp(tab, "DOM.resolveNode", { ...node, executionContextId });
  const list = await call(object.objectId, function () { return new DataTransfer(); });
  try {
    for (const { name, type, at, parts } of files) {
      const bytes = await call(object.objectId, function () { return []; });
      for (const p of parts) await call(bytes.objectId, function (b) { this.push(Uint8Array.fromBase64(b)); }, { value: p });
      await call(list.objectId, function (b, n, t, lastModified) { this.items.add(new File(b, n, { type: t, lastModified })); },
        { objectId: bytes.objectId }, { value: name }, { value: type }, { value: at });
      cdp(tab, "Runtime.releaseObject", { objectId: bytes.objectId }).catch(() => {});
    }
    acted(tab);
    await call(object.objectId, function (d) {
      this.files = d.files;
      for (const e of ["input", "change"]) this.dispatchEvent(new Event(e, { bubbles: true, composed: e === "input" }));
    }, { objectId: list.objectId });
  } finally {
    for (const { objectId } of [list, object]) cdp(tab, "Runtime.releaseObject", { objectId }).catch(() => {});
  }
}

// upload with a button that opens the file window: Chrome says which field it's for instead of opening it
async function choose({ tab, site, ref, approved }) {
  // another site's frame isn't covered: its button would open the real window on the user's screen
  if (new URL(approved.url).host !== site) throw new Error("can't upload inside another site's frame");
  let opened;
  const asked = new Promise((r) => { opened = r; });
  const on = (from, method, p) => { if (from.tabId === tab && method === "Page.fileChooserOpened") opened(p); };
  chrome.debugger.onEvent.addListener(on);
  try {
    await cdp(tab, "Page.setInterceptFileChooserDialog", { enabled: true });
    await OPS.click({ tab, site, ref, approved });
    const { backendNodeId, frameId, mode } = await within(asked, 3000, `${ref} was clicked, but opened no file window: read the page again`);
    if (!backendNodeId) throw new Error("that file window has no field behind it: only the user can use it");
    if (held.get(tab)?.length > 1 && mode !== "selectMultiple") throw new Error("it takes one file at a time");
    await onSite(tab, site);
    await put(tab, frameId, { backendNodeId });
  } finally {
    chrome.debugger.onEvent.removeListener(on);
    await cdp(tab, "Page.setInterceptFileChooserDialog", { enabled: false }).catch(() => {});
  }
}

async function upload({ tab, site, ref, approved }) {
  await attach(tab);
  await onSite(tab, site);
  if (approved.type !== "file") return choose({ tab, site, ref, approved });
  const frame = frameOf(tab, ref);
  if (frame) throw new Error("can't upload inside a frame");
  const now = await run(tab, 0, "about", ref);
  if (!now || now.type !== "file" || now.name !== approved.name) throw new Error(`${ref} isn't that file field now: read the page again`);
  const mark = crypto.randomUUID();
  await run(tab, 0, "mark", ref, mark);
  try {
    const { root } = await cdp(tab, "DOM.getDocument", { depth: 0 });
    const { nodeId } = await cdp(tab, "DOM.querySelector", { nodeId: root.nodeId, selector: `[data-my-chrome="${mark}"]` });
    if (!nodeId) throw new Error("can't reach that file field");
    if (held.get(tab)?.length > 1 && !(await cdp(tab, "DOM.getAttributes", { nodeId })).attributes.includes("multiple")) throw new Error("it takes one file at a time");
    await put(tab, own(tab).top, { nodeId });
  } finally { await run(tab, 0, "mark", ref, ""); }
}

// ---- what host.py can ask ---------------------------------------------------------------------------------------
const OPS = {
  async open({ session, title, url }) {
    const [f] = await chrome.tabs.query({ active: true, lastFocusedWindow: true });
    if (f && !mine.has(f.id)) front = { tabId: f.id, windowId: f.windowId };
    // an extension's page only opens as a tab's first one: sent there later, Chrome blocks it
    const ext = isExt(url);
    const tab = await chrome.tabs.create({ url: ext ? url : "about:blank", active: false, windowId: await windowFor() });
    await join(tab.id, session, title);
    try { await attach(tab.id); } catch (e) {
      if (ext) chrome.tabs.remove(tab.id).catch(() => {});
      throw e;
    }
    if (ext) {
      acted(tab.id);
      await settle(tab.id, 1500, true);
      return { tab: tab.id, ...(await OPS.info({ tab: tab.id })) };
    }
    const r = await OPS.go({ tab: tab.id, url });
    return { tab: tab.id, ...r };
  },
  async go({ tab, url, how }) {
    await attach(tab);
    own(tab).frames = {};
    acted(tab);
    if (url) {
      if (isExt(url)) {      // within the same extension: the page goes there itself, which it may
        if (new URL((await chrome.tabs.get(tab)).url).host !== new URL(url).host) throw new Error("that extension's page needs a new tab");
        await cdp(tab, "Runtime.evaluate", { expression: `location.assign(${JSON.stringify(url)})` });
        await settle(tab, 1500, true);
        return OPS.info({ tab });
      }
      if (!/^https?:\/\//i.test(url)) throw new Error("only http, https and extensions' addresses");
      const r = await cdp(tab, "Page.navigate", { url }, 30000);
      if (r.errorText && r.errorText !== "net::ERR_ABORTED") throw new Error(`${url}: ${r.errorText}`);
    } else if (how === "reload") await chrome.tabs.reload(tab);
    else if (how === "back") await chrome.tabs.goBack(tab);
    else await chrome.tabs.goForward(tab);
    await settle(tab, 1500, true);
    return OPS.info({ tab });
  },
  async info({ tab }) {
    const t = own(tab);
    const { url, title, status } = await chrome.tabs.get(tab);
    return { url, title, status, dialog: t.dialog };
  },
  read: ({ tab, links }) => read(tab, links),
  settle: ({ tab, most }) => settle(tab, most),
  async about({ tab, ref, x, y }) {
    if (ref) return run(tab, frameOf(tab, ref), "about", ref);
    return x === undefined ? run(tab, 0, "aboutFocus") : run(tab, 0, "aboutAt", x, y);
  },
  async click(m) {
    await attach(m.tab);
    await onSite(m.tab, m.site);
    let x = m.x, y = m.y;
    if (m.ref) {
      await show(m.tab, ...(await point(m)).slice(0, 2));
      [x, y] = await point(m);
    } else {
      await show(m.tab, x, y);
      if (!(await run(m.tab, 0, "sameAt", x, y, m.approved))) throw new Error("something else is there now: look again");
    }
    acted(m.tab);
    // not waited for: a tab that isn't in front draws twice a second, and a move is only done when drawn. What
    // follows still comes after it
    mouse(m.tab, "mouseMoved", x, y).catch(() => {});
    if (m.hover) return;
    show(m.tab, x, y, true);
    for (let n = 1; n <= (m.count || 1); n++) {
      await mouse(m.tab, "mousePressed", x, y, { button: m.button || "left", clickCount: n });
      if (!own(m.tab).dialog) await mouse(m.tab, "mouseReleased", x, y, { button: m.button || "left", clickCount: n });
    }
  },
  async drag(m) {
    await attach(m.tab);
    await onSite(m.tab, m.site);
    await show(m.tab, ...(await point(m)).slice(0, 2));
    const [x, y] = await point(m);
    const [tx, ty] = await point({ tab: m.tab, ref: m.to });
    acted(m.tab);
    await mouse(m.tab, "mouseMoved", x, y);
    await mouse(m.tab, "mousePressed", x, y, { button: "left", clickCount: 1 });
    for (let i = 1; i <= 8; i++) { await mouse(m.tab, "mouseMoved", x + (tx - x) * i / 8, y + (ty - y) * i / 8, { button: "left", buttons: 1 }); await sleep(15); }
    await mouse(m.tab, "mouseReleased", tx, ty, { button: "left", clickCount: 1 });
  },
  async type({ tab, site, ref, text, add }) {
    await attach(tab);
    await onSite(tab, site);
    if (ref) {
      const at = await point({ tab, ref }).catch(() => null);      // for the cursor: a field can be typed in without being seen
      if (at) await show(tab, at[0], at[1]);
      acted(tab);
      const no = await run(tab, frameOf(tab, ref), "focus", ref, !add);
      if (no) throw new Error(no.startsWith("secret:") ? `${ref} is a ${no.slice(7)} field: only the user fills it` : `${ref}: ${no}`);
    } else {
      const at = await run(tab, 0, "aboutFocus");
      if (at?.secret) throw new Error(`the focus is in a ${at.secret} field: only the user fills it`);
      acted(tab);
    }
    if (text === "" && !add) await press(tab, "Delete");
    else await cdp(tab, "Input.insertText", { text });
  },
  async key({ tab, site, key, approved }) {
    await attach(tab);
    await onSite(tab, site);
    const at = await run(tab, 0, "aboutFocus");
    if (at?.secret && !/^(tab|escape|esc)$/i.test(key)) throw new Error(`the focus is in a ${at.secret} field: only the user fills it`);
    if (approved && !(await run(tab, 0, "sameFocus", approved))) throw new Error("the focus moved: read the page again");
    acted(tab);
    await press(tab, key);
  },
  async select({ tab, site, ref, value }) {
    await onSite(tab, site);
    acted(tab);
    const no = await run(tab, frameOf(tab, ref), "select", ref, value);
    if (no) throw new Error(`${ref}: ${no}`);
  },
  async scroll({ tab, site, ref, by }) {
    await onSite(tab, site);
    acted(tab);
    const no = await run(tab, ref ? frameOf(tab, ref) : 0, "scroll", ref || "", by || 0);
    if (no) throw new Error(`${ref}: ${no}`);
  },
  async has({ tab, words }) {
    for (const f of [0, ...Object.values(own(tab).frames)]) if (await run(tab, f, "has", words).catch(() => false)) return true;
    return false;
  },
  // a piece of a file for upload; the first of the first one starts afresh
  hold({ tab, n, name, type, at, part }) {
    own(tab);
    if (n === 0 && name) held.set(tab, []);
    const files = held.get(tab);
    if (name) files.push({ name, type, at, parts: [] });
    files[n].parts.push(part);
  },
  async upload(m) {
    try { await upload(m); } finally { held.delete(m.tab); }
  },
  async dialog({ tab, accept, text }) {
    if (!own(tab).dialog) throw new Error("no dialog is open");
    acted(tab);
    await cdp(tab, "Page.handleJavaScriptDialog", { accept: !!accept, ...(text ? { promptText: text } : {}) });
    own(tab).dialog = null;
  },
  async look({ tab, ref, width }) {
    await attach(tab);
    const box = ref ? (await point({ tab, ref }))[2] : null;
    const at = await run(tab, 0, "read").then((r) => ({ w: r.w, h: r.h }));
    const x = box ? Math.max(0, box[0] - 8) : 0, y = box ? Math.max(0, box[1] - 8) : 0;
    const area = box ? { x, y, width: Math.min(at.w, box[0] + box[2] + 8) - x, height: Math.min(at.h, box[1] + box[3] + 8) - y }
      : { x: 0, y: 0, width: at.w, height: at.h };
    const t = own(tab);
    t.looking = true;
    await run(tab, 0, "show", null).catch(() => {});      // the cursor and the border: not in the agent's own picture
    // the whole view as it is, cut and made smaller here: given a clip with a scale, Chrome draws the tab itself at that
    // scale for the picture, and whoever watches sees the page shrink into a corner
    const data = await frame(tab, 2500)
      .catch(async () => (await cdp(tab, "Page.captureScreenshot", { format: "jpeg", quality: 92 }, 2500)).data)
      .catch(() => { throw new Error("no picture came. Use read"); })
      .finally(() => { t.looking = false; working(tab); });
    return { ...(await cut(data, area, at.w, width || 1024)), x: area.x, y: area.y };
  },
  async close({ tab }) { own(tab); await chrome.tabs.remove(tab); },
  // you want to see it, from the panel
  async reveal({ tab }) {
    own(tab);
    const { windowId } = await chrome.tabs.update(tab, { active: true });
    await chrome.windows.update(windowId, { focused: true });
  },
  // the tab you're on, for you to be asked about; adopt() after you said yes, and only if it's still there
  async front() {
    const all = await chrome.tabs.query({ active: true, windowType: "normal" });
    const t = all.find((x) => x.windowId === front?.windowId && !mine.has(x.id)) || all.find((x) => !mine.has(x.id));
    return t && !t.incognito && /^(https?|chrome-extension):/.test(t.url || "") ? { tab: t.id, url: t.url, title: t.title } : null;
  },
  async adopt({ tab, session, title, url }) {
    if (mine.has(tab)) throw new Error("already an agent's tab");
    if ((await chrome.tabs.get(tab)).url !== url) throw new Error("that tab went to another page meanwhile");
    await join(tab, session, title);
    await attach(tab);
  },
  release: ({ session }) => release(session),
  halt: () => stop(),
  shortcut: async () => (await chrome.commands.getAll()).find((c) => c.name === "stop")?.shortcut || "",
  version: () => chrome.runtime.getManifest().version,
};
