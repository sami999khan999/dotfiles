// background.js — Desktop Companion: everything this desktop needs of Chrome, one part per job:
//   downloads.js   each download goes to the download manager
//   tabs.js        the open tabs, for Setups; background tabs sleep until you go to them
//   agents.js      the coding agents' way into this Chrome, with your permission (my-chrome); page.js reads a page for it
//   video.js       a playing tab's video, small, for the bar's player card
//   youtube.js     (a content script, not from here) next / previous for the desktop's media controls (MPRIS)
// A new need is a new part here, not a new extension. Modules, so each keeps its own names; the parts share nothing.
//
// Packed per PC by `downloads enable` (local/lib/downloads/downloads.py); a change to any file here needs the version in
// manifest.json raised, or Chrome keeps the old one. Its update_url is what Chrome checks for updates once it's installed
// (the policy's URL only installs it): without it, Chrome never updates it.
import "./downloads.js";
import "./tabs.js";
import "./agents.js";
import "./video.js";
