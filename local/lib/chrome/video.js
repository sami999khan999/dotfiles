// video.js — the video a tab plays, small, for the bar's player card (config/waybar/bartips/video.c). While a tab with a
// video is heard, a line to local/lib/cardvideo/host.py is open; pictures are taken only while that says a card is on
// screen (watch). The page is asked for each one: its own timers run once a second in a background tab, this worker's don't.
// A video the page may not read itself (another site's, a protected one) gives none: the card keeps the cover.
const HOST = "sami.card_video";
const WATCH_CONSOLE = "kddbgcjlmehclckjjhfcaklibfnmcnff";   // sami's YouTube extension (its id is its folder's, ~/code/watch-console/release)
const GAP = 50;            // ms between two pictures: 20 a second
const heard = new Set();   // tabs that sound, the last to start at the end
let host = null, eye = null, tabless = false, tab = null, watch = false, asked = 0, busy = false, next = 0;

// in the page: its largest playing video, drawn small each time it's asked for
function look() {
  if (globalThis.__cardVideo) return;
  const canvas = document.createElement("canvas"), pen = canvas.getContext("2d");
  const shot = () => {
    const v = [...document.querySelectorAll("video")].filter((v) => !v.paused && v.readyState >= 2 && v.videoWidth)
      .sort((a, b) => b.clientWidth * b.clientHeight - a.clientWidth * a.clientHeight)[0];
    if (!v) return null;
    const k = Math.min(1, 320 / v.videoWidth, 320 / v.videoHeight);
    const w = Math.max(1, Math.round(v.videoWidth * k)), h = Math.max(1, Math.round(v.videoHeight * k));
    if (canvas.width !== w || canvas.height !== h) Object.assign(canvas, { width: w, height: h });
    try {
      pen.drawImage(v, 0, 0, w, h);
      return canvas.toDataURL("image/jpeg", 0.75).split(",")[1];
    } catch {
      return null;       // another site's video
    }
  };
  globalThis.__cardVideo = true;
  const signs = ["playing", "timeupdate"];   // (a video's own events, seen from the document on their way down)
  const open = () => {
    if (!shot()) return false;
    for (const s of signs) document.removeEventListener(s, open, true);
    globalThis.__cardVideo = false;
    const line = chrome.runtime.connect({ name: "card-video" });   // (throws in a page left from before an update: over)
    globalThis.__cardVideo = true;
    line.onMessage.addListener(() => line.postMessage(shot()));
    line.onDisconnect.addListener(() => { globalThis.__cardVideo = false; });
    return true;
  };
  // none plays yet (a page just reloaded, the next song still loading): the line opens as one does
  if (!open()) for (const s of signs) document.addEventListener(s, open, true);
}

function ask() {
  clearTimeout(next);
  if (!watch || !eye || busy) return;      // (one at a time, however often a card comes and goes)
  busy = true;
  asked = performance.now();
  eye.postMessage(1);
}

function drop() {
  eye?.disconnect();
  host?.disconnect();
  eye = host = null;
  tabless = false;
  watch = busy = false;
}

async function follow() {
  const now = [...heard].at(-1) ?? null;
  if (now !== tab && !(tabless && now === null)) drop();
  tab = now;
  if (tab === null || eye) return;
  await chrome.scripting.executeScript({ target: { tabId: tab, allFrames: true }, func: look }).catch(() => {});   // (not a page of Chrome's own)
}

chrome.runtime.onConnect.addListener((line) => {
  if (line.name !== "card-video") return;
  if (eye || line.sender?.tab?.id !== tab) return line.disconnect();
  take(line, false);
});

// Watch Console's background player: a page of its own, no tab, and Chrome lets no other extension into it. So it opens the
// line itself when it plays, once it knows this extension's id (each PC's own): said each time this worker starts.
// What began last is shown; one that only goes on ("again") leaves a tab that is heard its place.
chrome.runtime.onConnectExternal.addListener((line) => {
  const again = line.name === "card-video-again";
  if (line.sender?.id !== WATCH_CONSOLE || !(again || line.name === "card-video") || (again && (eye || heard.size))) return line.disconnect();
  drop();
  take(line, true);
});
chrome.runtime.sendMessage(WATCH_CONSOLE, { type: "card-hello" }).catch(() => {});   // (not installed here)

function take(line, frame) {
  eye = line;
  tabless = frame;
  line.onMessage.addListener((picture) => {
    if (line !== eye) return;
    busy = false;
    if (!watch) return;
    if (typeof picture === "string" && picture.length < 300000) host?.postMessage(picture);
    clearTimeout(next);
    next = setTimeout(ask, Math.max(0, GAP - (performance.now() - asked)));
  });
  line.onDisconnect.addListener(() => {
    void chrome.runtime.lastError;
    if (line !== eye) return;
    drop();                        // the page went: looked at again when it's loaded (onUpdated)
    if (frame) follow();           // a tab that is heard too
  });
  const h = host = chrome.runtime.connectNative(HOST);
  h.onMessage.addListener((m) => {
    if (h !== host) return;
    const was = watch;
    watch = m.watch === true;
    if (watch && !was) ask();
  });
  h.onDisconnect.addListener(() => {
    void chrome.runtime.lastError;
    if (h === host) drop();        // no host on this PC, or it ended
  });
}

chrome.tabs.onUpdated.addListener((id, change, t) => {
  if ("audible" in change || "mutedInfo" in change) {
    const on = t.audible && !t.mutedInfo?.muted && !t.incognito;
    if (on === heard.has(id)) return;
    on ? heard.add(id) : heard.delete(id);
    follow();
  } else if (id === tab && !eye && (change.status === "complete" || change.title)) follow();   // the next song may have one
});
chrome.tabs.onRemoved.addListener((id) => { if (heard.delete(id)) follow(); });
chrome.tabs.query({ audible: true }).then((tabs) => {   // this worker started again meanwhile
  for (const t of tabs) if (!t.mutedInfo?.muted && !t.incognito) heard.add(t.id);
  follow();
});
