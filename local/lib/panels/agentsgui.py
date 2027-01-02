#!/usr/bin/env python3
# agentsgui.py — the agentmux app (Super + Alt + A; Super + A and workspace 1 open the tmux agentmux, which stays: the same threads in both). One window, after
# T3 Code: your projects and their threads at the left, the chosen thread's conversation drawn by us (the
# same for every agent: agentchat.py), a box to write to it at the bottom, and the agents' questions as cards
# to answer. Two looks: the Terminal style (square, 1px lines) and Modern (T3 Code's).
#
# The agents run as they always have (their own interactive programs in tmux -L agents): agentmuxd
# (agentmux/daemon.py) reads what they write (transcripts, opencode's database) and types in what you send,
# so to their makers it is you using their own program (MANUAL "Rules agentmux keeps"). Codex threads started
# here run on Codex's own app-server instead. "Terminal" is the thread's real screen, for what only it has
# (/login, its pickers); the project's terminals are a panel at the window's foot.
#
#   Ctrl+K  search threads   Ctrl+F  in the conversation (agentfind.py)     Ctrl+N  new thread     Enter  send (Shift+Enter: a new line)
#   Alt+Up / Down  previous / next thread     Ctrl+T  the thread's real screen     Ctrl+`  the project's terminals     Ctrl+E  its files
#   Ctrl+G  its changes     Ctrl+I  its details     Esc  stop the agent (in the composer)     Ctrl+V  pastes an image too
#   Ctrl+O  open a project     in the composer: /  the agent's commands     @  the project's files
#   Accounts and Settings (the sidebar's foot) are pages of this window: Back or Esc returns
#
# It follows the desktop's look: a colour theme or style switched (Super + Shift + T) starts it again in
# place, on the thread it showed and with what you had written (look_changed).
import atexit, json, math, os, re, socket, subprocess, sys, threading, time, traceback
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "agentmux"))
THEMES = os.path.realpath(os.path.expanduser("~/.config/themes"))   # the desktop's: the live checkout's


def desktop_look():
    """A sandbox (AGENTMUX_NS) runs from another checkout, with a theme and style of its own: it takes the
    desktop's instead, unless told which (DOTFILES_THEME / DOTFILES_STYLE)."""
    for var, path in (("DOTFILES_THEME", "active"), ("DOTFILES_STYLE", "styles/active")):
        try:
            os.environ.setdefault(var, open(os.path.join(THEMES, path)).read().strip())
        except OSError:
            pass


if os.environ.get("AGENTMUX_NS"):   # before gtkkit: it reads the look once
    desktop_look()

import gi
gi.require_version("Vte", "3.91")
from gi.repository import Graphene, Vte

from gtkkit import Gdk, Gio, GLib, Gtk, Pango, View, box, button, label, recolor, run, scrolled, themelib
import agentaside
import agentbg
import effort as modes
import agentbrowse
import agentchat
import chat
import agentcard
import agentcomplete
import agentfind
import agentlogos
import agentpickgui
import agentplan
import agentstats
import aside
import fileicons
import gtkkit
import client
import codepane
import hyprsock
import lib
import plans
import uiframe
import uikit

APP_ID = "agentmux.app"   # not sami.*: `theme` stops those and opens their workspace's app; this one follows by itself
QUIET = APP_ID.replace(".", "\\.")   # as a class rule matches it (wsgroups.lua openQuietly)
DRAFTS = os.path.join(os.path.dirname(lib.STATE), "app-drafts.json")   # what's written and not sent, for the next window: {whose: [text, when]}
DRAFT_DAYS = 30
RESUME = f"{lib.RUN}/app-resume.json"   # what the window showed, for the one that takes its place
MODERN = True   # one layout in every style
AGENTMUX = lib.BIN   # the live launcher, or a sandbox's (lib.NS)
STATE_GLYPH = {"needs": ("\uf071", "red"), "error": ("\uf00d", "red"), "working": ("\uf110", "green"),
               "done": ("\uf00c", "accent"), "limit": ("\uf017", "amber"), "idle": ("\uf111", "dim"), "asleep": ("\uf186", "dim"), "shell": ("\uf120", "dim")}
def unsaid(items):
    """What Claude Code tells itself after compacting isn't your message: an agentmuxd from before 2026-12-26 (it runs on
    as this window reloads) still sends it as one. As a thought without words it isn't shown."""
    for i in items:
        if i["kind"] == "user" and i.get("text", "").startswith("This session is being continued from a previous conversation"):
            i.update(kind="thinking", text="")


STARTS = 8   # s: within these an agent begins on what you wrote


MODES = {   # each agent's own (effort.MODES): its name for it, an icon, what it means
    "claude": {"auto": ("Auto", "\uf0e7", "Works by itself, a safety check stops what's risky"),
               "manual": ("Manual", "\U000f0498", "Asks before each edit and command"),
               "acceptEdits": ("Accept edits", "\uf044", "Edits files by itself, asks before most commands"),
               "plan": ("Plan", "\uf15c", "Only plans, and changes nothing before you start it"),
               "bypassPermissions": ("Bypass permissions", "\uf071", "Never asks")},
    "agy": {"auto": ("Auto", "\uf0e7", "Edits files and runs safe commands by itself"),
            "plan": ("Plan", "\uf15c", "Only looks around and plans"),
            "default": ("Default", "\U000f0498", "Its own way, none of the others is on"),
            "accept-edits": ("Accept edits", "\uf044", "Edits files by itself")},
    "opencode": {"build": ("Build", "\uf0e7", "Its agent that does the work"),
                 "plan": ("Plan", "\uf15c", "Its agent that plans")},
    "codex": {"default": ("Default", "\uf0e7", "Does what you ask"),
              "plan": ("Plan", "\uf15c", "Makes a plan with you first")}}


def mode_words(harness, mode):
    return MODES.get(harness, {}).get(mode) or ((mode.capitalize(), "\uf0e7", "") if mode else ("Mode", "\U000f0498", "Not known while it asks you something"))


FILTERS = [("all", "All threads"), ("running", "Running"), ("needs", "Needs you"), ("working", "Working"), ("done", "Done"),
           ("idle", "Idle"), ("asleep", "Asleep"), ("pinned", "Pinned"), ("subthreads", "Subthreads"), ("worktree", "In a worktree"),
           ("archived", "Archived")]
FILTER_GLYPH = {"all": "\uf03a", "running": "\uf04b", "needs": "\uf071", "working": "\uf110", "done": "\uf058", "idle": "\uf111", "asleep": "\uf186",
                "pinned": "\uf08d", "subthreads": "\U000f0318", "worktree": "\ue725", "archived": "\uf187"}
FILTER_TIP = {"asleep": "Not started since the restart: opening one, or writing to it, starts its agent", "running": "In the middle of a turn: working, or waiting for your answer", "needs": "It asks you something, or has a plan to review",
              "done": "Finished, and you haven\u2019t looked yet", "subthreads": "Started by another thread, to do a part of its work",
              "worktree": "With a folder and a branch of its own", "archived": "Threads and projects you put away. They go on all the same"}
SORT_GLYPH = {"manual": "\U000f01dd", "recent": "\uf017", "state": "\uf058", "name": "\uf031"}
SORTS = [("manual", "Your order"), ("recent", "Newest first"), ("state", "By state"), ("name", "By name")]
BRANCHES = 8   # listed at once under a new thread's box, beside the one it's on
STATE_RANK = {"needs": 0, "error": 1, "working": 2, "done": 3, "limit": 4, "idle": 5, "asleep": 6, "shell": 7}
STEPS = "tool", "thinking"   # what gathers in a Steps line
FOLD_MS = 260  # a project folding in the list
HEAD = 36   # px: the row at the top of the thread, a page, the terminals and the files column
ROW_GAP, HEAD_GAP = (3, 11) if MODERN else (1, 8)   # px under a card, and under an open project's threads
BOX_HIGH, BOX_LEAVES, BOX_MS = 280, 72, 220   # px the box to write in grows to with its words; px of the chat it leaves, expanded; ms
SIDE = 332     # the threads list
HOME_TITLE = 90   # px of a new thread's page its title and the space over it take: the card stays above them
CLOSED_FEW, CLOSED_HIGH = 4, 260   # closed threads a new thread's page lists; px of all of them, then they scroll
CHAT_LEAST = 600   # px a new thread's page keeps beside the card
TERMS_SHARE, TERMS_LEAST = .6, 180   # beside the terminals: the chat's part of the width, their own narrowest
PLAN_SHARE, PLAN_LEAST = .47, 380   # and beside a plan (Modern: its page is narrower by its edges)
CODE_SHARE = .42   # and beside the files (codepane.LEAST)
GRIP = 12      # px to hold on the line between the two
ROWS, KEPT = 260, 160   # following a thread, its oldest rows go past ROWS, down to KEPT ("Show earlier" has them)
HURRY = .1     # s: the same on the way to a match far up (Ctrl+F): what counts is getting there
ROOMS, LEFT = 5, 60   # chats left that stay made, hidden (gone back to, one is there at once), and the rows each keeps: 2 MB
SLICE = .006   # s: older messages are made this long at a time, between two frames
COLUMN = 832 if MODERN else 760   # the chat's widest: T3 Code's 736 and the margins: long lines stay readable
STATE_WORD = {"needs": "needs you", "error": "error", "working": "working", "done": "done", "limit": "waits for its usage limit to reset", "idle": "idle",
              "asleep": "asleep: opening it starts it", "shell": "exited"}

CSS = """
.am-side { border-right: 1px solid alpha(#3b4261, .7); padding-right: 10px; }
.am-side-top { padding: 2px 0 2px 6px; }
.am-brand { font-weight: bold; color: #c0caf5; }
.am-project { color: #c0caf5; font-weight: bold; }
.am-caret { color: alpha(#a9b1d6, .7); font-size: 10px; }
.am-count { color: alpha(#a9b1d6, .6); font-size: 12px; margin-right: 4px; }
.am-list row { padding-left: 4px; padding-right: 4px; }
.am-keys > contents { min-width: 310px; }
.am-keys-row { min-height: 28px; padding: 3px 11px; }
.am-keys-what { color: #a9b1d6; }
.am-key { color: #c0caf5; background: #292e42; font-size: 12px; padding: 1px 7px; }
.am-file { border: 1px solid #3b4261; padding: 6px 6px 6px 10px; } .am-file-name { color: #c0caf5; font-size: 13px; } .am-file-where { color: alpha(#a9b1d6, .6); font-size: 11px; }
button.am-file-off { min-width: 20px; min-height: 20px; padding: 0; color: #a9b1d6; }
.composer.dropping { border: 1px dashed #6b8fe0; }
button.am-shot { padding: 0; min-width: 0; min-height: 0; border: 1px solid #3b4261; background: none; }
button.am-shot:hover { border-color: #6b8fe0; }
button.am-shot-off { min-width: 20px; min-height: 20px; padding: 0; margin: 3px; background: #1a1b26; color: #c0caf5; border: none; font-size: 11px; }
button.am-shot-off:hover { background: #f7768e; color: #16161e; }
.am-shot-no { min-width: 18px; min-height: 18px; margin: 4px; background: #1a1b26; color: #c0caf5; font-size: 11px; font-weight: bold; }
.am-thread-title { color: #a9b1d6; }
row:selected .am-thread-title { color: #c0caf5; }
.am-thread-sub { color: #565f89; font-size: 12px; }
.am-head { padding: 6px 18px; border-bottom: 1px solid alpha(#3b4261, .7); }
.am-title { font-weight: bold; color: #c0caf5; }
.am-sub { color: alpha(#a9b1d6, .75); font-size: 12px; }
.chat { padding: 16px 24px 0 24px; }
.chat-row { margin-bottom: 10px; }
.chat-user { background: #292e42; border-left: 2px solid #6b8fe0; padding: 8px 12px; }
.chat-row-user { margin-left: 60px; }
.chat-row-user.editing { margin-left: 0; }
.chat-row-user > .chat-acts { min-width: 0; margin: 0; }
.chat-prompt { color: #565f89; font-size: 9pt; padding: 0 6px; min-height: 0; }
.chat-acts { min-width: 60px; margin-right: 6px; opacity: 0; transition: opacity 120ms; }
.chat-row-user:hover .chat-acts, .chat-answer:hover .chat-acts, .chat-acts:focus-within { opacity: 1; }
.chat-answer { margin-bottom: 8px; }
.chat-answer .chat-acts { margin: 2px 0 2px -5px; }
.chat-acts button { min-width: 24px; min-height: 24px; padding: 0; color: alpha(#a9b1d6, .7); }
.chat-acts button:hover { color: #c0caf5; }
/* one you're editing: the composer's box, as wide */
.chat-user.editing { background: #1a1b26; border: 1px solid #565f89; padding: 12px 10px 10px 12px; }
button.chat-edit-off { color: #a9b1d6; min-height: 30px; padding: 0 10px; }
button.chat-edit-off:hover { color: #c0caf5; }
button.am-send spinner { color: #16161e; }
textview.chat-edit, textview.chat-edit text { background: none; color: #c0caf5; }
.chat-edit-size { opacity: 0; }
.chat-edit-note { color: alpha(#a9b1d6, .7); font-size: 12px; }
/* an answer: lines apart, paragraphs further, a new subject the furthest; a list close to the sentence it belongs to */
.md { line-height: 1.28; }   /* of the font's own line */
.chat-answer .md { color: mix(#c0caf5, #16161e, .12); }
.md-p, .md-list, .md-quote, .md-block { margin-bottom: 12px; }
.md-lead { margin-bottom: 6px; }
.md-item { margin-bottom: 5px; }
.md-mark { color: #a9b1d6; }
.md-item:last-child { margin-bottom: 0; }
.md link { color: #6b8fe0; }
.chat-answer .md-heading { color: #c0caf5; font-weight: 600; margin-top: 12px; margin-bottom: 6px; }
.md-h1 { font-size: 125%; } .md-h2 { font-size: 115%; }
.md-quote { border-left: 2px solid #3b4261; padding-left: 12px; }
.chat-answer .md-quote .md { color: #a9b1d6; }
.md-rule { background: #3b4261; min-height: 1px; margin: 8px 0 20px 0; }
.md-frame, .md-code { background: #1a1b26; border: 1px solid alpha(#3b4261, .7); }
.md-code { padding: 8px 12px; }
.md-code .mono { line-height: 1.25; }
.md-cell { padding: 6px 12px; border-bottom: 1px solid alpha(#3b4261, .5); }
.md-cell.md-end { border-bottom: none; }
.md-cell.md-coded { padding-left: 15px; }
.chat-answer .md-th { color: #a9b1d6; font-weight: 600; }
.md-first { margin-top: 0; } .md-last { margin-bottom: 0; }
.mono { font-family: "JetBrainsMono Nerd Font"; font-size: 12px; color: #a9b1d6; }
.chat-error .mono { color: #f7768e; }
.chat-thought { color: #565f89; font-style: italic; }
.chat-tool { padding: 0; }
.chat-fold-head { min-height: 22px; margin-left: -8px; margin-right: -8px; padding: 3px 8px; }   /* its icon and arrow in line with the text above */
.chat-fold-head:hover { background: alpha(#292e42, .6); }
.chat-fold-head:hover .chat-steps-what, .chat-fold-head:hover .chat-tool-what { color: #c0caf5; }
.chat-tool-icon, .chat-tool-icon .icon { min-width: 16px; }
.chat-caret, .chat-tool-icon { color: #a9b1d6; }
.chat-tool-what { color: alpha(#a9b1d6, .7); }
.chat-tool-what.code, .chat-steps-what.code { font-family: "JetBrainsMono Nerd Font"; font-size: 12px; }
.chat-tool-status.running { color: #e0af68; }
.chat-tool-status.failed { color: #f7768e; }
.chat-fold-body { margin: 4px 0 4px 26px; }
.chat-said { color: #565f89; font-size: 12px; }
.chat-agent { margin-bottom: 6px; }
.chat-steps > .chat-fold-body { margin: 2px 0 6px 7px; padding-left: 19px; border-left: 1px solid alpha(#3b4261, .7); }   /* its steps hang on a line under its icon */
.chat-steps .chat-tool { margin-bottom: 0; }
.chat-steps-what { color: #a9b1d6; }
.chat-caret { min-width: 12px; transition: transform 200ms ease-out; }
.chat-caret.open { transform: rotate(90deg); }
.chat-steps > .chat-fold-head .chat-tool-what { transition: opacity 150ms; }
.chat-steps > .chat-fold-head .chat-tool-what.open { opacity: 0; }
.chat-row.chat-row-divider { margin-bottom: 22px; }   /* (as far from what follows as an answer ends over it) */
.chat-rule { min-height: 1px; background: alpha(#3b4261, .7); }
.chat-divider { color: #a9b1d6; font-size: 12px; }
.button-content > label:first-child { min-width: 16px; }
.chat-divider-error { color: #f7768e; }
.ask-card { background: #1a1b26; border: 1px solid #3b4261; border-bottom: none; padding: 0 0 6px 0; margin: 0 24px; }
.ask-icon { color: #e0af68; }
.ask-card { transition: opacity 160ms ease-out; } .ask-card.ask-gone { opacity: 0; } .ask-options > .ask-option { transition: opacity 120ms ease-out; }
.ask-options.ask-answering > .ask-option:not(.picked) { opacity: .4; } button.ask-option.picked, button.ask-option.picked:hover { background: #292e42; }
.ask-title { font-size: 14px; font-weight: bold; color: #c0caf5; }
.ask-bar.ask-wants { padding: 6px 6px 0 12px; min-height: 28px; } .ask-body.ask-given { padding: 4px 12px 4px 12px; } .ask-wants .ask-icon { margin-right: 4px; }
.ask-frame { border: 1px solid alpha(#3b4261, .7); } .ask-code { padding: 8px 10px; }
.ask-frame .md-block { margin: 0; }
.ask-frame-head { padding: 5px 10px; border-bottom: 1px solid alpha(#3b4261, .7); } .ask-file { color: #c0caf5; font-size: 12px; }
.ask-field { color: alpha(#a9b1d6, .7); font-size: 12px; } .ask-value { color: #a9b1d6; font-size: 12px; } .ask-frame .ask-fields { padding: 8px 10px; }
.ask-bar { padding: 4px 6px 0 6px; }
button.ask-top { padding: 0 6px; min-height: 26px; background: none; font-weight: normal; }
.ask-head, .ask-count { color: #a9b1d6; font-size: 12px; } .ask-head-more { color: alpha(#a9b1d6, .7); font-size: 12px; }
button.ask-option.at { background: #292e42; } .ask-step:disabled { opacity: .35; }
.ask-caret { color: #a9b1d6; } .ask-question.folded .ask-caret { transform: rotate(180deg); } .ask-question.folded { padding-bottom: 4px; }
button.ask-screen { min-width: 24px; min-height: 24px; padding: 0; color: #a9b1d6; }
.ask-body { padding: 2px 6px 4px 6px; } .ask-asked { color: #c0caf5; padding: 0 6px 6px 6px; }
button.ask-option { padding: 6px; font-weight: normal; background: none; }
button.ask-option:hover { background: #292e42; }
.ask-option-label { color: #a9b1d6; } .ask-option:hover .ask-option-label, .ask-option.on .ask-option-label { color: #c0caf5; }
.ask-radio, .ask-check { min-width: 12px; min-height: 12px; margin-top: 3px; border: 1px solid #737aa2; }
.ask-option.on .ask-radio { background: #1a1b26; border: 4px solid #6b8fe0; min-width: 6px; min-height: 6px; } .ask-option.on .ask-check { background: #6b8fe0; border-color: #6b8fe0; }
.ask-option-sub { color: alpha(#a9b1d6, .7); font-size: 12px; }
.ask-change { color: alpha(#a9b1d6, .6); margin-top: 2px; }
button.ask-write .ask-option-label { color: alpha(#a9b1d6, .7); } button.ask-write.on .ask-option-label { color: #c0caf5; } button.ask-write.penning { background: #292e42; }
.ask-option .ask-key { background: alpha(#3b4261, .6); padding: 1px 5px; font-size: 11px; }
.ask-tick { color: #1a1b26; font-size: 9px; min-width: 12px; opacity: 0; } .ask-option.on .ask-tick { opacity: 1; }
/* a plan's review: agentplan.py */
.ask-plan .ask-icon, .plan-icon { color: #6b8fe0; } .plan-top { padding: 12px 8px 4px 12px; }
.plan-tile { min-width: 34px; min-height: 34px; background: alpha(#6b8fe0, .14); } .plan-tile .ask-icon { margin: 0; }
.plan-tile.ask-limit-tile { background: alpha(#e0af68, .14); } .ask-limit-tile .ask-icon { color: #e0af68; } .ask-limit-row { padding: 10px 12px 8px 12px; }
.plan-about { color: #a9b1d6; font-size: 13px; } .ask-foot.plan-card-foot { padding: 6px 12px 6px 12px; }
.plan-head { padding: 0 8px 0 14px; } .plan-bar { padding: 8px 14px; border-bottom: 1px solid alpha(#3b4261, .7); }
.plan-page { padding: 14px 10px 24px 10px; }
.plan-part { padding: 4px 6px 4px 10px; border-left: 2px solid transparent; }
.plan-text .md-p, .plan-text .md-list, .plan-text .md-block { margin-bottom: 0; } .plan-text .md-heading { margin: 6px 0 0 0; }
.plan-part.commented { border-left-color: #6b8fe0; background: alpha(#6b8fe0, .06); }
.plan-new { border-left-color: #9ece6a; background: alpha(#9ece6a, .07); } .plan-gone { border-left-color: #f7768e; background: alpha(#f7768e, .07); }
.plan-gone .plan-text { opacity: .65; }
.plan-sign { min-width: 12px; color: #9ece6a; } .plan-gone .plan-sign { color: #f7768e; }
button.plan-say { opacity: 0; min-width: 26px; min-height: 24px; padding: 0; color: #a9b1d6; }
.plan-part:hover button.plan-say, button.plan-say:focus-visible { opacity: 1; } button.plan-say:hover { background: #292e42; color: #c0caf5; }
.plan-out .plan-text { opacity: .45; } .plan-mine { margin: 2px 0 0 0; } .plan-part.plan-fresh { border-left-color: #9ece6a; }
.am-info-plans { padding: 0 0 2px 0; } button.am-info-plan.on { background: #292e42; } button.am-info-versions { color: #a9b1d6; min-width: 24px; padding: 0; font-size: 12px; }
button.am-info-versions.on { color: #c0caf5; background: #292e42; } .plan-changes { color: #a9b1d6; }
.plan-marks { padding: 4px 8px 4px 14px; border-top: 1px solid alpha(#3b4261, .7); }
.plan-part.plan-edited { border-left-color: #e0af68; }
.plan-comment { margin: 6px 0 4px 0; padding: 6px 6px 6px 10px; background: #292e42; } .plan-comment-text { color: #c0caf5; }
button.plan-do { min-width: 24px; min-height: 22px; padding: 0; color: #a9b1d6; }
.plan-writing { margin: 6px 0 6px 0; }
.plan-asked { margin: 0 0 14px 0; padding: 10px 12px; border: 1px solid alpha(#3b4261, .7); }
.plan-asked-head { color: #a9b1d6; font-size: 12px; font-weight: bold; } .plan-asked-part { color: alpha(#a9b1d6, .7); font-size: 12px; margin-top: 4px; }
.plan-asked-text { color: #c0caf5; }
button.plan-more { color: #a9b1d6; font-size: 12px; font-weight: normal; margin: 4px 0; }
.plan-foot { padding: 10px 14px 12px 14px; border-top: 1px solid alpha(#3b4261, .7); } .plan-says { color: #a9b1d6; font-size: 12px; }
.plan-start-row button.plan-start:not(:last-child) { margin-right: 1px; } button.plan-how { min-width: 26px; padding: 0; }
.plan-state { color: #a9b1d6; font-size: 12px; } .plan-approved { color: #9ece6a; } .plan-waiting { color: #6b8fe0; }
.chat-browse, .chat-note { border: 1px solid alpha(#3b4261, .7); background: #1a1b26; }
.chat-row.chat-browse, .chat-row.chat-note-row { margin-bottom: 14px; }
.chat-browse-head { padding: 10px 12px; }
.chat-browse-head:hover { background: #292e42; }
.chat-browse-who, .chat-browse-count, .chat-note-kind { color: #a9b1d6; font-size: 12px; }
.chat-browse-page { color: #c0caf5; }
button.chat-browse-at { padding: 0; min-height: 0; border: none; background: none; font-weight: normal; }
button.chat-browse-at label { color: #737aa2; font-size: 12px; } button.chat-browse-at:hover label { color: #6b8fe0; }
.chat-browse-what { color: #a9b1d6; } .chat-browse-what.failed { color: #f7768e; }
.chat-browse-body { padding: 6px 12px 10px 12px; border-top: 1px solid alpha(#3b4261, .7); }
.chat-browse .chat-fold-head { margin-left: 0; margin-right: 0; padding-left: 0; }
.chat-browse-call { margin-bottom: 2px; } .chat-browse .chat-row { margin-bottom: 0; }
.chat-browse-line { padding: 3px 0; min-height: 22px; } .chat-browse .skipped { opacity: .5; }
.chat-browse-shots { margin: 4px 0 8px 26px; }
.chat-note { padding: 10px 12px; } .chat-note-text { color: #a9b1d6; }
button.chat-plan { padding: 8px 12px; border: 1px solid alpha(#3b4261, .7); background: #1a1b26; font-weight: normal; }
button.chat-plan:hover { background: #292e42; } .chat-plan-kind { color: #a9b1d6; font-size: 12px; } .chat-plan-name { color: #c0caf5; }
.ask-preview { margin: 0 6px 6px 28px; } .ask-foot { padding: 4px 12px 4px 12px; } .ask-screen-options { padding: 2px 6px 6px 6px; } .ask-screen-options > .ask-long { padding: 0 6px 4px 6px; } .ask-screen-options > .ask-foot { padding: 4px 6px 4px 6px; }
.ask-resume { padding: 4px 6px 0 6px; } .ask-resume-day { color: #565f89; font-size: 12px; padding: 8px 8px 3px 8px; }
.ask-resume-open { color: #9ece6a; font-size: 12px; }
.composer { margin: 0 24px 0 24px; border: 1px solid #3b4261; background: #1a1b26; padding: 12px 10px 10px 12px; }
.composer textview { min-height: 44px; }
.composer.focused { border-color: #565f89; }
.am-field, .composer .am-shots { margin-right: 30px; }   /* (the expand button's place) */
button.am-expand { margin: 7px 31px 0 0; }
.am-style-B { font-weight: bold; } .am-style-I { font-style: italic; }
.composer textview, .composer textview text { background: transparent; color: #c0caf5; }
.composer-hint { color: alpha(#a9b1d6, .5); font-size: 12px; }
.am-home-title { font-size: 20px; font-weight: bold; color: #c0caf5; }
.am-badge { color: #f7768e; font-weight: bold; }
.am-terms-line { min-width: 1px; margin-top: 10px; background: alpha(#3b4261, .7); }   /* as the list's, at the other side */
paned.am-body > separator { background: none; border: none; box-shadow: none; min-width: 1px; }
.am-head.beside { margin-right: 10px; }
.am-grip { background: none; }   /* over the line: held, or under the pointer, it lights up */
.am-grip:hover, .am-grip.held { background: linear-gradient(to right, transparent 5px, #6b8fe0 5px, #6b8fe0 7px, transparent 7px); }
/* the font's icons in their real widths: in the other one they hang out of their cell, off centre */
.icon-only > label, .button-content > label:first-child, .am-state, .am-pin, .am-menu-item label.icon, .am-pick label.icon {
    font-family: "JetBrainsMono Nerd Font Propo"; }
.am-page .setting-sub, .am-page .dim { color: alpha(#a9b1d6, .8); }
.am-page-head { padding-left: 25px; }   /* the arrow over the list's icons, the title over its names */
.am-page-name { font-size: 12pt; margin-left: 3px; }
button.am-back { min-width: 28px; min-height: 28px; padding: 0; color: #a9b1d6; }
button.am-back:hover { background: #292e42; color: #c0caf5; }
.am-page .settings-side { padding: 0; margin: 18px 0 18px 18px; }   /* as the agents in Accounts */
.am-page .settings-side list > row { margin-bottom: 4px; padding: 8px 14px; }
vte-terminal { padding: 4px 10px; }
.am-terms-strip { margin-left: 10px; padding: 0 10px 0 0; border-bottom: 1px solid alpha(#3b4261, 0.7); }
button.am-terms-tab { padding: 2px 8px; color: alpha(#a9b1d6, .75); border-bottom: 1px solid transparent; }
button.am-terms-tab.active { color: #c0caf5; border-bottom-color: #6b8fe0; }
.am-tab button.am-tab-off { opacity: 0; transition: opacity 120ms; }
.am-tab.active button.am-tab-off, .am-tab:hover button.am-tab-off, .am-tab button.am-tab-off:focus-visible { opacity: 1; }
.am-pct { color: #c0caf5; } .am-pct.warn { color: #e0af68; } .am-pct.high { color: #f7768e; }
.am-meter-name { color: alpha(#a9b1d6, .75); }
.am-strip .am-meter label, .am-wrong { font-size: 12px; }
.am-wrong { color: #f7768e; margin: 0 6px; }
.am-ring { color: #6b8fe0; } .am-ring.warn { color: #e0af68; } .am-ring.high { color: #f7768e; }
.am-queue { margin: 0 24px 6px; }
.am-queue-row { padding: 6px 10px; border: 1px dashed #565f89; margin-left: 60px; }
.am-queue-glyph { color: #565f89; font-size: 12px; }
.am-queue-text { color: #a9b1d6; }
button.am-queue-now { min-height: 20px; padding: 0 6px; font-size: 12px; font-weight: normal; color: #a9b1d6; }
button.am-queue-now .icon { color: inherit; font-size: 12px; -gtk-icon-size: 14px; margin-right: -3px; }
button.am-queue-now:hover { color: #c0caf5; background: #292e42; }
button.am-queue-now.am-queue-off:hover { color: #f7768e; background: alpha(#f7768e, .12); }
.am-closed { margin: 18px 24px 0 24px; }
.am-closed-top { padding: 0 8px; min-height: 26px; } .am-closed-head { color: alpha(#a9b1d6, .7); font-size: 12px; }
button.am-closed-more { min-height: 22px; padding: 0 6px; margin-right: -6px; font-size: 12px; font-weight: normal; color: #a9b1d6; }
button.am-closed-row { min-height: 28px; padding: 0 8px; font-weight: normal; background: none; }
button.am-closed-row:hover { background: #292e42; }
.am-closed-row .am-logo { opacity: .75; } .am-closed-title { color: #a9b1d6; } .am-closed-row:hover .am-closed-title { color: #c0caf5; }
.am-closed-age { color: alpha(#a9b1d6, .7); font-size: 12px; } .am-closed-again { color: #c0caf5; font-size: 12px; opacity: 0; }
.am-closed-row:hover .am-closed-again, .am-closed-row:focus-visible .am-closed-again { opacity: 1; }
.am-closed-row:hover .am-closed-age, .am-closed-row:focus-visible .am-closed-age { opacity: 0; }
.am-list.moving row:hover button.am-more:not(.am-add) { opacity: 0; }   /* a row is being dragged: the ones it passes stay as they are */
.am-list.moving row:hover .am-thread-age, .am-list.moving row:hover .am-count { opacity: 1; }
.am-bg { margin: 0 24px 8px 24px; border: 1px solid #3b4261; background: #1a1b26; padding: 3px; }
.am-aside { margin: 0 24px 8px 24px; border: 1px solid #3b4261; background: #1a1b26; }
.am-aside-head { padding: 5px 6px 5px 12px; } .am-aside-icon, .am-aside-icon .icon, .am-aside-about, .am-aside-wait { color: #a9b1d6; } .am-aside-title { color: #c0caf5; font-weight: bold; }
.am-aside-about, .am-aside-wait { font-size: 12px; } button.am-aside-more { min-height: 22px; padding: 0 7px; font-size: 12px; font-weight: normal; color: #6b8fe0; }
button.am-aside-act { min-height: 22px; min-width: 22px; padding: 0 3px; } .am-aside-list { padding: 0 14px 10px 14px; }
.am-aside-row + .am-aside-row { border-top: 1px solid alpha(#3b4261, .7); padding-top: 9px; margin-top: 9px; } .am-aside-why { color: #e0af68; }
.am-bg-head { min-height: 28px; padding: 2px 9px; } .am-bg-head:hover { background: alpha(#292e42, .6); }
.am-bg-icon, .am-bg-icon .icon, .am-bg-last, .am-bg-time { color: #a9b1d6; } .am-bg-name { color: #c0caf5; }
.am-bg-name.code { font-family: "JetBrainsMono Nerd Font"; font-size: 12px; }
.am-bg-last, .am-bg-time { font-size: 12px; font-feature-settings: "tnum"; }
button.am-bg-link, button.am-bg-stop { min-height: 22px; padding: 0 7px; font-size: 12px; font-weight: normal; } button.am-bg-link { color: #6b8fe0; }
button.am-bg-stop:not(.armed) { background: alpha(#292e42, .7); } button.am-bg-stop:not(.armed):hover { background: #292e42; }
.am-bg-body { padding: 4px 10px 8px 35px; } .am-bg-command { color: #c0caf5; font-size: 12px; } .am-bg-out { color: #a9b1d6; font-size: 12px; }
.am-working { padding: 4px 24px 8px; }
.am-working-text { color: #c0caf5; } .am-working-at { color: alpha(#a9b1d6, .75); }
.am-turning { color: #6b8fe0; }
.am-thread-age { color: alpha(#a9b1d6, .6); font-size: 12px; }
.am-said-needs { color: #f7768e; } .am-said-error { color: #f7768e; }
.am-said-working { color: #9ece6a; } .am-said-done { color: #6b8fe0; } .am-said-asleep .icon { color: alpha(#a9b1d6, .6); }
.am-side-foot { border-top: 1px solid alpha(#3b4261, 0.7); padding: 6px 0 8px; }
button.am-foot { color: #a9b1d6; padding: 4px 8px; font-size: 15px; }
button.am-pick { min-height: 0; min-width: 0; padding: 4px 8px; color: #a9b1d6; font-weight: normal; }
button.am-pick:hover, button.am-crumb-btn:hover { background: #292e42; color: #c0caf5; }
.am-pick-caret { color: alpha(#a9b1d6, .7); font-size: 9px; }
.am-strip { margin: 0 24px 12px 24px; padding: 4px 2px 0 2px; min-height: 26px; }
.am-strip button.am-pick, .am-strip .am-sub { font-size: 12px; }
.am-strip > .am-sub, .am-strip > box > .am-sub { margin: 0 6px; }
button.am-send { min-width: 30px; min-height: 30px; padding: 0; }
button.am-send:disabled { background: #292e42; color: alpha(#a9b1d6, .5); }
button.am-stop { background: #f7768e; color: #16161e; }
.am-crumb { color: #a9b1d6; font-weight: normal; }
button.am-crumb-btn { padding: 4px 6px; min-height: 0; margin-left: -6px; }
.am-slash { color: alpha(#a9b1d6, .5); margin: 0 6px 0 2px; }
button.am-home-btn { padding: 0; min-height: 0; background: none; border-bottom: 1px dashed #565f89; }
.am-home-project { color: #6b8fe0; }
.am-home { padding: 0 24px 22px 24px; }
.am-blank { margin: 24px 48px; }
levelbar.am-ctx block.filled { background: #6b8fe0; }
levelbar.am-ctx.warn block.filled { background: #e0af68; } levelbar.am-ctx.high block.filled { background: #f7768e; }
levelbar.am-ctx block.empty { background: #292e42; }
levelbar.am-ctx trough { min-height: 4px; padding: 0; border: none; }
.am-complete { padding: 2px; background: #1a1b26; border: 1px solid alpha(#3b4261, 0.7); border-radius: 0; }
.am-complete list { background: none; margin: 0; padding: 0; }
.am-complete row { padding: 3px 8px; }
.am-complete-name { color: #c0caf5; font-family: "JetBrainsMono Nerd Font"; }
.am-complete row:hover:not(:selected) { background: none; }
.am-complete-what { color: #a9b1d6; font-size: 12px; } .am-complete-whose { color: #565f89; font-size: 11px; margin-right: 10px; } .am-complete-icon { color: #565f89; }
.am-complete-head { color: #565f89; font-size: 11px; padding: 8px 8px 3px 8px; }
.am-complete-keys { color: #565f89; font-size: 11px; padding: 5px 8px 4px 8px; border-top: 1px solid alpha(#3b4261, .7); }
button.am-mode:disabled { opacity: .6; filter: none; }
button.am-mode.plan, button.am-mode.plan > box .icon { color: #6b8fe0; } popover.am-modes > contents { min-width: 330px; } .am-modes .am-model .icon { color: #a9b1d6; }
button.am-kids { color: #565f89; font-size: 12px; padding: 0 4px; min-height: 18px; min-width: 0; }
button.am-kids:hover { color: #c0caf5; } button.am-kids.on { color: #6b8fe0; }
.am-kids-caret { min-width: 12px; } button.am-kids.open .am-kids-caret { transform: rotate(90deg); }
.am-note { color: #e0af68; font-size: 12px; }
popover.am-shared > contents { min-width: 320px; } .am-shared-title { color: #c0caf5; font-weight: bold; } .am-shared-go { color: #565f89; }
.am-shared-thread:hover .am-shared-go { color: #c0caf5; }
.am-shares { color: #565f89; font-size: 12px; } .am-card .am-shares .am-shares-icon { color: #e0af68; }
button.am-more { min-height: 22px; min-width: 22px; padding: 0; }
.am-list button.am-more:hover { background: alpha(#3b4261, .8); }
.am-tick { color: #6b8fe0; }
.am-models-top { padding: 4px 8px 6px 8px; }
.am-models-head { color: #c0caf5; font-weight: bold; }
button.am-model.chosen { background: #292e42; }
.am-model-name { color: #c0caf5; }
.am-model-says { color: alpha(#a9b1d6, .75); font-size: 12px; }
.am-family { min-width: 30px; min-height: 30px; }
.am-family.small { min-width: 22px; min-height: 20px; margin: 0 4px; }
.am-gauge { color: #6b8fe0; }
.am-accounts .am-meter label { font-size: 12px; }
popover.am-accounts > contents { min-width: 420px; } button.am-account:disabled { opacity: .7; filter: none; } .am-resets { color: alpha(#a9b1d6, .6); margin-left: 6px; } button.am-account { padding: 6px 8px; } .am-accounts button { font-weight: normal; } .am-limits { margin-left: 24px; }
.am-account-icon { color: #a9b1d6; } .am-today levelbar.am-ctx block.filled { opacity: .55; } .am-accounts .am-models-head { font-size: 12px; font-weight: normal; color: alpha(#a9b1d6, .75); }
.am-account .am-meter.none .am-pct { color: alpha(#a9b1d6, .75); } .am-account.out .am-model-name { color: alpha(#a9b1d6, .75); }
button.am-model.chosen levelbar.am-ctx block.empty { background: #3b4261; }
.am-models-note { color: alpha(#a9b1d6, .6); font-size: 11px; padding: 6px 8px 2px 8px; }
.am-list button.am-more { opacity: 0; }   /* a row's ⋯: in place of its age while you point at it */
.am-list row:hover button.am-more, .am-list button.am-more:focus-visible { opacity: 1; }
.am-list row:hover .am-thread-age, .am-list row:hover .am-count { opacity: 0; }
.am-list button.am-add { opacity: .55; }
.am-state { font-size: 12px; }
.am-new { color: #c0caf5; font-weight: bold; }
button.am-needs { color: #f7768e; font-weight: bold; font-size: 12px; padding: 0 8px; min-height: 24px; }
button.am-works { color: #9ece6a; } button.am-dones { color: #6b8fe0; }
.am-list .icon.am-draft { color: #e0af68; }
button.am-view.on { color: #6b8fe0; }
button.am-chip { color: #6b8fe0; background: alpha(#6b8fe0, .15); padding: 1px 10px; min-height: 22px; font-size: 12px; }
.am-menu-head { color: #565f89; font-size: 12px; padding: 8px 10px 2px 10px; }
.am-nothing { color: alpha(#a9b1d6, .6); padding: 16px 10px; }
.am-placeholder { color: alpha(#a9b1d6, .6); margin: 2px 0 0 4px; }   /* where the words start, clear of the caret */
.am-head button.am-tool { min-width: 26px; min-height: 26px; padding: 2px; color: #a9b1d6; font-size: 15px; }
.am-head button.am-tool:hover { background: #292e42; color: #c0caf5; }
.am-head button.on, .am-head button.am-tool.on { background: #292e42; color: #6b8fe0; }
.am-find-bar { padding: 4px 4px 4px 12px; margin-top: 8px; background: #16161e; border: 1px solid #3b4261; }
.am-find-bar entry { background: none; border: none; box-shadow: none; outline: none; min-height: 26px; }
.am-find-count { color: #a9b1d6; font-size: 12px; margin: 0 4px; }
button.am-latest { min-height: 22px; padding: 0 10px; margin-bottom: 8px; background: #292e42; border: 1px solid #3b4261; color: #c0caf5; font-size: 12px; }
button.am-latest:hover { border-color: #565f89; }
.chat-rail { color: #c0caf5; }
button.chat-rail-step { min-width: 18px; min-height: 18px; padding: 0; margin: 0; opacity: 0; }
button.chat-rail-step:hover, button.chat-rail-step:focus-visible { opacity: 1; }
.chat-peek { padding: 10px 12px; background: #292e42; border: 1px solid #3b4261; opacity: 0; transition: opacity 120ms; }
.chat-peek.on { opacity: 1; }
.chat-peek-asked { color: #c0caf5; font-weight: bold; } .chat-peek-said { color: #a9b1d6; line-height: 1.15; }
.chat-steps-state { font-size: 12px; color: #e0af68; } .chat-steps-state.failed { color: #f7768e; }
.ask-key { color: alpha(#a9b1d6, .6); font-size: 12px; font-weight: normal; }
button.primary .ask-key { color: inherit; opacity: .7; }
.ask-why { color: alpha(#a9b1d6, .75); } .ask-long { color: #e0af68; font-size: 12px; }
/* what an agent drew (agentdraw.py) */
.md-code .mono-drawn { line-height: 1; }
button.am-drawn { padding: 14px; background: #16161e; border: 1px solid alpha(#3b4261, .7); }
button.am-drawn:hover { background: #16161e; border-color: #565f89; } button.am-drawn-ui { padding: 0; }
.am-draw-note { color: #565f89; font-size: 12px; margin: 4px 0 10px; } .am-draw-back { margin: 2px 0 10px; }
overlay:hover > .am-draw-acts button.am-copy { opacity: 1; }
button.am-copy { opacity: 0; min-height: 22px; min-width: 22px; padding: 0 4px; margin: 4px; background: #292e42; }
.md-code:hover button.am-copy, overlay:hover > button.am-copy, button.am-copy:focus-visible { opacity: 1; }
button.am-menu-item { padding: 4px 10px; } button.am-menu-item.chosen { background: #292e42; }
/* a thread's card in the list: its project, its title, its branch or account */
.am-list > row.am-card-row { padding: 0; margin: 0; border: 1px solid transparent; }
.am-list > row.am-card-row:selected { border-color: #3b4261; }
.am-list.moving > row.lifted, .am-list.moving > row.lifted:selected, .am-list.moving > row.lifted.holds { background: none; border-color: transparent; }   /* in your hand the card is the one box */
.am-list > row.am-space-row { padding: 0; margin: 0; border: none; min-height: 0; background: none; }
.am-card { padding: 7px 8px 8px 8px; }
.am-card-top { min-height: 20px; }
.am-card-project { color: #a9b1d6; font-size: 12px; }
.am-card .am-thread-title { min-height: 24px; }
.am-card .am-thread-title.am-new { color: #c0caf5; font-weight: bold; }
.am-card-foot { min-height: 16px; } .am-card-foot .am-logo { opacity: .6; }
label.am-card-icon { margin-right: 4px; }
.am-list > row.am-under-row, .am-list > row.am-under-row:hover, .am-list > row.am-under-row:selected { margin: 0; background: none; border-color: transparent; }
row.am-under-row:hover .am-card { background: alpha(#292e42, .5); } row.am-under-row:selected .am-card { background: #292e42; }
.am-list.moving > row.am-under-row.lifted .am-card { background: none; }
.am-card-icon, .am-card-foot .am-thread-sub { color: alpha(#a9b1d6, .7); }
.am-said { font-size: 12px; } .am-said-allow, .am-said-limit { color: #e0af68; }
.am-list row:hover .am-said { opacity: 0; } .am-list.moving row:hover .am-said { opacity: 1; }
.mark.am-mark.small { min-width: 16px; min-height: 16px; font-size: 8px; padding: 0; }
.am-list > row.am-project-row { padding: 0 8px; margin: 0; }
.am-list > row.am-head-row { padding: 0 8px 0 6px; margin: 0; min-height: 30px; }   /* (the space under its threads: space()) a project: a quiet line, its threads set in under its name */
.am-head-count { color: alpha(#a9b1d6, .6); font-size: 12px; }
.am-head-row .am-kids-caret { transition: none; color: alpha(#a9b1d6, .6); } .am-head-row.open .am-kids-caret { transform: rotate(90deg); }
.am-list > row.am-fold-row { margin-top: 4px; } .am-head-row .am-fold-mark { color: alpha(#a9b1d6, .7); }   /* what's put away, at the list's end */
.am-list > row.am-head-row.holds, .am-list > row.am-fold-row.holds { background: #292e42; }
.am-list > row.am-head-row.am-put { min-height: 0; margin-left: 18px; }   /* an archived project: under their heading */ .am-put box.am-head-line { min-height: 30px; }
.am-list > row.am-card-row.am-headed { margin: 0 0 0 22px; }
.am-list > row.am-card-row.am-in-put, .am-list > row.am-card-row.am-in-put:hover, .am-list > row.am-card-row.am-in-put:selected { margin-left: 40px; }
.am-headed .am-card, .am-under .am-card { padding: 0 7px; } .am-line { min-height: 28px; } .am-line .am-logo { opacity: .75; }
.am-line-more { margin: -3px 0 6px 25px; }
.am-line button.am-kids { background: none; padding: 0 2px 0 5px; font-weight: normal; margin: 0 -6px 0 0; color: alpha(#a9b1d6, .8); }
.am-line button.am-kids:hover { background: #3b4261; }
.am-line .am-thread-title { color: #a9b1d6; } .am-is-working .am-thread-title, row:selected .am-line .am-thread-title { color: #c0caf5; }
.am-under .am-line { min-height: 25px; } .am-under .am-thread-title { min-height: 20px; }
.am-list > row.am-under-row.am-headed, .am-list > row.am-under-row.am-headed:hover, .am-list > row.am-under-row.am-headed:selected { margin: 0 0 0 22px; border: none; }   /* (no border: the line down has no breaks) */
.am-under .am-elbow { min-height: 12px; }
.am-head-said { font-size: 12px; } .am-head-row:hover .am-head-said { opacity: 0; }
.am-branch-line { margin-left: 15px; min-width: 12px; opacity: .3; }
.am-rail { border-left: 1px solid #a9b1d6; }
.am-elbow { min-height: 17px; border-left: 1px solid #a9b1d6; border-bottom: 1px solid #a9b1d6; }
/* the card at the chat's right, and its branches */
.am-info { background: #1a1b26; border: 1px solid #3b4261; padding: 4px; margin: 14px 14px 0 12px; }
popover.am-info-pop > contents { padding: 0; } .am-info-pop .am-info { margin: 0; border: none; }
.am-info-line { min-height: 1px; margin: 4px 0; background: alpha(#3b4261, .7); }
button.am-info-row { min-height: 26px; padding: 3px 8px; color: #c0caf5; font-weight: normal; }
button.am-info-row:hover { background: #292e42; }
button.am-info-row .icon, .am-info-quiet { color: #a9b1d6; } .am-info-quiet { font-size: 12px; }
button.am-info-row.quiet .am-info-words { color: #a9b1d6; }
button.am-info-use { min-height: 24px; padding: 0 8px; } .am-info-still { min-height: 26px; padding: 0 9px; } .am-info-gauge { color: #a9b1d6; } .am-info-number { font-feature-settings: "tnum"; }
.am-info-number.warn { color: #e0af68; } .am-info-number.high { color: #f7768e; }
.am-info-on { min-width: 6px; min-height: 6px; background: #9ece6a; }
.am-info-servers { padding: 2px 0 6px 0; } .am-info-manage { padding: 4px; border-top: 1px solid alpha(#3b4261, .7); }
.am-info-group { color: alpha(#a9b1d6, .7); font-size: 11px; padding: 6px 10px 2px 10px; }
.am-info-server { padding: 0 10px; min-height: 22px; color: #a9b1d6; font-size: 12px; } .am-info-server.used { color: #c0caf5; }
button.am-info-hide { min-width: 28px; min-height: 26px; padding: 0; color: #a9b1d6; }
.am-adds { color: #9ece6a; } .am-dels { color: #f7768e; }
.am-adds, .am-dels { font-size: 12px; font-feature-settings: "tnum"; }
.am-head button.am-diff { padding: 2px 8px; }
popover.am-branch-menu > contents { padding: 0; }
.am-branch-menu entry, .am-branch-menu entry:focus-within { background: none; border: none; border-bottom: 1px solid alpha(#3b4261, .7); outline: none; box-shadow: none; min-height: 32px; padding: 0 12px; }
.am-branch-note { color: #a9b1d6; font-size: 12px; padding: 7px 12px; border-top: 1px solid alpha(#3b4261, .7); } .am-branch-note .icon { color: #a9b1d6; }
.am-branch-note.warn, .am-branch-note.warn .icon { color: #e0af68; } .am-branch-note.warn { border-top: none; border-bottom: 1px solid alpha(#3b4261, .7); }
.am-branches { background: none; padding: 4px; } .am-branches > row { padding: 0 8px; min-height: 28px; }
.am-branches > row .icon { color: #a9b1d6; } .am-branches > row .am-tick { color: #6b8fe0; }
.am-branches > row.am-branch-group { min-height: 22px; margin-top: 4px; } .am-branch-head { color: #a9b1d6; font-size: 12px; }
.am-branches > row.am-is-more .am-branch-name, .am-branches > row:disabled { color: #a9b1d6; } .am-branches > row:disabled { opacity: .7; }
.am-menu-line { min-height: 1px; margin: 4px 0; background: alpha(#3b4261, .7); }
"""

if not MODERN:   # Modern has these squares (gtk.css)
    CSS += """
.mark { min-width: 20px; min-height: 16px; font-size: 10px; font-weight: bold; }
.mark.blue { color: #6b8fe0; background: alpha(#6b8fe0, .16); } .mark.green { color: #9ece6a; background: alpha(#9ece6a, .16); }
.mark.amber { color: #e0af68; background: alpha(#e0af68, .16); } .mark.red { color: #f7768e; background: alpha(#f7768e, .16); }
.mark.violet { color: #bb9af7; background: alpha(#bb9af7, .16); } .mark.cyan { color: #7dcfff; background: alpha(#7dcfff, .16); }
"""


def log_error(at):
    """The exception being handled, into errors.log: what the window prints goes nowhere."""
    try:
        with open(f"{lib.CACHE}/errors.log", "a") as f:
            f.write(f"--- {time.strftime('%F %T')} agentsgui.py {at}\n{traceback.format_exc()}")
    except OSError:
        pass


def ago(ts):
    s = max(0, time.time() - ts)
    return "now" if s < 60 else f"{int(s // 60)}m" if s < 3600 else f"{int(s // 3600)}h" if s < 86400 else f"{int(s // 86400)}d"


def worked(secs):
    """How long a turn goes on or took, as short as a row of the list needs it: "42s", "6m", "1h 05m"."""
    secs = max(0, int(secs))
    return f"{secs}s" if secs < 60 else f"{secs // 60}m" if secs < 3600 else f"{secs // 3600}h {secs % 3600 // 60:02d}m"


def harness_name(h):
    return lib.HARNESSES.get(h, (h or "shell",))[0]


def terminal():
    """A terminal view in the panels' font and Tokyo Night's terminal colours (through recolor: the active
    theme's)."""
    t = Vte.Terminal(hexpand=True, vexpand=True)
    t.set_font(Pango.FontDescription("JetBrainsMono Nerd Font 10"))
    rgba = lambda c: (lambda r: (r.parse(recolor(c)), r)[1])(Gdk.RGBA())
    palette = ["#32344a", "#f7768e", "#9ece6a", "#e0af68", "#7aa2f7", "#bb9af7", "#7dcfff", "#a9b1d6",
               "#444b6a", "#f7768e", "#9ece6a", "#e0af68", "#7aa2f7", "#bb9af7", "#7dcfff", "#c0caf5"]
    clear = rgba("#16161e")
    clear.alpha = 0   # no background of its own: the window's blur behind it, as behind the chat
    t.set_colors(rgba("#c0caf5"), clear, [rgba(c) for c in palette])
    return t


SHELLS = {"fish", "zsh", "bash", "sh", "tmux"}   # (tmux: a window just made, its shell not started yet)


class Guest:
    """The host an embedded panel (Accounts, Settings) is given: this window's, except that being done with
    it (close()) goes back to the threads instead of closing anything."""

    def __init__(self, host, back):
        self._host, self._back = host, back
        self.view = None   # (not the window's own view: it sets no subtitle)

    def close_view(self):
        self._back()

    def __getattr__(self, name):
        return getattr(self._host, name)


def end_view(pid, tries=10):
    """A terminal's tmux client ended and its exit collected: a Vte that has gone on to its next one doesn't, and it
    would stay in the process list for as long as the window is open."""
    if not pid:
        return
    try:
        os.kill(pid, 15)
    except OSError:
        return
    left = [tries]
    def collect():
        left[0] -= 1
        try:
            return os.waitpid(pid, os.WNOHANG)[0] == 0 and left[0] > 0
        except ChildProcessError:   # Vte did
            return False
    GLib.timeout_add(200, collect)


class Terms(Gtk.Box):
    """The project's terminals: its terminals session on the agents server (lib.terms_session, the same
    shells agentmux's terminal list shows), a tab per window and one view attached to it. The shells keep
    running when the panel or the window closes."""

    def __init__(self, project):
        super().__init__(orientation=Gtk.Orientation.HORIZONTAL, css_classes=["am-terms"])
        self.project, self.session, self.child, self.active_tab = project, None, None, None
        self.at = None   # the project whose terminals it shows
        self.tabs = box(False, 2, classes=("am-terms-tabs",))
        self.tabs.set_valign(Gtk.Align.CENTER)
        # they scroll in the room there is: more of them neither widen the column nor push + away
        self.tab_scroll = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.EXTERNAL, vscrollbar_policy=Gtk.PolicyType.NEVER,
                                             propagate_natural_width=False, hexpand=True, child=self.tabs, css_classes=["am-tab-scroll"])
        wheel = Gtk.EventControllerScroll(flags=Gtk.EventControllerScrollFlags.BOTH_AXES)
        def turned(_c, dx, dy):
            adj = self.tab_scroll.get_hadjustment()
            adj.set_value(adj.get_value() + (dx or dy) * 60)
            return True
        wheel.connect("scroll", turned)
        self.tab_scroll.add_controller(wheel)
        self.tab_scroll.get_hadjustment().connect("changed", lambda *_: GLib.idle_add(self.see_tab))
        plus = button("", self.add, "flat", "am-more", tooltip="A new terminal", icon="\uf067")
        plus.set_valign(Gtk.Align.CENTER)
        self.strip = box(False, 4, self.tab_scroll, plus,
                         classes=("am-terms-strip",))
        self.view = terminal()
        self.view.connect("child-exited", lambda *_: GLib.timeout_add(300, lambda: self.reattach() and False))
        self.append(box(False, 0, classes=("am-terms-line",)))
        self.append(box(True, 0, self.strip, self.view))

    def open(self, focus=True):
        path = self.project()
        if not path:
            return
        self.close()
        self.at, self.session = path, lib.terms_session(path)   # made with its first shell if it isn't there
        self.attach(focus)
        self.tabs_now = None
        self.paint_tabs()

    def attach(self, focus=True):
        env = [f"{k}={v}" for k, v in lib.no_tmux_env().items()] + ["TERM=xterm-256color"]
        self.view.spawn_async(Vte.PtyFlags.DEFAULT, lib.HOME, lib.AGENTS + ["attach", "-t", f"={self.session}"], env,
                              GLib.SpawnFlags.SEARCH_PATH, None, None, -1, None,
                              lambda _t, pid, *_: setattr(self, "child", pid if pid and pid > 0 else None))
        if focus:
            self.view.grab_focus()

    def reattach(self):
        """Its last shell ended (the session went), or the client was detached: shown again if any remain."""
        self.child = None
        if self.session and self.get_visible() and lib.agents("has-session", "-t", f"={self.session}")[0] == 0:
            self.attach(self.view.has_focus())
        self.paint_tabs()

    def windows(self):
        if not self.session:
            return []
        out = lib.agents("list-windows", "-t", f"={self.session}", "-F",
                         "#{window_index}\t#{window_active}\t#{pane_current_command}\t#{b:pane_current_path}")[1]
        return [line.split("\t") for line in out.splitlines() if line.count("\t") == 3]

    def paint_tabs(self):
        while self.tabs.get_first_child():
            self.tabs.remove(self.tabs.get_first_child())
        self.active_tab = None
        wins = self.windows()
        for index, active, cmd, folder in wins:
            # its folder, or what runs in it when that isn't the shell (a server, a test run); numbered once there are several
            busy = cmd not in SHELLS
            what = f"{cmd} \u00b7 {folder}" if busy else folder
            tab = button(f"{index}  {what}" if len(wins) > 1 else what, lambda i=index: self.select(i), "flat", "am-terms-tab")
            line = box(False, 0, tab, classes=("am-tab",))
            if active == "1":
                line.add_css_class("active")
                tab.add_css_class("active")
                self.active_tab = line
            if len(wins) > 1:   # its \u00d7: on the chosen one, and the one pointed at (the last stays: Ctrl+` puts the panel away)
                off = button("", lambda i=index, c=cmd if busy else "": self.end(i, c), "flat", "am-more", "am-tab-off",
                             tooltip="Close this terminal", icon="\uf00d")
                off.set_valign(Gtk.Align.CENTER)
                line.append(off)
            self.tabs.append(line)
        # another one chosen, or one more or less: brought into view once laid out (not on each paint: you may have scrolled)
        now = ([w[0] for w in wins if w[1] == "1"], len(wins))
        if now != getattr(self, "tabs_now", None):
            self.tabs_now = now
            def laid_out(*_):
                if self.active_tab and not self.active_tab.get_width():
                    return True   # not yet: the next frame
                return self.see_tab()
            self.tab_scroll.add_tick_callback(laid_out)

    def see_tab(self):
        """The chosen tab scrolled into view."""
        adj = self.tab_scroll.get_hadjustment()
        ok, at = self.active_tab.compute_bounds(self.tabs) if self.active_tab else (False, None)
        if ok:
            x, w, seen = at.get_x(), at.get_width(), adj.get_page_size()
            if x < adj.get_value():
                adj.set_value(x)
            elif x + w > adj.get_value() + seen:
                adj.set_value(x + w - seen)
        return False

    def end(self, index, running):
        """A terminal closed: at once when only its shell is there, asked first when something runs in it."""
        def go():
            lib.agents("kill-window", "-t", f"={self.session}:{index}")
            self.paint_tabs()
            self.view.grab_focus()
        if not running:
            return go()
        d = Gtk.AlertDialog(message="Close this terminal?", detail=f"\u201c{running}\u201d is running in it and stops.",
                            buttons=["Cancel", "Close it"], cancel_button=0, default_button=0, icon="\uf120")
        def done(dlg, res):
            try:
                if dlg.choose_finish(res) == 1:
                    go()
            except GLib.Error:
                pass
        d.choose(self.get_root(), None, done)

    def select(self, index):
        lib.agents("select-window", "-t", f"={self.session}:{index}")
        self.paint_tabs()
        self.view.grab_focus()

    def add(self):
        if not self.session:
            return self.open()
        lib.agents("new-window", "-t", f"={self.session}:", "-c", self.project())
        self.paint_tabs()
        self.view.grab_focus()

    def close(self):
        """Only the view goes: the shells keep running."""
        end_view(self.child)
        self.child = self.at = None


class Keys:
    """This window's shortcuts: what each does, its key (GTK's own spelling), yours over the default (changed in
    Settings, kept in state "app_keys")."""
    ACTIONS = [("previous", "previous thread", "<Alt>Up"), ("next", "next thread", "<Alt>Down"),
               ("needs", "next thread that needs you", "<Control>j"),
               ("search", "search threads and projects (Enter opens the first)", "<Control>k"),
               ("find", "find words in the conversation", "<Control>f"), ("new", "new thread", "<Control>n"),
               ("open", "open a project", "<Control>o"), ("screen", "the agent's screen", "<Control>t"),
               ("terminals", "the terminals", "<Control>grave"), ("code", "the project's files", "<Control>e"), ("changes", "its changes", "<Control>g"),
               ("details", "its details", "<Control>i"),
               ("card", "show or minimize the card", "<Control>b"),
               ("expand", "expand the box to write in, or make it small again", "<Control><Shift>e")]
    # the ones that stay: they're written on the cards, or everyone's
    FIXED = [("Alt+Y  Alt+N", "allow / deny"), ("Alt+1 \u2026 9", "answer a question"), ("Alt+S", "skip a question"), ("Esc", "stop the agent"), ("Shift+Tab", "plan mode on or off"),
             ("\u2191", "your last message again, in an empty box"), ("F1", "all the keys")]
    MODS = Gdk.ModifierType.CONTROL_MASK | Gdk.ModifierType.ALT_MASK | Gdk.ModifierType.SHIFT_MASK

    def __init__(self):
        self.changed = lambda: None
        self.default = {a: k for a, _, k in self.ACTIONS}
        self.load(lib.read_state().get("app_keys") or {})

    def load(self, yours):
        self.now = {**self.default, **{a: k for a, k in yours.items() if a in self.default}}
        self.table = {self.parse(k): a for a, k in self.now.items()}

    @staticmethod
    def parse(accel):
        _ok, keyval, mods = Gtk.accelerator_parse(accel)
        return keyval, int(mods)

    def action(self, keyval, state):
        return self.table.get((Gdk.keyval_to_lower(keyval), int(state & self.MODS)))

    def text(self, action):
        keyval, mods = self.parse(self.now[action])
        names = [n for n, m in (("Ctrl", Gdk.ModifierType.CONTROL_MASK), ("Alt", Gdk.ModifierType.ALT_MASK),
                                ("Shift", Gdk.ModifierType.SHIFT_MASK)) if mods & int(m)]   # (GTK says Shift+Ctrl)
        return "+".join([*names, Gtk.accelerator_get_label(keyval, Gdk.ModifierType(0))])

    def set(self, action, accel):
        """The action's key ("": its default again). What stands in the way, or None."""
        accel = accel or self.default[action]
        keyval, mods = self.parse(accel)
        ctrl_alt = int(Gdk.ModifierType.CONTROL_MASK | Gdk.ModifierType.ALT_MASK)
        if not mods & ctrl_alt and not Gdk.KEY_F2 <= keyval <= Gdk.KEY_F12:
            return "Add Ctrl or Alt: a plain key is for writing"
        ch = chr(Gdk.keyval_to_unicode(keyval) or 0)
        if mods == int(Gdk.ModifierType.ALT_MASK) and (ch in "yns" or ch in "123456789"):
            return "Alt+Y, Alt+N, Alt+S and Alt+1 \u2026 9 answer an agent's questions"
        if mods == int(Gdk.ModifierType.CONTROL_MASK) and ch in "acvxz":
            return "That's copy, paste, cut, undo or select all"
        other = self.table.get((keyval, mods))
        if other and other != action:
            return f"Already \u201c{dict((a, w) for a, w, _ in self.ACTIONS)[other]}\u201d: change that one first"
        self.load({**self.now, action: accel})
        lib.update_state(app_keys={a: k for a, k in self.now.items() if k != self.default[a]})
        self.changed()
        return None

    def all(self):
        return [(self.text(a), what) for a, what, _ in self.ACTIONS] + self.FIXED


def side_button(on_click, *classes, tooltip, icon):
    """A button of the sidebar, its icon as on the bar: the style's own, all of them in the theme's one grey (in the panels'
    colours, hues.json, each was another)."""
    b = side_icon(button("", on_click, "flat", *classes, tooltip=tooltip, icon=icon))
    image = b.get_child()
    for c in [c for c in image.get_css_classes() if c.startswith("hue-")]:
        image.remove_css_class(c)
    image.add_css_class("am-side-icon")
    return b


def side_icon(b):
    """A button of the threads list: its icon as much larger as the words there."""
    if isinstance(b.get_child(), Gtk.Image):   # (a glyph is text: the stylesheet's)
        b.get_child().set_pixel_size(17)
    return b


def agent_mark(harness, *size):
    """An agent's logo (its letters in a colour, for one without)."""
    logo = agentlogos.agent(harness, *size)
    if logo:
        return logo
    letters, colour = agentpickgui.Harness.MARKS.get(harness, (harness[:2].upper(), "blue"))
    w = label(letters, "mark", colour, "am-mark", xalign=0.5)
    w.set_valign(Gtk.Align.CENTER)
    return w


def project_mark(path, size=20):
    """The project's own picture, else its letters."""
    if not path:   # none chosen yet
        return gtkkit.icon("\uf07b", size=14)
    logo = agentlogos.project(path, size)
    if logo:
        return logo
    w = uiframe.mark(os.path.relpath(path, lib.HOME + "/code"), "am-mark", *(("small",) if size < 20 else ()))
    return w


UNNAMED = {"", "claude code", "codex", "opencode", "antigravity", "agy"}   # titles that name the agent, not the thread


def said_title(t):
    """What a thread is called, without Claude Code's marks for its images. Until its agent names it (its terminal says
    "Claude Code", or the folder: threads all alike), it's what you first asked there."""
    title = agentchat.NUMBERED.sub("", t["title"] or "").strip()
    unnamed = (title.lower() in UNNAMED or title == os.path.basename(t["project"])) and not t.get("side") \
        and not lib.read_state().get("names", {}).get(t["name"])
    if not unnamed:
        return title
    asked = chat.first_words(t["harness"], t["project"], t["sid"]) if t.get("sid") else ""
    if asked or t["title"] and not title:
        return " ".join(agentchat.NUMBERED.sub("", asked).split())[:120] or "An image"
    return "New thread" if t.get("sid") else f"Thread {t['name'].rsplit(lib.SEP, 1)[-1]}"


# how hard an agent thinks: what the window calls each level, what it's for, and how full its gauge is (of 5)
EFFORT = {"default": ("Default", "As the model comes", 0), "none": ("None", "Answers straight away", 0),
          "minimal": ("Minimal", "Hardly thinks first", 1), "low": ("Low", "Fastest, for simple work", 1),
          "medium": ("Medium", "Balanced, for everyday work", 2), "high": ("High", "Thorough, for harder work", 3),
          "xhigh": ("Extra high", "For long, difficult work", 4), "max": ("Max", "Deepest; uses your limits fastest", 5)}


class Gauge(Gtk.DrawingArea):
    """Five rising bars, filled up to the level, in the colour of the words beside it."""

    def __init__(self, level):
        super().__init__(css_classes=["am-gauge"], valign=Gtk.Align.CENTER, content_width=16, content_height=12)
        self.full = EFFORT.get(level, ("", "", 0))[2]
        self.set_draw_func(self.draw)

    def draw(self, _a, cr, w, h):
        c = self.get_color()
        for i in range(5):
            cr.set_source_rgba(c.red, c.green, c.blue, c.alpha * (1 if i < self.full else .28))
            tall = round(h * (.36 + .16 * i))
            cr.rectangle(i * 3.5, h - tall, 2, tall)
            cr.fill()


class Ring(Gtk.DrawingArea):
    """How much is used, as a small ring that fills from the top; its colour is the stylesheet's."""

    def __init__(self):
        super().__init__(css_classes=["am-ring"], valign=Gtk.Align.CENTER, content_width=14, content_height=14)
        self.value = 0
        self.set_draw_func(self.draw)

    def set_value(self, value):
        self.value = value
        self.queue_draw()

    def draw(self, _a, cr, w, h):
        c, top = self.get_color(), -math.pi / 2
        cr.set_line_width(2)
        cr.set_source_rgba(c.red, c.green, c.blue, c.alpha * .24)
        cr.arc(w / 2, h / 2, 5.5, 0, 2 * math.pi)
        cr.stroke()
        if self.value > 0:
            cr.set_source_rgba(c.red, c.green, c.blue, c.alpha)
            cr.arc(w / 2, h / 2, 5.5, top, top + 2 * math.pi * self.value)
            cr.stroke()


class Turning(Gtk.DrawingArea):
    """A ring of dots that goes round while something works, in the stylesheet's colour. Ten steps a second, one small
    square redrawn, and none while it's out of view (GtkSpinner: every frame, seen or not)."""
    DOTS, STEP = 8, 100

    def __init__(self):
        super().__init__(css_classes=["am-turning"], valign=Gtk.Align.CENTER, content_width=16, content_height=16)
        self.at, self.on, self.tick, self.top = 0, False, 0, None
        self.set_draw_func(self.draw)
        self.connect("map", self.mapped)
        self.connect("unmap", lambda *_: self.run())

    def mapped(self, *_):
        if self.top is None:   # (another workspace shown: the window is suspended)
            self.top = self.get_root()
            self.top.connect("notify::suspended", lambda *_: self.run())
        self.run()

    def turn(self, on):
        self.on = on
        self.run()

    def run(self):
        go = self.on and self.get_mapped() and gtkkit.animations_on() and not (self.top and self.top.is_suspended())
        if go and not self.tick:
            self.tick = GLib.timeout_add(self.STEP, self.step)
        elif not go and self.tick:
            GLib.source_remove(self.tick)
            self.tick = 0

    def step(self):
        self.at = (self.at + 1) % self.DOTS
        self.queue_draw()
        return True

    def draw(self, _a, cr, w, h):
        c = self.get_color()
        for n in range(self.DOTS):
            a, behind = 2 * math.pi * n / self.DOTS - math.pi / 2, (self.at - n) % self.DOTS
            cr.set_source_rgba(c.red, c.green, c.blue, c.alpha * max(.18, 1 - behind * .14))
            cr.arc(w / 2 + 5.5 * math.cos(a), h / 2 + 5.5 * math.sin(a), 1.35, 0, 2 * math.pi)
            cr.fill()


def ring():
    w = Turning()
    w.turn(True)
    return w


agentchat.AskCard.ring = staticmethod(ring)


class Pick(Gtk.Button):
    """What's chosen and a caret, as wide as its words (a GtkDropDown is as wide as its longest choice); a click
    lists the choices in the window's own menu."""

    def __init__(self, menu, tooltip, lead=None):
        super().__init__(css_classes=["flat", "am-pick"], tooltip_text=tooltip, valign=Gtk.Align.CENTER)
        self.menu, self.lead = menu, lead   # lead(value): what stands before the words
        self.slot = box(False, 0)
        self.words = label("")
        self.words.set_ellipsize(Pango.EllipsizeMode.END)
        self.words.set_max_width_chars(24)
        self.caret = gtkkit.icon("\uf078", "am-pick-caret", size=11)
        self.set_child(box(False, 6, self.slot, self.words, self.caret))
        self.connect("clicked", lambda *_: self.options and self.menu(self, self.items()))
        self.options = []

    def items(self):
        """For the window's menu: each choice with what stands before it here, the chosen one ticked."""
        return [(self.lead(v) if self.lead else "", text, lambda v=v: self.choose(v), v == self.value)
                for v, text in self.options] + self.more

    def choose(self, value):
        self.fill(self.options, value, self.picked, self.more)
        self.picked(value)

    def fill(self, options, value, picked, more=()):
        """options: [(value, words)]; picked(value); more: menu items under them."""
        self.options, self.value, self.picked, self.more = list(options), value, picked, list(more)
        self.words.set_text(dict(self.options).get(value, "Model"))
        if self.lead:
            gtkkit.clear(self.slot)
            self.slot.append(self.lead(value))
        self.caret.set_visible(len(self.options) + len(self.more) > 1)
        self.set_sensitive(bool(self.options))


class Agents(View):
    title = "agentmux"
    icon = "\U000f06a9"
    header = footer = framed = False
    interval = 0   # everything comes from agentmuxd's events
    css = CSS

    def __init__(self):
        super().__init__()
        self.conn, self.threads, self.projects, self.asks, self.ask_cards = None, [], [], {}, {}
        # a question's card that went unanswered (thread -> it: asked again, it has all you chose); the message that was in the box
        # as you went to write an answer there; the box is being filled, not written in
        self.there = None   # (thread, plan): one that waits on its own screen, which its log may not say (plan_waits)
        self.left, self.message, self.filling = {}, None, False
        self.on_screen, self.turning, self.screen_key, self.sent_last, self.term_on = None, None, None, ("", ""), False   # what the thread's own screen asks (ask_screen); your last message
        self.current, self.items, self.rows, self.query = None, {}, {}, ""
        self.all_items, self.first, self.context, self.model, self.ctx_window = [], 0, 0, "", 0   # the items had, from id first on
        self.project = lib.read_state().get("project") or ""
        self.terms_open = set(lib.read_state().get("app_terms") or [])   # the projects whose terminals show (terms_follow)
        self.code_open = set(lib.read_state().get("app_code") or []) - self.terms_open   # and those whose files do: one of the two in each
        self.code_asked = None   # (the project shown, folder): files asked for from elsewhere, of a folder that isn't its thread's
        self.home_agent = "claude"
        self.home_model, self.start_models = None, {}   # a new thread's: (agent, account, model) you picked, else its usual one; (agent, account) -> what it can start on
        self.home_level, self.start_levels = None, []   # (agent, account, level) you picked for a new thread; those its model has
        view = lib.read_state().get("app_view") or {}
        self.filter, self.sort = view.get("filter", "all"), view.get("sort", "manual")
        self.shown_draft = f"new {self.project}"   # whose text is in the box
        self.keys = Keys()
        self.running = []   # the commands and agents the thread's agent left running in the background
        self.waits = None, []   # (thread, what you sent it that the agent hasn't read yet)
        self.stand_in = False   # the chat shows what you sent before the agent has it (paint_unanswered)
        self.counted = None    # what the counts over the list say (paint_counts)
        self.rooms = {}   # thread -> its chat as you left it (leave_chat), the oldest first
        self.clocks, self.clock_tick, self.clock_due = [], 0, 0   # the list's running times: [(label, since when)]; when they're next looked at
        self.going = {}   # thread -> [what you sent that neither its chat nor its queue has yet: {"text", "at", "row"}]
        self.saying = "", None   # what the agent says that its log hasn't yet (the daemon's "saying"); its row
        self.status, self.compact_since = {}, 0   # what Claude Code's screen alone says it's at (compacting, trying again: saying.status)
        self.sent_compact = {}   # thread -> when /compact was sent from here, until its screen or its log tells of it
        self.doing_now, self.said_at, self.say_tick = "", 0, 0   # the step it's at, by its screen; when either was new; asking for them
        self.sent_at = {}   # thread -> when you wrote to it, till it's known to work on that
        self.wait_row = None   # an empty chat's last line: (row, its words, the button to the agent's screen, since when)
        self.unanswered, self.first_words = {}, None   # thread -> what was sent and isn't in its chat yet; a new one's
        self.came = None   # the thread it started, by name, till it's opened
        self.cleared = set()   # the threads whose conversation was cleared (/clear) and not begun again
        self.plans, self.plan_said, self.plan_seen = [], None, None   # the thread's plans; an answer on its way
        self.asked_usage = {}   # (agent, account) -> when its limits were last read anew
        self.call = None     # the app's action (answer_calls)
        self.listed = None   # the projects the daemon last named; None: not heard from it yet
        self.home_for = None   # the project the new thread's page was drawn for
        self.drafts = {}   # what's written and not sent, per thread
        self.in_box, self.kept_drafts, self.draft_tick = "", {}, 0   # what the box holds; what's in DRAFTS
        self.drafted = set()   # the threads the list marks for their draft
        self.recalled = None   # (how many messages back, its text): one of yours that the arrows brought back
        self.only = view.get("project") or ""   # the one project whose threads are listed
        self.popular = 4   # how many of the models are shown before "More models"
        self.starting = False   # the thread of last time is being opened: a folded project stays so
        self.side_sign, self.cards, self.heads = None, [], {}   # what the list shows; its threads' rows; its headings' (head_key, or "pinned" -> row)
        self.card_on = lib.read_state().get("app_card", True)   # the card at the chat's right, or minimized
        self.facts, self.facts_for, self.card_state, self.look_tick, self.looking, self.look_again = {}, None, None, 0, False, False
        self.git_logs, self.stale, self.small_card = {}, False, None
        self.tally = {}   # what the thread used, counted by agentmuxd (tally.py)
        self.stats, self.stats_for, self.stats_last, self.stats_tick = {}, None, None, 0   # its CPU, memory and browsers (follow_stats)
        self.kids_btns = {}   # thread -> the button on its row that folds its agents
        self.kids_quiet = set() # the threads whose agents are folded away because none worked, not by you
        self.kids_open = {}     # thread -> whether the agents under it show (not said: while one of them works)
        self.folded = set(lib.read_state().get("app_folded") or [])   # the projects folded in the list ("pinned": that heading), kept for next time
        self.spaces, self.ends, self.curtains, self.sliding = [], {}, {}, 0   # the space under each open project; what's sliding open or shut
        self.folded_now = set() # those folded while a search or a filter narrows it: all are open then at first
        self.put_opened = None   # the heading at the end you just opened
        self.side_made = self.side_held = None   # the list as made last, until it's laid out; whose row had the keyboard
        self.unfolded = set()   # which lines at the list's end are open: "away" (what's snoozed or archived)
        self.every, self.pinned, self.archived = [], [], []   # all the open projects, in your order; self.projects: the pinned first, no archived

    # ---- the desktop's look ----------------------------------------------------------------------
    def watch_look(self):
        """The theme's and the style's `active` files: written by every switch (`theme`), in place."""
        self.look_due, self.look_mons = 0, []
        for folder in (THEMES, os.path.join(THEMES, "styles")):
            mon = Gio.File.new_for_path(folder).monitor_directory(Gio.FileMonitorFlags.NONE, None)
            mon.connect("changed", self.look_changed)
            self.look_mons.append(mon)

    holds = False   # agentmuxd keeps permissions and questions waiting while this restarts (one from before 2026-12-26 doesn't)

    def look_changed(self, _m, f, _o, event):
        if f.get_basename() == "active" and event == Gio.FileMonitorEvent.CHANGES_DONE_HINT and not self.look_due:
            self.look_due = GLib.timeout_add(700, self.restart)   # a style with its theme: once for both

    def answer_calls(self):
        """The app's D-Bus action "thread": activated with a name it opens that thread (a click on a notification:
        cli.bring_up), its state is the one shown (no notification about the thread you're looking at). "new": a new
        thread's page (Super + N: cli.new_from_desktop). "project": that page for the project just picked
        (agentpickgui.Project)."""
        text = GLib.VariantType.new("s")
        self.call = Gio.SimpleAction.new_stateful("thread", text, GLib.Variant("s", ""))
        self.call.connect("activate", lambda _a, name: self.open_thread(name.get_string()) if self.find(name.get_string()) else None)
        self.host.app.add_action(self.call)
        new = Gio.SimpleAction.new("new", None)
        new.connect("activate", lambda *_: self.new_thread())
        self.host.app.add_action(new)
        opened = Gio.SimpleAction.new("project", text)
        opened.connect("activate", lambda _a, path: self.new_in(path.get_string()))
        self.host.app.add_action(opened)
        code = Gio.SimpleAction.new("code", GLib.VariantType.new("as"))
        code.connect("activate", lambda _a, given: len(given) == 3 and self.code_called(*given.unpack()))
        self.host.app.add_action(code)

    def restart(self):
        """This window again in the new look: Python and GTK read it once, at start. A question on screen is
        waited for (closing would send it back to the agent's own dialog)."""
        begun = any(any(getattr(c, "given", ())) or any(getattr(c, "own", ())) for c in (*self.ask_cards.values(), self.on_screen))
        if begun or not self.holds and any(a["kind"] != "plan" for a in self.asks.values()):   # (they wait on for the new one: daemon.HELD)
            return True
        self.send({"op": "back_soon"})
        self.plan.keep_now()
        with open(RESUME, "w") as f:
            json.dump({"drafts": self.drafts, "thread": self.current, "project": self.project, "page": self.page,
                       "text": self.written(),
                       "terms": self.terms.get_visible()}, f)
        os.chmod(RESUME, 0o600)
        self.terms.close()
        self.code.keep_all()
        self.code.end_view()
        self.stop_term()
        hyprsock.request(f"eval hl.window_rule({{ name = 'agentmux-app-swap', match = {{ class = '^agentmux[.]app$' }}, no_anim = true }})")
        win = next((c for c in hyprsock.query("clients") or [] if c.get("pid") == os.getpid()), None)
        shown = [m["activeWorkspace"]["id"] for m in hyprsock.query("monitors") or []]
        if win and win["workspace"]["id"] not in shown:   # its workspace isn't on screen: back there, unseen
            hyprsock.request(f"eval openQuietly({json.dumps(QUIET)}, {win['workspace']['id']})")
            os.environ["AGENTMUX_APP_QUIET"] = "1"
        for var in ("DOTFILES_THEME", "DOTFILES_STYLE"):
            os.environ.pop(var, None)
        os.execv(sys.executable, [sys.executable, os.path.abspath(__file__)])

    def reload(self):
        """The button under the threads: this window started again, with the code and the look as they are now."""
        if self.restart():
            self.say("Answer the question on screen first, then reload", "bad", 5)

    def resume(self):
        """What the window before a restart showed."""
        if os.environ.pop("AGENTMUX_APP_QUIET", None):
            GLib.timeout_add(1500, lambda: hyprsock.request(f"eval openQuietlyDone({json.dumps(QUIET)})") and False)
        try:
            with open(RESUME) as f:
                was = json.load(f)
            os.remove(RESUME)
        except (OSError, ValueError):
            return self.old_drafts()
        self.old_drafts(False)
        self.project = was.get("project") or self.project
        self.drafts = was.get("drafts") or {}
        self.show_home()

        def back():   # once the threads are in (agentmuxd's first event)
            if self.find(was.get("thread")):
                self.starting = True
                self.open_thread(was["thread"])
                self.starting = False
            if was.get("page") in ("accounts", "settings"):
                getattr(self, was["page"])()
            self.write(was.get("text") or "")
            if was.get("terms") and self.project not in self.terms_open:   # (a window from before each project had its own)
                self.terms_open.add(self.project)
                self.terms_follow()
            return False
        GLib.timeout_add(500, back)

    # ---- the connection --------------------------------------------------------------------------
    def connect(self, tries=0):
        try:
            self.conn = client.Conn()
        except OSError:   # not running yet: started (once), then asked again
            if not tries:
                subprocess.run(["setsid", "--fork", AGENTMUX, "daemon"],   # not this window's child: it outlives it
                               stdin=subprocess.DEVNULL,
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            for _ in range(0 if tries else 15):
                time.sleep(0.1)
                try:
                    self.conn = client.Conn()
                    break
                except OSError:
                    continue
        if not self.conn:   # a slow start (a busy PC, new code to compile): asked every second, the window usable
            if tries < 30:
                GLib.timeout_add(1000, lambda: self.connect(tries + 1) and False)
            else:
                self.say("agentmuxd didn't start", "bad", 8)
            return
        if tries and self.current:   # a thread opened meanwhile
            self.watch(self.current)
        self.conn.send({"op": "hello", "role": "app"})
        GLib.unix_fd_add_full(GLib.PRIORITY_DEFAULT, self.conn.sock.fileno(),
                              GLib.IOCondition.IN | GLib.IOCondition.HUP, self.readable)

    def readable(self, _fd, _cond):
        try:
            msgs = self.conn.lines()
        except OSError:
            msgs = None
        if msgs is None:   # agentmuxd went away (a restart): connect again in a moment
            self.conn = None
            self.asks.clear()   # (those that still wait are told again)
            self.paint_asks()
            self.model_key = self.effort_for = self.effort_key = self.start_asked = None   # (what it can use is asked anew, too)
            self.start_models = {k: v for k, v in self.start_models.items() if v["models"]}
            GLib.timeout_add(800, lambda: (self.connect(), self.current and self.watch(self.current)) and False)
            return False
        for m in msgs:
            try:
                self.event(m)
            except Exception:   # let through, it would end this watch: the window would hear nothing more, in any thread
                log_error(m.get("ev"))
        return True

    def send(self, obj):
        if self.conn:
            try:
                self.conn.send(obj)
            except OSError:
                pass

    def event(self, m):
        ev = m.get("ev")
        if ev == "threads":
            self.holds = bool(m.get("holds"))
            was = self.thread()
            had = was is not None   # (one just started may not be in the list yet)
            listed, self.listed = self.listed, m["projects"]
            self.threads, self.every = m["threads"], m["projects"]
            for name in [n for n in self.rooms if not self.find(n)]:
                self.drop_room(name)
            self.arrange()
            if was and was.get("side") and not self.thread() and (of := self.find(was["parent"])):   # one of Claude Code's own
                # agents, off the list since (only the newest are on it): the one you read stays
                of["agents"] = [{"id": self.current.partition("@")[2], "title": was["title"], "state": "idle",
                                 "at": datetime.fromtimestamp(was["created"]).astimezone().isoformat()}] + (of.get("agents") or [])
            # closed since, or left from last time (one opened a moment ago isn't listed yet: that one stays)
            if self.project not in self.every and (listed is None or self.project in listed):
                self.project = ""
            ended = had and self.thread() is None
            if not self.project and self.projects:
                self.project = self.projects[0]
            self.paint_side()
            self.terms_follow()
            if self.came and not self.current and not self.page and self.stand_in and self.find(self.came):   # what you just started
                self.open_thread(self.came)
            elif ended:   # closed from elsewhere: not an empty chat, its box writing to nobody
                self.say("That thread was closed", "ok", 5)
                self.show_home()
                self.paint_side()
            elif not self.current and not self.page and self.home_for != self.project:
                self.show_home()   # drawn before the projects had come
            else:
                self.paint_head()
            self.ready("threads")
        elif ev == "reset" and m.get("thread") == self.current:
            unsaid(m["items"])
            if m["items"]:
                self.cleared.discard(self.current)
            elif self.all_items:   # it had some a moment ago
                self.cleared.add(self.current)
            ops = self.since(m["items"], m.get("first", 0))
            if ops is None:
                self.all_items, self.first = m["items"], m.get("first", 0)
            self.context, self.model, self.ctx_window = m.get("context", 0), m.get("model", ""), m.get("window", 0)
            self.effort, self.tally = m.get("effort") or self.effort, m.get("tally") or {}
            self.waits, self.running = (self.current, m.get("waits") or []), m.get("running") or []
            self.doing_now, self.status = m.get("step", ""), m.get("status") or {}
            if ops is None:
                self.paint_chat()
            else:   # the chat as you left it, and what was said since
                self.take(ops)
                self.rail.changed()
                self.paint_head()
                self.let_go()
            self.says(m.get("saying") or "")
            self.finder.again()
            self.paint_queue()
            self.ask_plans()
        elif ev == "earlier" and m.get("thread") == self.current:
            unsaid(m["items"])
            if self.finder.takes(m.get("first", 0), m["items"]):   # (to search in, no rows)
                return
            if m.get("first", 0) + len(m["items"]) == self.first and m["items"]:   # (else asked for twice)
                self.put_earlier(m["items"], m.get("first", 0))
        elif ev == "items" and m.get("thread") == self.current:
            near_end = self.at_end()
            self.waits, self.running = (self.current, m.get("waits") or []), m.get("running") or []
            self.context, self.model = m.get("context", self.context), m.get("model", self.model)
            self.ctx_window = m.get("window", self.ctx_window)
            self.effort, self.tally = m.get("effort") or self.effort, m.get("tally", self.tally)
            unsaid([item for _, item in m["ops"]])
            told = [item for op, item in m["ops"] if op == "add" and item["kind"] == "divider"]
            if told:   # (over: its screen is read again only in a moment)
                self.status = {}
            if any(item.get("turn") for item in told) or told and self.sent_compact.pop(self.current, None):   # (over before it was seen working)
                self.sent_at.pop(self.current, None)
            self.take(m["ops"])
            self.says(m.get("saying") or "")
            self.paint_head()
            if any(i["kind"] == "tool" and i.get("result") is not None for _op, i in m["ops"]):   # a step done: it may have changed files
                self.look_soon()
            if any(item["kind"] == "plan" and item.get("state") for _op, item in m["ops"]):
                self.ask_plans()
            if any(item.get("name") in ("EnterPlanMode", "ExitPlanMode") for _op, item in m["ops"]):   # it changed its mode, or will in a moment
                GLib.timeout_add(800, self.look_mode, self.current)
            if any(item["kind"] in ("user", "text") for _op, item in m["ops"]):
                self.finder.changed()
            if any(op == "add" and item["kind"] == "user" for op, item in m["ops"]):
                self.rail.changed()
            if near_end:
                self.stick = self.glides = True
            self.let_go()
        elif ev == "saying" and m.get("thread") == self.current:
            did, self.status = self.compacts(), m.get("status") or {}
            if self.status.get("what") == "compact":
                self.sent_compact.pop(self.current, None)
            self.said_at, self.doing_now = time.time(), m.get("step", "")
            self.says(m["text"])
            if self.compacts() != did and self.thread():
                self.paint_working(self.thread())
            self.tick_working(again=False)
        elif ev == "asides" and m.get("thread") == self.current:
            self.asides.paint(m["asides"])
        elif ev == "sent" and m.get("aside"):   # (its card says the rest)
            if m.get("why") and m.get("thread") == self.current:
                self.say(m["why"], "bad", 6)
                if self.sent_last[0] == self.current and not self.written().strip():
                    self.write(self.sent_last[1])
        elif ev == "running" and m.get("thread") == self.current:   # what a Codex thread left in the background
            self.running = m.get("running") or []
            if self.thread():
                self.paint_working(self.thread())
        elif ev == "ended" and m.get("thread") == self.current:
            self.left_run.told(m.get("why"), process=m.get("process"))
        elif ev == "ask":
            self.asks[m["id"]] = m
            self.paint_asks()
            self.paint_side()
            self.paint_head()
        elif ev == "asked":
            a, card = self.asks.pop(m.get("id"), None), self.ask_cards.get(m.get("id"))
            if a and a["kind"] == "question" and a["thread"] == self.current and not (self.thread() or {}).get("app") and card and card.get_parent() and not card.sent:
                self.ask_cards.pop(m["id"])   # its hook gave up, not you: it asks on its own screen now, the card stays (ask_screen looks)
                self.to_screen(card, a)
            if a and a["kind"] == "plan" and a["thread"] == self.current:   # (the same: its card stays, and answers there)
                self.there = self.current, str((a.get("input") or {}).get("plan") or "")
            if a:   # (else answered here: its card is sliding away)
                self.paint_asks()
            GLib.timeout_add(1200, self.ask_screen)   # (nobody answered in time: its own screen asks now)
            self.paint_side()
            self.paint_head()
        elif ev == "plans" and m.get("thread") == self.current:
            self.plans = m["plans"]
            self.paint_asks()
            self.card.plans(plans.rows(self.plans))
        elif ev == "plan_mode" and m.get("thread") == self.current and (self.thread() or {}).get("app"):   # (Codex's)
            self.moded(self.current, self.mode_turn, "plan" if m["on"] else "default", m.get("why"))
        elif ev == "models":
            self.got_models(m)
        elif ev == "start_models":
            self.got_start_models(m)
        elif ev == "efforts" and m.get("thread") == self.current:
            self.efforts, self.effort, self.effort_unread = m["levels"], m.get("now") or self.effort, bool(m.get("unread"))
            self.paint_effort(self.thread())
            if self.effort_asked:
                self.effort_asked = False
                self.effort_pick.set_sensitive(True)
                if m.get("why"):
                    self.say(m["why"], "bad", 6)
                else:
                    self.effort_menu(self.effort_pick)
        elif ev == "effort" and m.get("thread") == self.current:
            self.effort = m["level"] if not m.get("why") else self.effort
            self.effort_key = None   # (not taken: the level it's still at is shown again)
            self.paint_effort(self.thread())
            if m.get("why"):
                self.say(m["why"], "bad", 6)
        elif ev == "created":
            if m.get("error"):
                self.say(f"Not started: {m['error']}", "bad", 8)
                if self.first_words and not self.current:
                    text, self.first_words = self.first_words[3], None
                    self.show_home()
                    if not self.written().strip():
                        self.write(text)   # yours again
            elif m.get("thread"):
                self.drop_draft(m["thread"])   # (one closed elsewhere had that name)
                if self.first_words and self.stand_in and not self.current and not self.page:   # (you went elsewhere meanwhile: that stays)
                    self.came = m["thread"]
                    if self.find(self.came):
                        self.open_thread(self.came)   # (else once it's listed)
        elif ev == "edited" and m.get("thread") == self.current:
            mine = self.items.get(m.get("id"))
            if m.get("why") and isinstance(mine, agentchat.Mine) and mine.box:   # (went: the chat comes anew by itself)
                mine.busy(False)
            if m.get("why"):
                self.say(m["why"], "bad", 6)
        elif ev == "sent" and m.get("queued"):
            self.say("Queued: it's sent when this turn ends", "ok", 4)
        elif ev == "sent" and m.get("plan"):
            self.plan_answered(m)
        elif ev == "sent" and "@" in m.get("thread", ""):   # to one of Claude Code's own agents
            if m.get("ok"):
                return self.say("Sent to the agent" if m.get("text") else "The agent is stopped", "ok", 3)
            of, _, aid = m["thread"].partition("@")
            if not m.get("text") and of == self.current and self.left_run.told(m.get("why") or "It didn't reach the agent", task=aid):
                return
            self.say(m.get("why") or "It didn't reach the agent", "bad", 9)
            if m.get("text") and m["thread"] == self.current and not self.written().strip():
                self.write(m["text"])   # yours again, to send another way
        elif ev == "sent" and m.get("thread") == self.current and not m.get("ok"):
            self.sent_at.pop(self.current, None)
            if self.thread():
                self.paint_working(self.thread())
            self.say("Not sent: it asks you something. Answer that first", "bad", 6)
            self.arrived(self.current, self.sent_last[1])
            if self.sent_last[0] == self.current and not self.written().strip():
                self.write(self.sent_last[1])   # yours again
            self.ask_screen()

    # ---- the window ------------------------------------------------------------------------------
    def build(self):
        # the left: the brand and New thread, the search, the projects with their threads
        self.search = Gtk.SearchEntry(placeholder_text="Threads, projects")
        self.search.connect("search-changed", lambda e: self.searched(e.get_text()))
        self.side_late = False
        self.side_list = uikit.Reorder(self.dragged, units=self.dragged_among, done=self.drag_over,
                                       selection_mode=Gtk.SelectionMode.SINGLE, css_classes=["am-list"])
        press = Gtk.GestureClick(propagation_phase=Gtk.PropagationPhase.CAPTURE)   # a click leaves no keyboard ring on what it hit
        press.connect("pressed", lambda *_: self.side_list.get_root().set_focus_visible(False))
        self.side_list.add_controller(press)
        self.side_list.connect("row-activated", lambda _l, row: self.picked(row))
        # a thread waiting for you is said here whatever the list shows; a click (Ctrl+J) goes to it
        self.needs_btn = button("", self.next_needs, "flat", "am-needs", tooltip="Go to it (Ctrl+J)")
        self.needs_btn.set_visible(False)
        # and how many work: each click goes to the next of them
        self.work_btn = button("", self.next_working, "flat", "am-needs", "am-works", tooltip="Go to it")
        self.work_btn.set_visible(False)
        self.done_btn = button("", self.next_done, "flat", "am-needs", "am-dones", tooltip="Go to it")   # finished, not looked at yet
        self.done_btn.set_visible(False)
        top = box(False, 4, label("agentmux", "am-brand"), self.done_btn, self.work_btn, self.needs_btn, classes=("am-side-top",))
        top.set_size_request(-1, 36)   # (the same with and without those buttons: the list doesn't move)
        top.get_first_child().set_hexpand(True)
        top.get_first_child().set_ellipsize(Pango.EllipsizeMode.END)   # (two buttons with two digits: the name gives way)
        new = self.new_btn = side_button(self.new_thread, "am-view", tooltip="New thread (Ctrl+N)", icon="\uf14b")
        self.search.set_hexpand(True)
        self.search.connect("activate", lambda *_: self.open_found())
        self.search.connect("stop-search", lambda *_: (self.search.set_text(""), self.text.grab_focus()))   # Esc
        # the filter and the order behind one button: they're set once in a while, the list is read all day
        self.view_btn = side_button(self.view_menu, "am-view", tooltip="Filter and sort", icon="\uf0b0")
        opens = self.open_btn = side_button(self.open_project, "am-view", tooltip="Open a folder as a project (Ctrl+O)", icon="\U000f0257")
        if MODERN:
            find = box(False, 2, self.search, self.view_btn, opens, new, classes=("am-find",))
        else:
            top.append(opens)
            top.append(new)
            find = box(False, 4, self.search, self.view_btn)
        self.chip = button("", lambda: self.set_view(filter="all", project=""), "flat", "am-chip", tooltip="Show all threads")
        self.chip.set_halign(Gtk.Align.START)
        self.keys_btn = side_button(self.show_keys, "am-foot", tooltip="Keys (F1)", icon="\uf11c")
        foot = box(False, 4, side_button(self.settings, "am-foot", tooltip="agentmux's settings", icon="\uf013"),
                   side_button(self.accounts, "am-foot", tooltip="Accounts and their limits", icon="\uf2bd"),
                   self.keys_btn, side_button(self.reload, "am-foot", tooltip="Reload this window: your threads and what you're writing stay", icon="\uf021"),
                   classes=("am-side-foot",))
        side = box(True, 9, top, find, self.chip, scrolled(self.side_list), foot, classes=("am-side",))
        self.side_scroll = foot.get_prev_sibling()
        for edge in ("start", "end", "top"):
            getattr(side, f"set_margin_{edge}")(11)
        side.set_size_request(SIDE - 22, -1)
        side = agentchat.Clamp(side, SIDE)   # always this wide: a long title made it wider, so it jumped between threads
        side.set_hexpand(False)

        # the middle: a thread's head, its chat or its real screen, the questions, the composer
        self.head_title = agentchat.readable(label("", "am-title", ellipsize=True))
        self.head_mark = box(False, 0)
        self.head_name = agentchat.readable(label("", "am-crumb", ellipsize=True), lambda: self.head_project.emit("clicked"))
        self.head_name.set_hexpand(False)
        self.head_name.set_max_width_chars(32)
        self.head_project = Gtk.Button(child=box(False, 8, self.head_mark, self.head_name), css_classes=["flat", "am-crumb-btn"],
                                       tooltip_text="The project: its terminals, a new thread, close it", valign=Gtk.Align.CENTER)
        self.head_project.connect("clicked", lambda b: self.project and self.project_menu(self.project, b))
        self.head_slash = label("/", "am-slash")
        self.term_btn = button("", self.toggle_term, "flat", tooltip="The agent's own screen (Ctrl+T)", icon="\uea7a")
        self.terms_btn = button("", self.toggle_terms, "flat", tooltip="The project's terminals (Ctrl+`)", icon="\uea85")
        self.info_btn = button("", self.details, "flat", tooltip="Details (Ctrl+I)", icon="\uf15c")
        # what isn't committed yet, here while the card that says it isn't shown
        self.diff_nums = box(False, 6)
        self.diff_btn = Gtk.Button(child=box(False, 7, gtkkit.icon("\uf440"), self.diff_nums), css_classes=["flat", "am-diff"])
        self.diff_btn.connect("clicked", lambda *_: self.changes())
        self.card_btn = button("", self.toggle_card, "flat", tooltip="The card (Ctrl+B)", icon="\uebf4")
        self.code_btn = button("", self.toggle_code, "flat", tooltip="The project's files (Ctrl+E)", icon="\uf121")
        for b in (self.diff_btn, self.term_btn, self.terms_btn, self.code_btn, self.info_btn, self.card_btn):
            b.add_css_class("am-tool")
            b.set_valign(Gtk.Align.CENTER)
            if isinstance(b.get_child(), Gtk.Image):   # (Modern's are drawn)
                b.get_child().set_pixel_size(18)
        self.usage_seen = {}
        self.head = box(False, 4, self.head_project, self.head_slash, self.head_title, self.diff_btn, self.term_btn,
                        self.terms_btn, self.code_btn, self.info_btn, self.card_btn, classes=("am-head",))
        self.head_title.set_hexpand(True)
        self.head.set_size_request(-1, HEAD)

        self.chat = agentchat.Column()
        # while the agent works: a line saying so, with how long its turn has run and what it's at. It ends the chat, so
        # the text runs down to the box
        self.spin = Turning()
        self.working_label = label("Working", "am-working-text")
        self.working_label.set_hexpand(False)
        self.working_at = label("", "am-working-at", ellipsize=True)
        self.working_at.set_hexpand(True)
        slot = Gtk.CenterBox(center_widget=self.spin, css_classes=["chat-tool-icon"])   # (as wide as a step's: the words are in line)
        self.working = box(False, 10, slot, self.working_label, self.working_at, classes=("am-working",))
        self.working.set_opacity(0)
        self.queue_box = box(True, 8, classes=("am-queue",))   # your messages waiting for the turn to end: they end the chat
        self.queue_box.set_visible(False)
        self.queue_shown = None
        self.hurried = set()   # (thread, (text, its place in the queue)): "Send now" was pressed on it
        self.taking = set()    # the threads whose agent is giving back what it hasn't read ("Edit")
        self.chats = box(True, 0, self.chat, self.working, self.queue_box)   # (and the hidden ones: self.rooms)
        column = agentchat.Clamp(self.chats, COLUMN)
        self.chat_scroll = scrolled(column)
        self.chat_scroll.get_child().set_scroll_to_focus(False)   # focus landing on a picture took the chat up to it
        # kept at the newest message while you're there (it grows as the agent works); scrolled up, it stays put
        self.stick = True
        adj = self.chat_scroll.get_vadjustment()
        self.chat.follow(adj)
        self.glide = self.chat_scroll.glide
        # grown while you're at the end: follow it — once the layout is done (a value set while the chat is being
        # sized doesn't move it: the chat opened at its top), but before that frame is painted: from an idle callback
        # it came a frame late, and each new line flickered: the text lower, its last line in the edge's fade
        self.end_tick = 0
        self.behind = self.glides = False
        self.to_see = None   # what see() was asked to show, once it has its height
        self.chat_scroll.connect("realize", lambda w: w.get_frame_clock().connect_after("layout", self.laid_out))
        self.folding = 0   # steps sliding open or shut: the row you clicked stays where it is
        agentchat.folding = self.fold_moves
        agentchat.Mine.can_edit = staticmethod(self.can_edit)
        agentchat.Mine.resend = staticmethod(self.resend)
        agentchat.Mine.see = staticmethod(self.see)
        agentchat.Mine.changed = staticmethod(lambda item: self.changes(f"prompt:{item['n']}"))
        agentchat.PlanRow.open_plan = staticmethod(self.open_plan)
        agentchat.open_file = self.open_file
        adj.connect("changed", self.grew)
        self.keep_from_end = None   # older messages put over what you read: the place to keep, as distance from the end
        self.open_step = None   # the id of a step whose run was open
        self.made, self.make_tick = 0, 0   # all_items has its rows from here on; the rest between frames
        # (by where a wheel's click is going: on its first pixels away from the end it isn't there any more)
        adj.connect("value-changed", lambda a: setattr(self, "stick", self.glide.going() + a.get_page_size() >= a.get_upper() - 40))
        self.term = terminal()
        self.term.add_css_class("am-term")
        self.term_child = None
        self.stack = Gtk.Stack(hexpand=True, vexpand=True)
        self.latest_btn = button("Latest", lambda: self.glide.to(self.glide.end()), "am-latest", tooltip="To the newest message", icon="\uf063")
        self.latest_btn.set_halign(Gtk.Align.CENTER)
        self.latest_btn.set_valign(Gtk.Align.END)

        def far(a):
            on = a.get_upper() - a.get_value() - a.get_page_size() > a.get_page_size() / 2
            self.latest_btn.set_visible(on)
            self.spin.turn(not on and self.working.get_opacity() > 0)   # (out of view, it turned all the same)
        for signal in ("value-changed", "changed"):
            adj.connect(signal, far)
        far(adj)
        over = Gtk.Overlay(child=self.chat_scroll)
        over.add_overlay(self.latest_btn)
        self.blank = box(True, 14, classes=("am-blank",))   # a thread with nothing said in it: in the middle of the chat
        self.blank.set_halign(Gtk.Align.CENTER)
        self.blank.set_valign(Gtk.Align.CENTER)
        self.blank.set_can_target(False)
        self.blank.set_visible(False)
        over.add_overlay(self.blank)
        self.rail = agentchat.Rail(self, self.glide, over, COLUMN)
        self.finder = agentfind.Find(self)
        self.finder.set_halign(Gtk.Align.CENTER)
        self.finder.set_valign(Gtk.Align.START)
        over.add_overlay(self.finder)
        self.card = agentcard.Card(self, hide=self.toggle_card)
        self.card.set_halign(Gtk.Align.END)
        self.card.set_valign(Gtk.Align.START)
        self.card.set_visible(False)
        self.chat_scroll.get_hadjustment().connect("notify::page-size", lambda *_: GLib.idle_add(self.fit_card, priority=GLib.PRIORITY_HIGH))
        self.stack.add_named(over, "chat")
        self.stack.add_named(self.term, "term")
        home = scrolled(self.build_home())
        for a in (home.get_hadjustment(), home.get_vadjustment()):
            a.connect("notify::page-size", lambda *_: GLib.idle_add(self.fit_card, priority=GLib.PRIORITY_HIGH))
        self.stack.add_named(home, "home")
        self.ask_box = box(True, 0)
        self.work_since, self.work_tick = {}, 0
        self.composer = self.build_composer()
        # the project's terminals, right of the chat (Ctrl+`): their width dragged on the line between
        self.terms = Terms(lambda: self.project)
        self.plan = agentplan.PlanPane(self.answer_plan, self.close_plan, self.fill_plan, self.plan_screen,
                                       lib.read_state().get("app_plan_mode") or modes.usual_mode().replace("manual", "default"), lambda mode: lib.update_state(app_plan_mode=mode))
        self.plan.menu = self.menu
        self.plan.on_note, self.plan.on_again, self.again = self.note_plan, self.start_again, False   # again: one is being started
        self.plan.can_start = lambda: not self.again and (self.thread() or {}).get("state") not in ("working", "busy", "needs") or bool(self.plan_waits())
        self.plan.can_note = lambda: bool(self.current) and not self.side()
        self.plan.set_visible(False)
        # its files, in the same place (Ctrl+E)
        self.code = codepane.Code(self.say, self.menu, lambda: self.show_code(False), lambda on: self.stage.set_visible(not on),
                                  lib.read_state().get("app_code_sizes") or {}, lambda sizes: lib.update_state(app_code_sizes=sizes),
                                  lib.read_state().get("app_code_folders") or {}, lambda kept: lib.update_state(app_code_folders=kept))
        self.code.widen = lambda px: self.body.get_width() and self.set_share(min(self.shares["app_code_share"], 1 - px / self.body.get_width()))
        self.code.refit = self.fit_terms
        self.code.set_visible(False)
        self.beside = box(False, 0, self.terms, self.code, self.plan)   # one of them at a time
        self.beside.set_visible(False)
        for w in (self.terms, self.code, self.plan):
            w.set_hexpand(True)
        self.pages, self.page, self.page_tick, self.page_from = {}, None, 0, None   # Accounts, Settings
        self.page_css = set()
        # the questions, the queue and the box to write in share the chat's column, and stay with it: the
        # terminals are beside them all, the window's full height
        pages = Gtk.Overlay(child=self.stack)   # the card lies over the chat, and over a new thread's page
        pages.add_overlay(self.card)
        self.toast_in = pages   # messages lie over the chat's end, just above the box to write in
        self.left_run = agentbg.Strip(self.say, self.send, self.open_thread)
        self.asides = agentaside.Asides(self.ask_aside, self.close_asides)
        talk = box(True, 0, pages, agentchat.Clamp(self.left_run, COLUMN), agentchat.Clamp(self.asides, COLUMN), agentchat.Clamp(self.ask_box, COLUMN), agentchat.Clamp(self.composer, COLUMN),
                   agentchat.Clamp(self.closed, COLUMN))
        self.stack.set_vhomogeneous(False)
        self.stack.set_hhomogeneous(False)   # Accounts, once seen, kept the chat as wide as itself: no room for the terminals
        self.stack.connect("notify::visible-child-name", self.home_shown)
        self.stack.connect("notify::visible-child-name", lambda *_: self.fit_card())
        # a column of its own from the window's top, as the list is at the left: its tabs level with the head
        heads = Gtk.SizeGroup(mode=Gtk.SizeGroupMode.VERTICAL)
        heads.add_widget(self.head)
        heads.add_widget(self.terms.strip)
        heads.add_widget(self.code.strip)
        heads.add_widget(self.code.side_head)
        heads.add_widget(self.plan.strip)
        self.level = heads   # (kept: a size group nobody holds is gone)
        self.stage = box(True, 0, self.head, talk)
        self.body = Gtk.Paned(orientation=Gtk.Orientation.HORIZONTAL, start_child=self.stage, css_classes=["am-body"], end_child=self.beside,
                              resize_start_child=True, shrink_start_child=False, resize_end_child=True,
                              shrink_end_child=False, vexpand=True)
        self.terms.set_visible(False)
        st = lib.read_state()   # the chat's part of the width, beside the terminals and beside a plan
        self.shares = {"app_share": st.get("app_share") or TERMS_SHARE, "app_plan_share": st.get("app_plan_share") or PLAN_SHARE,
                       "app_code_share": st.get("app_code_share") or CODE_SHARE}
        self.dragging, self.drag_at = False, 0
        self.body.connect("notify::max-position", lambda *_: GLib.idle_add(self.fit_terms, priority=GLib.PRIORITY_HIGH))   # (before the next frame, not after a busy start)
        # the paned's own line is 1px, and a press right on it was lost: this strip over it is what you hold
        self.grip = box(False, 0, classes=("am-grip",))
        self.grip.set_size_request(GRIP, -1)
        self.grip.set_halign(Gtk.Align.START)
        self.grip.set_visible(False)
        self.grip.set_cursor_from_name("col-resize")
        self.body.connect("notify::position", self.place_grip)
        for w in (self.terms, self.code, self.plan, self.stage):
            w.connect("notify::visible", self.terms_shown)
        over = Gtk.Overlay(child=self.body, vexpand=True)
        over.add_overlay(self.grip)
        # (on what stays put: a gesture on the strip itself lost the pointer as the strip moved)
        drag = Gtk.GestureDrag(propagation_phase=Gtk.PropagationPhase.CAPTURE)
        drag.connect("drag-begin", self.grip_held)
        drag.connect("drag-update", self.grip_moved)
        drag.connect("drag-end", self.grip_left)
        over.add_controller(drag)
        twice = Gtk.GestureClick()
        twice.connect("pressed", lambda _g, n, *_: n == 2 and self.set_share(
            PLAN_SHARE if self.plan.get_visible() else CODE_SHARE if self.code.get_visible() else TERMS_SHARE))
        self.grip.add_controller(twice)
        self.main = box(True, 0, over, classes=("am-main",))
        self.main.set_hexpand(True)
        if MODERN:   # as uiframe.split: the list on the window; the chat, the terminals and a plan on one page beside it
            side.add_css_class("split-side")
            for c in ("win-card", "split-stage"):
                self.main.add_css_class(c)

        keys = Gtk.EventControllerKey()
        keys.connect("key-pressed", self.key_pressed)
        self.paint_view()
        self.wait_for("threads")   # before them it's "Open a project to start", over an empty list
        self.connect()
        self.show_home()
        self.watch_look()
        self.answer_calls()
        self.resume()
        atexit.register(self.keep_drafts)
        whole = box(False, 0, side, self.main)
        whole.add_controller(keys)   # the list's side too: the keys work wherever you are
        early = Gtk.EventControllerKey(propagation_phase=Gtk.PropagationPhase.CAPTURE)   # a terminal takes every key it's given
        early.connect("key-pressed", self.key_early)
        whole.add_controller(early)
        # the window opens ready to write in (GTK gives the keyboard to its first field, the search)
        whole.connect("map", lambda *_: GLib.timeout_add(
            120, lambda: (self.text if self.project else self.home_open).grab_focus() and False))
        return whole

    def build_composer(self):
        self.lifting = 0
        self.text = agentchat.Writing(wrap_mode=Gtk.WrapMode.WORD_CHAR, accepts_tab=False, hexpand=True)
        self.shots, self.files, self.caret = [], [], 0
        self.mark_tag = self.text.image   # [Image 1]
        self.text.get_buffer().connect("changed", lambda *_: self.typed())
        self.text.get_buffer().connect("notify::cursor-position", self.beside_mark)
        keys = Gtk.EventControllerKey()
        keys.connect("key-pressed", self.composer_key)
        self.text.add_controller(keys)
        focus = Gtk.EventControllerFocus()
        wrap = self.composer_box = box(True, 10, classes=("composer",))
        focus.connect("enter", lambda *_: wrap.add_css_class("focused"))
        focus.connect("leave", lambda *_: wrap.remove_css_class("focused"))
        self.text.add_controller(focus)
        def dropped(_d, files, *_at):
            wrap.remove_css_class("dropping")
            self.attach([f.get_path() for f in files.get_files()])
            return True
        for w in (self.text, wrap):   # files dropped anywhere in the box (the text would take one as its own words)
            drop = Gtk.DropTarget.new(Gdk.FileList, Gdk.DragAction.COPY)
            drop.connect("drop", dropped)
            w.add_controller(drop)
        drop.connect("enter", lambda *_: wrap.add_css_class("dropping") or self.typed() or Gdk.DragAction.COPY)
        drop.connect("leave", lambda *_: wrap.remove_css_class("dropping") or self.typed())
        # in the box, at the right: who gets it (a new thread's agent, a thread's model). Under the box: where (the
        # project, a worktree of its own) and as whom (the account), or how full the thread's context and limits are
        self.agent_pick = Pick(self.menu, "The agent", agent_mark)
        self.model_pick = Pick(lambda pick, _items: self.model_menu(pick), "The model")
        self.effort_pick = Pick(lambda pick, _items: self.effort_menu(pick), "How hard it thinks (effort)", Gauge)
        self.effort_pick.set_visible(False)
        self.models_unread = self.models_asked = False   # agy, opencode: their models not read yet; clicked open meanwhile
        self.effort_asked = False   # its list was clicked open before the levels were known
        self.effort, self.efforts, self.effort_unread = "", [], False   # the thread's level; its model's; opencode: not read yet
        self.project_pick = Pick(self.menu, "The project", project_mark)
        self.account_pick = Pick(lambda pick, _items: self.account_menu(pick, self.home_agent, pick.value, pick.choose), "The account", lambda _a: gtkkit.icon("\uf2bd", size=14))
        self.home_account = self.account_chosen = None   # chosen: (agent, account) you picked; else the default
        self.in_tree = False   # a new thread gets a worktree of its own, not the project's folder
        self.tree_pick = Pick(lambda pick, _items: self.tree_menu(pick), "", lambda new: gtkkit.icon("\uf067" if new else "\ue725", size=14))
        self.tree_pick.words.set_max_width_chars(34)   # (two repos, each with its branch)
        self.mode_pick = Pick(lambda pick, _items: self.mode_menu(pick), "", lambda m: gtkkit.icon(mode_words(self.mode_of(), m)[1], size=14))
        self.mode_pick.add_css_class("am-mode")
        self.mode_pick.set_focus_on_click(False)   # (you go on writing)
        self.mode, self.mode_key, self.mode_can = "", None, True
        self.mode_turn, self.mode_due = 0, 0   # (an answer to an earlier turn doesn't count; Shift+Tab waits for the next press)
        # a thread's: whose account, on which branch, what went wrong; at the right what's used up of its limits
        # and its context, each a small ring
        def chip(glyph):
            words = label("", "am-chip-words")
            words.set_ellipsize(Pango.EllipsizeMode.END)
            words.set_max_width_chars(22)
            return box(False, 6, gtkkit.icon(glyph, size=14), words), words
        inner, self.whose = chip("\uf2bd")
        self.whose_btn = Gtk.Button(child=inner, css_classes=["flat", "am-pick"], valign=Gtk.Align.CENTER,
                                    tooltip_text="Its account and its limits, and switching to another")
        inner.append(gtkkit.icon("\uf078", "am-pick-caret", size=11))
        self.whose_btn.connect("clicked", lambda b: self.thread_account(b))
        inner, self.on_branch = chip("\ue725")
        inner.append(gtkkit.icon("\uf078", "am-pick-caret", size=11))
        self.branch = Gtk.Button(child=inner, css_classes=["flat", "am-pick"], valign=Gtk.Align.CENTER)
        self.branch.connect("clicked", lambda b: agentcard.branch_menu(self, b))
        self.about = agentchat.readable(label("", "am-wrong"))
        inner, self.ctx_bar, self.ctx_label = self.meter("Context", Ring())
        self.ctx = self.meter_button(inner, lambda _b: self.details())
        self.ctx_cut = False   # no room for it
        self.usage_box = box(False, 4)   # its limits, a button each: the 5-hour one and the weekly
        gap = box(False, 0)
        gap.set_hexpand(True)
        self.strip = box(False, 4, self.project_pick, self.tree_pick, self.mode_pick, self.whose_btn, self.branch, self.about, gap, self.account_pick, self.usage_box, self.ctx,
                         classes=("am-strip",))
        self.send_btn = button("", self.send_text, "primary", "am-send", tooltip="Send (Enter)", icon="\uf062")
        self.stop_btn = button("", self.stop, "danger", "am-send", "am-stop", tooltip="Stop the agent (Esc)", icon="\U000f04db")   # in Send's place
        self.placeholder = label("", "am-placeholder", ellipsize=True)
        self.placeholder.set_valign(Gtk.Align.START)
        self.placeholder.set_can_target(False)
        # as tall as what's written, up to about fifteen lines, then it scrolls; expanded, most of the window. Its height is
        # set by fit_box: GTK's own (propagate_natural_height) stayed at the first lines' when more were pasted or typed
        grow = self.grow = gtkkit.gliding(Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER, child=self.text))
        self.big, self.box_tick, self.box_high, self.box_room = False, 0, 0, 0
        soon = lambda *_: GLib.idle_add(self.fit_box)   # (after GTK has measured the words)
        self.text.get_buffer().connect("changed", soon)
        grow.get_vadjustment().connect("notify::upper", soon)
        grow.get_hadjustment().connect("notify::page-size", soon)
        field = Gtk.Overlay(child=grow, css_classes=["am-field"])
        field.add_overlay(self.placeholder)
        away = Gtk.GestureClick()   # a click anywhere in the box writes in it
        away.connect("released", lambda *_: self.text.grab_focus())
        wrap.add_controller(away)
        # what goes with it: the images as pictures, the other files as small cards (many: the row scrolls)
        self.shot_row = box(False, 8, classes=("am-shots",))
        self.shot_room = Gtk.ScrolledWindow(vscrollbar_policy=Gtk.PolicyType.NEVER, child=self.shot_row, visible=False)
        wrap.append(self.shot_room)
        wrap.append(field)
        clip = button("", self.pick_files, "flat", "am-more", tooltip="Attach files or images (or paste one: Ctrl+V)",
                      icon="\uf0c6")
        space = box(False, 0)
        space.set_hexpand(True)
        self.styles = self.style_tools()   # expanded: what makes a list, bold…
        wrap.append(box(False, 6, clip, self.styles, space, self.agent_pick, self.model_pick, self.effort_pick, self.stop_btn, self.send_btn))
        self.agent_picked(self.home_agent)
        self.complete = agentcomplete.Completer(self.text, wrap, self.complete_context)
        # the strip never sets the chat's width: short of room the resets go, the meters' names, then the branch
        room = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.EXTERNAL, vscrollbar_policy=Gtk.PolicyType.NEVER, child=self.strip)
        self.strip_room = room.get_hadjustment()
        self.strip_room.connect("notify::page-size", lambda *_: GLib.idle_add(self.fit_strip))
        self.big_btn = button("", lambda: self.expand(not self.big), "flat", "am-more", "am-expand", icon="\U000f0293")
        self.big_btn.set_halign(Gtk.Align.END)
        self.big_btn.set_valign(Gtk.Align.START)
        self.big_btn.set_visible(False)
        self.big_said()
        over = Gtk.Overlay(child=wrap)
        over.add_overlay(self.big_btn)
        def shown(_w):
            soon()
            if not self.box_room:   # (the first time: from here on the window's own size too)
                self.box_room = 1
                over.get_native().get_surface().connect("layout", soon)
        over.connect("map", shown)
        return box(True, 0, over, room)

    def style_tools(self):
        """Buttons that write Markdown's marks round what's selected, or before its lines."""
        def tool(what, tip, *mark):
            b = button("", lambda: (self.text.style(*mark), self.text.grab_focus()), "flat", "am-more", "am-style", tooltip=tip)
            b.set_child(gtkkit.icon(what, size=15) if ord(what[0]) > 0xe000 else label(what, "am-style-" + what, xalign=.5))
            b.set_focus_on_click(False)
            return b
        row = box(False, 2, tool("B", "Bold", "**"), tool("I", "Italic", "*"), tool("\uf121", "Code (several lines: a block)", "`"),
                  tool("\uf03a", "List", "", "- "), tool("\uf10d", "Quote", "", "> "))
        row.set_visible(False)
        return row

    def big_said(self):
        self.big_btn.set_child(gtkkit.icon("\U000f0294" if self.big else "\U000f0293", size=15))
        self.big_btn.set_tooltip_text(f"{'Smaller again' if self.big else 'Expand'} ({self.keys.text('expand')})")

    def expand(self, on):
        """The box to write in takes most of the window, or is as tall as its words again."""
        if on != self.big:
            self.big = on
            self.big_said()
            self.styles.set_visible(on)
            self.fit_box(slide=True)
        self.text.grab_focus()

    def fit_box(self, slide=False):
        """The box's height: its words', up to a limit, or expanded. slide: on the way there, not at once."""
        if not self.grow.get_mapped() or self.grow.get_width() <= 1:
            return False
        words = self.text.measure(Gtk.Orientation.VERTICAL, self.grow.get_width())[1]
        line = self.text.get_iter_location(self.text.get_buffer().get_start_iter()).height + self.text.get_pixels_above_lines() + self.text.get_pixels_below_lines()
        # what it can take of the chat: together they're as tall whatever each has
        self.box_room = self.stack.get_height() + self.grow.get_height()
        small = max(min(words, BOX_HIGH, round(self.stage.get_height() * .4)), 1)   # (of what never changes with it: it comes back to the same)
        high = max(small, self.box_room - BOX_LEAVES) if self.big else small
        self.big_btn.set_visible(self.big or words > max(3 * line - 1, 52))   # (52: an empty box's)
        if high == self.box_high and not slide:
            return False
        self.box_high = high
        if self.box_tick and not slide:   # (on its way: step() goes for the new height)
            return False
        if self.box_tick:
            self.grow.remove_tick_callback(self.box_tick)
            self.box_tick = 0
        start, began = self.grow.get_height(), [0]
        def put(h):
            self.grow.set_size_request(-1, h)
        if not slide or not gtkkit.animations_on():
            put(high)
            return False
        def step(_w, clock):
            now = clock.get_frame_time() / 1000
            began[0] = began[0] or now
            part = min(1, (now - began[0]) / BOX_MS)
            put(round(start + (self.box_high - start) * (1 - (1 - part) ** 3)))
            if part < 1:
                return True
            self.box_tick = 0
            return False
        self.box_tick = self.grow.add_tick_callback(step)
        return False

    def fit_strip(self):
        room = self.strip_room.get_page_size()
        meters = [self.ctx.get_child()]
        w = self.usage_box.get_first_child()
        while w:
            meters.append(w.get_child())
            w = w.get_next_sibling()
        names = [m.get_first_child().get_next_sibling() for m in meters]
        branch = bool(self.thread() and self.on_branch.get_text())   # (the card says it too: shown here all the same)
        backs = [w for m in meters[1:] if (w := m.get_last_child()).has_css_class("am-meter-name")]
        steps = ((True, True, True, True), (False, True, True, True), (False, False, True, True), (False, False, False, True),
                 (False, False, False, False))
        known = self.ctx.get_visible() or self.ctx_cut
        for with_back, with_names, with_branch, with_ctx in steps:
            for w in backs:
                w.set_visible(with_back)
            for w in names:
                w.set_visible(with_names)
            self.branch.set_visible(branch and with_branch)
            self.ctx.set_visible(known and with_ctx)
            self.ctx_cut = known and not with_ctx
            if room <= 1 or self.strip.measure(Gtk.Orientation.HORIZONTAL, -1)[1] <= room:
                break
        return False

    def draft_key(self):
        return self.current or f"new {self.project}"

    def written(self):
        """What would be sent: the files' paths, then the words (a /command first: it's only one there), an image's
        path where its [Image 1] is."""
        words, marks, _ = self.shot_marks()
        words = agentchat.put_images(words, [(a, b, self.shots[n - 1]) for a, b, n in marks])
        paths = [agentchat.quoted(p) for p in self.files]
        return " ".join([words.rstrip(), *paths] if words.startswith("/") and paths else paths + ([words] if words else []))

    def write(self, text):
        self.files, words = agentchat.split_files(agentchat.place_images(text, always=True)[1])
        self.shots = []
        buf = self.text.get_buffer()
        buf.set_text("")
        paths, at = agentchat.image_spans(text), 0
        paths = list(dict.fromkeys(p for _, _, p in paths))
        for m in agentchat.MARK.finditer(words) if paths else ():
            if int(m[1]) <= len(paths):
                buf.insert(buf.get_end_iter(), words[at:m.start()])
                self.put_mark(paths[int(m[1]) - 1], buf.get_end_iter())
                at = m.end()
        buf.insert(buf.get_end_iter(), words[at:])
        self.paint_shots()

    def shot_marks(self):
        """(the words, [(start, end, n)] of the images' marks in them, [(start, end)] of what's left of a mark cut into)"""
        buf = self.text.get_buffer()
        words, marks, broken = buf.get_text(buf.get_start_iter(), buf.get_end_iter(), False), [], []
        it = buf.get_start_iter()
        while not it.is_end():
            a = it.get_offset()
            marked = it.has_tag(self.mark_tag)
            if not it.forward_to_tag_toggle(self.mark_tag):
                it = buf.get_end_iter()
            if not marked:
                continue
            end = it.get_offset()
            for m in agentchat.MARK.finditer(words, a, end):
                if not 0 < int(m[1]) <= len(self.shots):
                    continue
                if m.start() > a:
                    broken.append((a, m.start()))
                marks.append((m.start(), m.end(), int(m[1])))
                a = m.end()
            if a < end:
                broken.append((a, end))
        return words, marks, broken

    def put_mark(self, path, it):
        """[Image 1] at a place in the words: the image is there for the agent too."""
        if path not in self.shots:
            self.shots.append(path)
        self.text.put_mark(it, self.shots.index(path) + 1)

    def lift_images(self):
        """An image's path in the box (dropped, pasted or typed) becomes its mark, with the picture over the words. The
        marks are whole or gone, the pictures those that have one, numbered as they come in the words."""
        self.lifting = 0
        buf = self.text.get_buffer()
        words, _, broken = self.shot_marks()
        cuts = [(a, b, None) for a, b in broken] + agentchat.image_spans(words)
        for a, b, path in sorted(cuts, key=lambda c: c[0], reverse=True):
            buf.delete(buf.get_iter_at_offset(a), buf.get_iter_at_offset(b))
            if path:
                self.put_mark(path, buf.get_iter_at_offset(a))
        marks = self.shot_marks()[1]
        order = list(dict.fromkeys(n for _, _, n in marks))
        for a, b, n in reversed(marks):
            if order.index(n) + 1 != n:
                buf.delete(buf.get_iter_at_offset(a), buf.get_iter_at_offset(b))
                self.text.put_mark(buf.get_iter_at_offset(a), order.index(n) + 1)
        self.shots = [self.shots[n - 1] for n in order]
        if self.lifting:   # (its own changes)
            GLib.source_remove(self.lifting)
            self.lifting = 0
        self.paint_shots()
        return False

    def beside_mark(self, *_):
        """The caret goes over a mark, not into it."""
        buf = self.text.get_buffer()
        at, was = buf.props.cursor_position, self.caret
        self.caret = at
        if not buf.get_has_selection():
            for a, b, _n in self.shot_marks()[1]:
                if a < at < b:
                    self.caret = a if was >= b else b if was <= a else a if at - a < b - at else b
                    buf.place_cursor(buf.get_iter_at_offset(self.caret))
                    break

    def paint_shots(self):
        gtkkit.clear(self.shot_row)
        for n, p in enumerate(self.shots, 1):
            shot = agentchat.numbered(agentchat.picture(p, 150, 72) or label(os.path.basename(p), "am-sub"), n)
            off = button("", lambda p=p: self.drop_shot(p), "am-shot-off", tooltip="Take it out", icon="\uf00d")
            off.set_halign(Gtk.Align.END)
            off.set_valign(Gtk.Align.START)
            over = Gtk.Overlay(child=shot, valign=Gtk.Align.CENTER)
            over.add_overlay(off)
            self.shot_row.append(over)
        for p in self.files:
            off = button("", lambda p=p: self.drop_shot(p), "flat", "am-file-off", tooltip="Take it out", icon="\uf00d")
            # (its middle left out when long, so the card is as wide as its words and the kind of file still shows)
            name, where = (w if len(w) <= 28 else w[:15] + "\u2026" + w[-12:] for w in (
                os.path.basename(p.rstrip("/")) or p, agentpickgui.tilde(os.path.dirname(p.rstrip("/")))))
            card = box(False, 8, gtkkit.icon("\uf07b" if os.path.isdir(p) else "\uf15b", size=16), box(True, 0, label(name, "am-file-name"), label(where, "am-file-where")), off,
                       classes=("am-file",))
            card.set_valign(Gtk.Align.CENTER)
            card.set_hexpand(False)
            card.set_tooltip_text(p)
            self.shot_row.append(card)
        self.shot_room.set_visible(bool(self.shots or self.files))
        self.typed()

    def drop_shot(self, path):
        if path in self.shots:
            buf, out = self.text.get_buffer(), self.shots.index(path) + 1
            for a, b, n in reversed(self.shot_marks()[1]):
                if n == out:
                    end = buf.get_iter_at_offset(b)
                    if end.get_char() == " ":
                        end.forward_char()
                    buf.delete(buf.get_iter_at_offset(a), end)
            self.lift_images()
        else:
            self.files.remove(path)
            self.paint_shots()
        self.text.grab_focus()

    def swap_draft(self, was):
        """Each thread (and each project's new one) keeps what you were writing in it: left in the box, it
        would go to whichever agent you looked at next."""
        now = self.draft_key()
        if was != now:
            self.drafts[was] = self.written()
            self.write(self.drafts.pop(now, ""))

    def old_drafts(self, use=True):
        """What the last window left unsent (closed, or the PC went off): each in its thread's box again."""
        try:
            with open(DRAFTS) as f:
                self.kept_drafts = {k: [str(text), at] for k, (text, at) in json.load(f).items() if time.time() - at < DRAFT_DAYS * 86400}
        except (OSError, ValueError, TypeError, AttributeError):
            self.kept_drafts = {}
        if use:
            self.drafts = {k: text for k, (text, _at) in self.kept_drafts.items()}
            self.write(self.drafts.pop(self.shown_draft, ""))
            self.mark_drafts()

    def drafts_soon(self):
        if not self.draft_tick:
            self.draft_tick = GLib.timeout_add(700, self.keep_drafts)

    def keep_drafts(self):
        """On disk, only you can read it: a moment after you stop at a key, and as the window ends (atexit: no widget is
        asked then)."""
        if self.draft_tick:
            GLib.source_remove(self.draft_tick)
            self.draft_tick = 0
        now = {k: text for k, text in {**self.drafts, self.shown_draft: self.in_box}.items() if text.strip()}
        if now == {k: text for k, (text, _at) in self.kept_drafts.items()}:
            return False
        self.kept_drafts = {k: self.kept_drafts[k] if self.kept_drafts.get(k, [None])[0] == text else [text, time.time()] for k, text in now.items()}
        try:
            os.makedirs(os.path.dirname(DRAFTS), exist_ok=True)
            with open(os.open(DRAFTS + ".new", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as f:
                json.dump(self.kept_drafts, f)
            os.replace(DRAFTS + ".new", DRAFTS)
        except OSError:
            pass   # (a full disk: they're still in this window)
        return False

    def mark_drafts(self):
        """The list marks the threads with something unsent; the one shown has it in the box."""
        if {k for k, text in self.drafts.items() if text.strip()} != self.drafted:
            GLib.idle_add(lambda: self.paint_side() and False)

    def drop_draft(self, name):
        """A closed thread's: its name may go to a new one."""
        if self.drafts.pop(name, None):
            self.drafts_soon()

    def typed(self):
        """The box changed: its placeholder, and Send or (nothing written, the agent working) Stop."""
        self.in_box = self.written()
        empty = not self.in_box
        self.drafts_soon()
        buf = self.text.get_buffer()
        words, marks, broken = self.shot_marks()
        if not self.lifting and (broken or agentchat.image_spans(words)
                                 or list(dict.fromkeys(n for _, _, n in marks)) != list(range(1, len(self.shots) + 1))):
            self.lifting = GLib.idle_add(self.lift_images)
        t = self.thread()
        first, begun = self.ask_box.get_first_child(), False
        if empty and first and first.waits:
            first.waits = False
            begun = bool(self.answering() and first.words())
            if begun:   # (the message is gone: the answer you had begun, not nothing)
                GLib.idle_add(lambda: self.answering() is first and self.load_words(first) and False)
        asked = self.answering()
        if asked and not begun and not self.filling:
            asked.wrote(self.in_box.strip())
        if empty and not first and not self.turning and self.message and self.message[0] == self.current:
            GLib.idle_add(self.message_back)   # (the question went, unanswered)
        self.placeholder.set_visible(not words)
        self.placeholder.set_text("Drop to attach" if self.composer_box.has_css_class("dropping") else ("Check your answers above, then Enter sends them" if asked.todo() is None else "Enter goes to the question you haven't answered") if asked and asked.reviewing() else "Choose one above" if asked and asked.ask.get("must") else "Write your answer, then Enter" if asked and (asked.penning or len(asked.choices) < 2) else "Choose above, or write your own answer" if asked else "Answer its question above first" if self.screen_asks() else
                                  "Review the plan, or write what to change" if self.current and (self.plan_waits() or {}).get("via") in ("hook", "codex") else "" if not (t or self.project) else "Ask anything, @ files, / commands" if not t or self.blank.get_visible() and not t.get("side") else
                                  "Add to it while it works\u2026" if t["state"] == "working" else
                                  "Ask for a follow-up, @ files" if t.get("side") else "Ask for a follow-up, @ files, / commands")
        stop = bool(t and t["state"] == "working" and empty and not asked)
        self.stop_btn.set_visible(stop)
        self.send_btn.set_visible(not stop)
        self.send_btn.set_sensitive(not empty)

    def complete_context(self):
        """(agent, project, its account's folder) for the composer's / and @ suggestions."""
        t = self.thread()
        harness = t["harness"] if t else self.home_agent
        account = (t or {}).get("account") or self.home_account or "main"
        folder = lib.account_dir(harness, account) if harness == "claude" and account != "main" else None
        return harness, (t or {}).get("project") or self.project, folder

    def agent_picked(self, harness):
        self.home_agent = harness
        self.typed()
        if not getattr(self, "current", None):
            self.paint_mode(None)
        names = lib.accounts(harness)
        kept = self.account_chosen if self.account_chosen in [(harness, a) for a in names] else None
        self.home_account = kept[1] if kept else lib.default_account(harness)   # yours, also after another project
        self.agent_pick.fill(lib.installed_harnesses(), harness, self.agent_picked)
        self.account_pick.fill([(a, lib.account_label(harness, a)) for a in names], self.home_account,
                               self.choose_account)
        self.account_pick.set_visible(not getattr(self, "current", None) and bool(names))
        if not getattr(self, "current", None):
            self.paint_start_model()
        if getattr(self, "card", None):   # (an account brings MCP servers of its own)
            self.paint_activity()

    def thread_account(self, anchor):
        """The shown thread's account: the menu of them, a choice puts the thread on it (the same conversation, its agent
        started again there; not in the middle of a turn)."""
        t = self.thread()
        if not t:
            return
        name = t["name"]
        def move(account):
            now = next((x for x in self.threads if x["name"] == name), None)   # (it may have started since the menu opened)
            err = f"{name} is working: switch it once it stops" if now and now["state"] == "working" else lib.switch_refusal(name)
            if err:
                return self.say(err, "bad", 6)
            subprocess.Popen([AGENTMUX, "account", "switch", name, account], start_new_session=True,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            self.say(f"Going on on {lib.account_label(t['harness'], account)}\u2026", "ok", 6)
        self.account_menu(anchor, t["harness"], t["account"] or "main", move,
                          "It's working: switch it once it stops" if t["state"] == "working" else "")

    def account_menu(self, pick, harness, value, choose, busy=""):
        """The accounts, each with a bar per limit of its plan. What they all are of (agy: a week) is said once, at the top.
        busy: why none can be chosen now."""
        pop = Gtk.Popover(css_classes=["am-menu", "am-models", "am-accounts"], has_arrow=False)
        # the columns' names, once: under each account only the numbers
        of, back = label("", "am-models-head", xalign=1.0), label("Resets", "am-models-head", "am-resets", xalign=1.0)
        head = box(False, 6, label("Account", "am-models-head"), of, back, classes=("am-models-top",))
        head.get_first_child().set_hexpand(True)
        rows, limits, seen = box(True, 2, head), {}, {}
        ends = Gtk.SizeGroup(mode=Gtk.SizeGroupMode.HORIZONTAL)
        ends.add_widget(back)
        names = Gtk.SizeGroup(mode=Gtk.SizeGroupMode.HORIZONTAL)   # (the bars of them all in one column)
        spans = {"weekly": "Week", "monthly": "Month"}
        order = ["5-hour", "Week"]
        def today(w, start):
            """The day's part of that limit, to make it last to its reset, and how much of it is used."""
            share, used, _then = agentpickgui.budget(w[1], w[2], start)
            line, bar, words = self.meter("Today")
            line.add_css_class("am-today")   # (a part of the week over it: quieter)
            names.add_widget(line.get_first_child())
            self.fill_meter(bar, words, 100 * used / share)
            bar.set_hexpand(True)
            words.set_text(agentpickgui.points(used))
            words.set_width_chars(4)
            whole = label(f"of {agentpickgui.points(share)}", "am-resets", xalign=1.0)
            ends.add_widget(whole)
            line.append(whole)
            line.set_tooltip_text(f"Used today, of the {agentpickgui.points(share)} a day that makes it last until it resets")
            return line
        def paint(account):
            """That account's limits read; every bar drawn (the words over them depend on them all)."""
            seen[account] = self.limits_of(harness, account)
            wins = {a: [(*w[0].rpartition(" \u00b7 ")[::2], w) for w in ws] for a, ws in seen.items()}   # (agy: one per kind of model)
            every = {spans.get(span, span) for ws in wins.values() for _g, span, _w in ws}
            one = len(every) == 1 and all(g for ws in wins.values() for g, _s, _w in ws)
            of.set_text(f"Used this {next(iter(every)).lower()}" if one and every <= {"Week", "Month"} else "Used" if every else "")
            back.set_visible(any(w[2] for ws in wins.values() for _g, _s, w in ws))
            for a, ws in wins.items():
                gtkkit.clear(limits[a])
                ws = [(g if one else " \u00b7 ".join(x for x in (g, spans.get(span, span)) if x), w) for g, span, w in ws]
                for name, w in sorted(ws, key=lambda x: order.index(x[0]) if x[0] in order else 9):
                    line, bar, words = self.meter(name)
                    names.add_widget(line.get_first_child())
                    self.fill_meter(bar, words, w[1])
                    bar.set_hexpand(True)
                    words.set_width_chars(4)
                    (line.remove_css_class if w[1] >= .5 else line.add_css_class)("none")
                    when = agentpickgui.until(w[2]) if w[2] else ""
                    again = label(when.rpartition(" \u00b7 ")[2] if when else "", "am-resets", xalign=1.0)
                    ends.add_widget(again)
                    line.append(again)
                    line.set_tooltip_text(f"Resets {when}" if when else None)
                    limits[a].append(line)
                    if not one and w[0] in ("weekly", "monthly") and w[2] and w[1] < 99.95:   # (agy's, by model: on its page)
                        limits[a].append(today(w, self.today_of(harness, a).get(w[0])))
                if not ws and not out[a]:
                    limits[a].append(label("Its limits show after its first use", "am-model-says"))
                limits[a].set_visible(not out[a])
        out = {a: harness == "agy" and a != "main" and not lib.agy_who(a) for a in lib.accounts(harness)}
        for account in out:
            name, chosen = lib.account_label(harness, account), account == value
            limits[account] = box(True, 4, classes=("am-limits",))
            first = box(False, 8, gtkkit.icon("\uf2bd", "am-account-icon", size=16), label(name, "am-model-name", ellipsize=True))
            if out[account]:   # (nothing starts there: a click is the way to sign in)
                first.append(label("Sign in\u2026", "am-model-says"))
            elif chosen:
                first.append(gtkkit.icon("\uf00c", "am-tick", size=14))
            if limits and account != next(iter(limits)):
                rows.append(box(False, 0, classes=("am-menu-line",)))
            b = Gtk.Button(child=box(True, 6, first, limits[account]), css_classes=["flat", "am-menu-item", "am-model", "am-account",
                           *(["chosen"] if chosen else []), *(["out"] if out[account] else [])])
            b.connect("clicked", lambda *_, a=account: (pop.popdown(), self.accounts() if out[a] else a != value and choose(a)))
            b.set_sensitive(not busy or chosen or out[account])
            rows.append(b)
        for account in limits:
            seen[account] = []
        for account in limits:
            paint(account)
        if busy:
            rows.append(label(busy, "am-models-note"))
        rows.append(box(False, 0, classes=("am-menu-line",)))
        b = Gtk.Button(child=box(False, 8, gtkkit.icon("\uf013", size=14), label("Manage accounts\u2026", "am-model-name")),
                       css_classes=["flat", "am-menu-item", "am-model"])
        b.connect("clicked", lambda *_: (pop.popdown(), self.accounts()))
        rows.append(b)
        pop.set_child(rows)
        pop.set_parent(pick)
        # clear of the button, on the side with the room for it
        ok, at = pick.compute_point(self.body, Graphene.Point().init(0, pick.get_height()))
        below = not ok or self.body.get_height() - at.y > rows.measure(Gtk.Orientation.VERTICAL, -1)[1] + 24
        pop.set_position(Gtk.PositionType.BOTTOM if below else Gtk.PositionType.TOP)
        pop.set_offset(0, 6 if below else -6)
        gone = []
        pop.connect("closed", lambda p: (gone.append(1), GLib.idle_add(lambda: p.unparent() and False)))
        pop.popup()
        # read anew when they're old, off the main loop (Claude's in use are new already: its threads' answers bring them)
        old = [a for a in limits if time.time() - self.asked_usage.get((harness, a), 0) > 300
               and not (harness == "claude" and time.time() - lib.account_usage(harness, a).get("at", 0) < lib.CLAUDE_USAGE_EVERY)]
        def fresh():
            for account in old:   # one after the other: they keep their readings in one file
                try:
                    lib.account_usage(harness, account, live=True)
                except Exception:
                    continue
                GLib.idle_add(lambda a=account: (self.usage_seen.pop((harness, a), None), gone or paint(a)) and False)
        if old:
            self.asked_usage.update({(harness, a): time.time() for a in old})
            threading.Thread(target=fresh, daemon=True).start()

    @staticmethod
    def limits_of(harness, account):
        try:
            return [w for w in lib.account_usage(harness, account).get("windows") or [] if w[1] is not None]
        except Exception:
            return []

    @staticmethod
    def today_of(harness, account):
        """Where its limits stood as today began (lib.day_start)."""
        try:
            return lib.account_usage(harness, account).get("today") or {}
        except Exception:
            return {}

    def choose_account(self, account):
        self.home_account, self.account_chosen = account, (self.home_agent, account)
        self.paint_start_model()
        self.paint_activity()

    def build_home(self):
        self.home_title = label("", "am-home-title")
        self.home_name = label("", "am-home-title", "am-home-project")
        self.home_name.set_ellipsize(Pango.EllipsizeMode.END)
        self.home_project = Gtk.Button(child=self.home_name, css_classes=["flat", "am-home-btn"], tooltip_text="Another project")
        self.home_project.connect("clicked", lambda b: self.menu(b, self.project_pick.items()))
        self.home_mark = label("?", "am-home-title")
        self.home_sub = label("A project is a folder your agents work in.", "am-sub", xalign=0.5)
        self.home_open = button("Open project", self.open_project, "primary", icon="\uf07c", tooltip="Ctrl+O")
        self.home_open.set_halign(Gtk.Align.CENTER)
        self.tipped = [(self.new_btn, "New thread", "new"),
                       (self.open_btn, "Open a folder as a project", "open"), (self.term_btn, "The agent's own screen", "screen"),
                       (self.terms_btn, "The project's terminals", "terminals"), (self.code_btn, "The project's files", "code"), (self.info_btn, "Details", "details"),
                       (self.card_btn, "The card: branch, commit, changes", "card"),
                       (self.diff_btn, "Changes: what each prompt changed", "changes"), (self.home_open, "Open a folder as a project", "open")]
        self.keys.changed = self.tips
        self.tips()
        title = box(False, 0, self.home_title, self.home_project, self.home_mark)
        title.set_halign(Gtk.Align.CENTER)
        page = box(True, 10, title, self.home_sub, self.home_open, classes=("am-home",))
        page.set_valign(Gtk.Align.END)
        self.closed_all = ""   # the project whose closed threads are all shown
        self.closed = box(True, 2, classes=("am-closed",))   # the project's closed threads, to reopen: under the box
        self.closed.set_vexpand(True)
        return page

    def home_shown(self, *_):
        """The closed threads are only a new thread's page's."""
        home = self.stack.get_visible_child_name() == "home"
        self.closed.set_visible(home)

    def fill_projects(self):
        there = self.projects + [p for p in [self.project] if p and p not in self.projects]   # (an archived one, or one opened just now)
        self.project_pick.fill([(p, lib.project_name(p)) for p in there], self.project, self.pick_project,
                               [("", None, None), ("\uf07c", "Open a project\u2026", self.open_project)])

    def pick_project(self, path):
        self.new_in(path)

    def paint_closed(self):
        """The project's closed threads (agentmux's archive, newest first): each reopens its conversation."""
        while self.closed.get_first_child():
            self.closed.remove(self.closed.get_first_child())
        items = lib.archived(self.project) if self.project else []
        if not items:
            return
        head = box(False, 0, label("Recently closed", "am-closed-head"), classes=("am-closed-top",))
        head.get_first_child().set_hexpand(True)
        every = self.closed_all == self.project   # all of them, until you go to another project
        if len(items) > CLOSED_FEW:
            head.append(button("Show less" if every else f"Show all {len(items)}", self.more_closed, "flat", "am-closed-more"))
        self.closed.append(head)
        rows = box(True, 0)
        for a in items if every else items[:CLOSED_FEW]:
            title = label(a.get("title") or "Untitled thread", "am-closed-title", ellipsize=True)
            title.set_hexpand(True)
            aged, again = label(ago(a.get("closed", 0)), "am-closed-age", xalign=1.0), label("Reopen", "am-closed-again", xalign=1.0)
            end = Gtk.Overlay(child=again)   # (pointed at, its age makes way for what a click does)
            end.add_overlay(aged)
            mark = agent_mark(a["harness"])
            mark.set_valign(Gtk.Align.CENTER)
            b = Gtk.Button(child=box(False, 10, mark, title, end), css_classes=["flat", "am-closed-row"],
                           tooltip_text=f"{a.get('title') or 'Untitled thread'}\n{harness_name(a['harness'])} \u00b7 closed {ago(a.get('closed', 0))} ago")
            b.connect("clicked", lambda _b, sid=a["id"]: self.reopen(sid))
            rows.append(b)
        if every:
            rows = scrolled(rows)
            rows.set_max_content_height(CLOSED_HIGH)
            rows.set_propagate_natural_height(True)
            rows.set_vexpand(False)
        self.closed.append(rows)

    def more_closed(self):
        self.closed_all = "" if self.closed_all == self.project else self.project
        self.paint_closed()

    def reopen(self, sid):
        """Back as a thread, by agentmux itself (in its project, on its account and worktree)."""
        subprocess.Popen([AGENTMUX, "reopen", sid], start_new_session=True, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL)
        self.say("Reopening…", "ok", 4)
        GLib.timeout_add(600, lambda: self.paint_closed() and False)

    # ---- the left: projects and threads ----------------------------------------------------------
    def searched(self, text):
        self.query = text.strip().lower()
        self.folded_now.clear()
        self.paint_side()

    def set_view(self, **kw):
        """The filter or the sort, kept for next time (state "app_view")."""
        for k, v in kw.items():
            setattr(self, {"project": "only"}.get(k, k), v)
        self.folded_now.clear()
        lib.update_state(app_view={"filter": self.filter, "sort": self.sort, "project": self.only})
        self.paint_view()
        self.paint_side()

    def paint_view(self):
        on = [lib.project_name(self.only)] * bool(self.only) + [dict(FILTERS)[self.filter]] * (self.filter != "all")
        self.chip.set_visible(bool(on))
        self.chip.set_label(" \u00b7 ".join(on) + "  \u00d7")
        (self.view_btn.add_css_class if on else self.view_btn.remove_css_class)("on")

    def view_menu(self):
        """What the list shows, and how many threads each filter has; the projects (each with its own menu) and the order
        are a page beside it."""
        pop = Gtk.Popover(css_classes=["am-menu", "am-view-menu"], has_arrow=False)
        pages = Gtk.Stack(transition_type=Gtk.StackTransitionType.SLIDE_LEFT_RIGHT, transition_duration=180, vhomogeneous=False,
                          interpolate_size=True)

        def line(mark, text, fn, *after, on=None, classes=()):
            """on: whether it's the chosen one of its group (None: not a choice)."""
            slot = Gtk.CenterBox(center_widget=mark if isinstance(mark, Gtk.Widget) else gtkkit.icon(mark, "am-view-icon", size=15))
            slot.set_size_request(20, -1)
            words = label(text, ellipsize=True)
            words.set_hexpand(True)
            if on is not None:   # (its room kept: the counts stay in one column)
                tick = gtkkit.icon("\uf00c", "am-tick", size=13)
                tick.set_opacity(1 if on else 0)
                after = (*after, tick)
            b = Gtk.Button(child=box(False, 8, slot, words, *after), css_classes=["flat", "am-menu-item", *(["chosen"] if on else []), *classes])
            b.connect("clicked", lambda *_: fn())
            return b

        def choose(**kw):
            pop.popdown()
            self.set_view(**kw)
        count = lambda n: label(str(n) if n else "", "am-count")
        rule = lambda: box(False, 0, classes=("am-menu-line",))
        go = lambda page: lambda: pages.set_visible_child_name(page)
        go_on = lambda: gtkkit.icon("\uf054", "am-caret", size=11)
        back = lambda text: line(gtkkit.icon("\uf060", "am-caret", size=13), text, go("first"), classes=("am-view-back",))
        agents = [t for t in self.threads if t["kind"] == "agent" and t["project"] in self.every]
        first = box(True, 2, line(project_mark(self.only) if self.only else "\uf07b", lib.project_name(self.only) if self.only else "All projects",
                                  go("projects"), go_on()),
                    line("\uf1de", "Order", go("order"), label(dict(SORTS)[self.sort], "am-count"), go_on()), rule())
        for v, text in FILTERS:
            if v == "pinned":   # what a thread is, after what it's up to
                first.append(rule())
            n = sum(self.matches(t, v) for t in agents)
            if v == "archived":   # (a project with no thread counts too)
                n += sum(not any(t["project"] == p for t in agents) for p in self.archived if not self.only or p == self.only)
            first.append(line(FILTER_GLYPH[v], text, lambda v=v: choose(filter=v), count(n), on=v == self.filter,
                              classes=(f"am-said-{v}",) if n else ("none",)))
            first.get_last_child().set_tooltip_text(FILTER_TIP.get(v))
        if len(heads := self.project_heads()) > 1:
            shut = not all(h.folded for h in heads)
            first.append(rule())
            first.append(line("\U000f0294" if shut else "\U000f0293", "Fold all projects" if shut else "Unfold all projects",
                              lambda: (pop.popdown(), self.fold_projects(shut))))
        order = box(True, 2, back("Order"), rule(),
                    *(line(SORT_GLYPH[v], text, lambda v=v: choose(sort=v), on=v == self.sort) for v, text in SORTS))
        there = box(True, 2, back("Projects"), rule(), line("\uf07b", "All projects", lambda: choose(project=""), on=not self.only))
        for p in self.projects:
            b = line(project_mark(p), lib.project_name(p), lambda p=p: choose(project=p), count(sum(t["project"] == p for t in agents)),
                     on=p == self.only)
            b.set_hexpand(True)
            more = button("", lambda p=p: (pop.popdown(), GLib.timeout_add(180, lambda: self.project_menu(p, self.view_btn) and False)),
                          "flat", "am-more", tooltip=f"{lib.project_name(p)}: new thread, terminals, move, close", icon="\uf141")
            more.set_valign(Gtk.Align.CENTER)
            there.append(box(False, 2, b, more))
        for name, page in (("first", first), ("projects", there), ("order", order)):
            page.set_valign(Gtk.Align.START)
            pages.add_named(page, name)
        pop.set_child(pages)
        pop.set_parent(self.view_btn)
        pop.connect("closed", lambda p: GLib.idle_add(lambda: p.unparent() and False))
        self.view_pop, self.view_pages = pop, pages
        pop.popup()

    def waiting(self):
        """The threads that need you, as the list orders them."""
        asked = {a["thread"] for a in self.asks.values()}
        return [t["name"] for p in self.projects + self.archived for t in self.threads
                if t["project"] == p and t["kind"] == "agent" and (t["name"] in asked or t["state"] == "needs" or t.get("plan"))]

    def show_keys(self):
        k = self.keys.text
        groups = [[("\uf14b", "New thread", k("new")), ("\U000f0257", "Open a project", k("open")), ("\uf002", "Search threads", k("search")), ("\uf002", "Find in the conversation", k("find")),
                   ("\uf0ec", "Previous \u00b7 next thread", k("previous"), k("next")), ("\uf071", "Next that needs you", k("needs"))],
                  [("\U000f048a", "Send \u00b7 new line", "Enter", "Shift+Enter"), ("\uf0e2", "Your last message again", "\u2191"),
                   ("\uf04d", "Stop the agent", "Esc"), ("\U000f0498", "Allow \u00b7 deny", "Alt+Y", "Alt+N"),
                   ("\U000f0369", "Answer a question", "Alt+1\u20269")],
                  [("\uea85", "Terminals", k("terminals")), ("\uf121", "Files", k("code")), ("\uf2d0", "The agent\u2019s screen", k("screen")), ("\uf440", "Changes", k("changes")),
                   ("\uf15c", "Details", k("details")), ("\ue725", "Branch card", k("card"))]]

        def line(glyph, what, *after):
            slot = Gtk.CenterBox(center_widget=gtkkit.icon(glyph, "am-view-icon", size=15))
            slot.set_size_request(20, -1)
            name = label(what, "am-keys-what")
            name.set_hexpand(True)
            for w in after:   # (a cap is as tall as its key, not its row)
                w.set_valign(Gtk.Align.CENTER)
            return box(False, 8, slot, name, box(False, 4, *after))
        grid = box(True, 2)
        for rows in groups:   # the list, what you write, the thread that's open
            for glyph, what, *caps in rows:
                row = line(glyph, what, *(label(c.replace("Up", "\u2191").replace("Down", "\u2193"), "am-key") for c in caps))
                row.add_css_class("am-keys-row")
                grid.append(row)
            grid.append(box(False, 0, classes=("am-menu-line",)))
        change = Gtk.Button(child=line("\uf013", "Change shortcuts", gtkkit.icon("\uf054", "am-caret", size=11)), css_classes=["flat", "am-menu-item"])
        change.connect("clicked", lambda *_: (pop.popdown(), self.shortcuts()))
        grid.append(change)
        # from its button to the right: centred on it, it was pushed against the window's side
        pop = Gtk.Popover(child=grid, css_classes=["am-menu", "am-view-menu", "am-keys"], has_arrow=False, position=Gtk.PositionType.TOP, halign=Gtk.Align.START)
        pop.set_offset(0, -6)
        self.keys_pop = pop
        pop.set_parent(self.keys_btn)
        pop.connect("closed", lambda p: GLib.idle_add(lambda: p.unparent() and False))
        pop.popup()

    def shortcuts(self):
        self.settings()
        page = self.pages["settings"]
        page.side.select_row(page.rows["keys"])

    def at_work(self):
        """The threads at work, those that need you left out (they have their own button), as the list orders them;
        after each, the agents it started that work (whatever turns in the list is counted)."""
        needs, out = self.waiting(), []
        for t in (t for p in self.projects + self.archived for t in self.threads if t["project"] == p and t["kind"] == "agent"):
            out += [t["name"]] if self.is_running(t) and t["name"] not in needs else []
            out += [f"{t['name']}@{a['id']}" for a in t.get("agents") or [] if a["state"] == "working"]
        return out

    def finished(self):
        """The threads done that you haven't looked at yet, as the list orders them."""
        other = {*self.waiting(), *self.at_work()}
        return [t["name"] for p in self.projects + self.archived for t in self.threads
                if t["project"] == p and t["kind"] == "agent" and t["state"] == "done" and t["name"] not in other]

    def next_done(self):
        self.next_of(self.finished())

    def paint_counts(self):
        """Over the list: how many need you, work, are done. In words; all three at once, as a sign and a number."""
        needs, works, done = len(self.waiting()), len(self.at_work()), len(self.finished())
        short = bool(needs and works and done)
        if (needs, works, done) == self.counted:   # (made again under the pointer, they'd flicker)
            return
        self.counted = needs, works, done
        for b, n, state, words, key in ((self.needs_btn, needs, "needs", f"need{'s' * (needs == 1)} you", f" ({self.keys.text('needs')})"),
                                        (self.work_btn, works, "working", "working", ""), (self.done_btn, done, "done", "done", "")):
            b.set_visible(bool(n))
            if short:
                b.set_child(box(False, 5, gtkkit.icon(STATE_GLYPH[state][0], size=14), label(str(n))))
            else:
                b.set_label(f"{n} {words}")
            b.set_tooltip_text((f"{n} {words}: go to " if short else "Go to ") + ("it" if n == 1 else "the next one") + key)

    def next_needs(self):
        self.next_of(self.waiting())

    def next_working(self):
        self.next_of(self.at_work())

    def next_of(self, names):
        """The one after the thread shown, round to the first again; from any other thread, the first."""
        if names:
            self.open_thread(names[(names.index(self.current) + 1) % len(names)] if self.current in names else names[0])

    def is_running(self, t):
        """In the middle of a turn: working, or stopped at a question until you answer; or an agent it started works."""
        return t["state"] in ("working", "busy", "needs") or any(a["thread"] == t["name"] for a in self.asks.values()) \
            or any(a["state"] == "working" for a in t.get("agents") or [])

    def matches(self, t, f=None):
        """In the list, with the filter f (none given: the one that's on)."""
        f = f or self.filter
        if self.only and t["project"] != self.only:
            return False
        if f == "needs" and t["name"] not in self.waiting() or f != "needs" and f in STATE_RANK and t["state"] != f or f == "running" and not self.is_running(t) or f == "pinned" and t.get("group") != 0 \
                or f == "subthreads" and not t.get("parent") or f == "worktree" and not t.get("worktree") \
                or f == "archived" and t.get("group") != 4 and t["project"] not in self.archived:
            return False
        if not self.query:
            return True
        hay = f"{t['title']} {t.get('note', '')} {lib.project_name(t['project'])} {harness_name(t['harness'])} {t['name']}".lower()
        return all(w in hay for w in self.query.split())

    def sorted_threads(self, ts):
        if self.sort == "recent":
            ts = sorted(ts, key=lambda t: -t["created"])
        elif self.sort == "state":
            ts = sorted(ts, key=lambda t: STATE_RANK.get(t["state"], 9))
        if self.sort == "name":
            ts = sorted(ts, key=lambda t: (t["title"] or t["name"]).lower())
        return self.nested(ts)   # else agentmuxd's order: pinned first, then as you placed them (lib.ordered)

    @staticmethod
    def nested(ts):
        """Each subthread right under the thread that handed it its task (in the same order otherwise)."""
        names = {t["name"] for t in ts}
        kids = {}
        for t in ts:
            if t.get("parent") in names:
                kids.setdefault(t["parent"], []).append(t)
        out = []
        def put(t, depth):
            t["depth"] = depth
            out.append(t)
            for k in kids.get(t["name"], []):
                put(k, depth + 1)
        for t in ts:
            if t.get("parent") not in names:
                put(t, 0)
        return out

    def paint_side(self):
        lst = self.side_list
        asked = {a["thread"] for a in self.asks.values()}
        self.drafted = {k for k, text in self.drafts.items() if text.strip()}
        self.paint_counts()
        self.fill_projects()
        if self.only and self.projects and self.only not in self.projects:   # closed since
            self.only = ""
            self.paint_view()
        narrowed = self.narrowed()
        self.side_late = lst.held   # a row is being dragged: not made again under it (drag_over)
        if lst.held:
            return
        sign = self.side_signature(asked)
        if sign == self.side_sign:   # nothing to show anew: the rows stay (redrawn under the pointer, they flicker)
            return self.typed()
        if self.touch_up(sign, asked):
            return self.typed()
        self.side_sign = sign
        stay = self.side_place()
        gtkkit.clear(lst)
        self.rows, self.cards, self.heads, self.spaces, self.ends = {}, [], {}, [], {}
        shown = self.projects + (self.archived if narrowed else [])   # (what you look for is found in an archived one too)
        place = {p: i for i, p in enumerate(shown)}
        ts = [t for t in self.threads if t["project"] in place and t["kind"] == "agent" and self.matches(t)]
        # yours: project by project in your order, each one's threads in theirs (the pinned ones first there, as agentmuxd has them)
        ts = self.sorted_threads(sorted(ts, key=lambda t: (self.sort != "manual" and t.get("group") != 0, place[t["project"]])))
        by_project = self.filter in ("running", "archived")   # under their projects in any order, the pinned ones too
        if by_project:
            ts.sort(key=lambda t: place[t["project"]])
        # snoozed and archived ones are put away, unless you're looking for them: behind one line at the list's end, with the
        # archived projects, each under its own project's heading there
        away = [] if narrowed else [t for t in ts if t.get("group", 1) >= 3]
        self.list_threads([t for t in ts if t not in away], ts, asked, narrowed, headed=by_project or self.sort == "manual", pins=not narrowed,
                          lone=self.put_away() if narrowed else self.bare(shown))
        for p in shown:   # what you search for is a project with nothing to list: a way to it all the same
            if self.query and self.named(p) and not any(t["project"] == p for t in ts):
                r = Gtk.ListBoxRow(child=box(False, 9, project_mark(p, 21), label(lib.project_name(p), "am-project", ellipsize=True)),
                                   css_classes=["am-project-row"], tooltip_text="Start a thread there")
                r.project, r.thread, r.fold, r.of = p, None, None, None
                lst.append(r)
        gone = [] if narrowed or self.only else self.archived
        if away or gone:
            place = {p: i for i, p in enumerate(self.projects + self.archived)}
            put = away + [t for t in self.threads if t["project"] in gone and t["kind"] == "agent"]
            put = self.nested(sorted(put, key=lambda t: place[t["project"]]))
            empty = sum(not any(t["project"] == p for t in put) for p in gone)
            if self.end_row("away", self.put_words(away, gone), len(put) + empty):
                self.list_threads(put, put, asked, narrowed, headed=True, away="away", pins=False, lone=gone)
        if self.curtains:   # (made again halfway: it goes on from there)
            self.draw_curtains()
        self.select_side()
        if not lst.get_first_child():
            self.nothing(f"No thread or project matches \u201c{self.query}\u201d" if self.query else "Nothing is running now" if self.filter == "running" else "Nothing is archived" if self.filter == "archived" else "No threads here now" if narrowed else
                         "No threads yet. Write below to start one." if self.projects else "Your projects and their threads show here.")
        stay()
        self.typed()

    def side_place(self):
        """Where the list is scrolled to, and the row with the keyboard, before it's made again; what's returned puts both back.
        (GTK gives a removed row's focus to the next one and scrolls there: it ended at the top.)"""
        adj, root, lst = self.side_scroll.get_vadjustment(), self.side_list.get_root(), self.side_list
        at, has = adj.get_value(), root and root.get_focus()
        row = has if isinstance(has, Gtk.ListBoxRow) else has and has.get_ancestor(Gtk.ListBoxRow)
        key = lambda r: tuple(getattr(r, k, None) for k in ("thread", "project", "fold", "key", "head"))
        held = key(row) if row and row.get_parent() is lst else None
        if held:
            root.set_focus(None)
        elif not has and self.side_made:   # (made again before it was given back)
            held = self.side_held
        self.side_held = held
        view = lst.get_ancestor(Gtk.Viewport)
        view.set_scroll_to_focus(False)
        self.side_made = made = object()
        glide = self.side_scroll.glide   # (you're scrolling: it goes on)
        def back():
            glide.tick or adj.set_value(at)
            frames = [0]
            def laid(_w, _clock):   # (the new rows have their places only after a frame)
                if self.side_made is not made:   # (made again since: that one sees to it)
                    return False
                frames[0] += 1
                if frames[0] == 1:
                    glide.tick or adj.set_value(at)
                if frames[0] == 2 and held and not root.get_focus():
                    new = next((r for r in agentchat.children_of(lst) if key(r) == held and r.get_visible()), None)
                    if new:
                        now = adj.get_value()
                        new.grab_focus()   # (the list scrolls to it by itself)
                        glide.tick or adj.set_value(now)
                if frames[0] < 3:
                    return True
                view.set_scroll_to_focus(True)
                self.side_made = None
                return False
            lst.add_tick_callback(laid)
        return back

    def show_put(self, which):
        """Opened at the list's foot, its rows would be out of sight: up they come, its heading in view."""
        head, rows = self.ends.get(which), [r for r in self.cards + self.spaces if r.away == which and r.get_visible()]
        if head and rows and which in self.unfolded:
            adj = self.side_scroll.get_vadjustment()
            spots = [b for ok, b in (r.compute_bounds(self.side_list) for r in (head, *rows)) if ok]
            foot = max((b.get_y() + b.get_height() for b in spots), default=0)
            if foot > adj.get_value() + adj.get_page_size():
                self.side_scroll.glide.to(min(foot - adj.get_page_size(), spots[0].get_y()))
        return False

    @staticmethod
    def put_words(away, projects):
        return " and ".join(w for g, w in ((3, "Snoozed"), (4, "Archived")) if any(t["group"] == g for t in away) or g == 4 and projects).capitalize()

    @staticmethod
    def head_key(project, away):
        """What a heading goes by: a project with a thread put away has two, and each folds by itself."""
        return f"put:{project}" if away else project

    def end_row(self, which, text, n):
        """The heading at the list's end that what's put away waits behind. Says whether that is listed."""
        words = label(text, "am-project", "am-fold")
        gap = box(False, 0)
        gap.set_hexpand(True)
        mark = gtkkit.icon("\uf186" if text == "Snoozed" else "\uf187", "am-fold-mark", size=17)
        mark.set_size_request(21, -1)
        count = label(str(n), "am-head-count")
        count.set_valign(Gtk.Align.CENTER)
        on, moves = which in self.unfolded, self.curtains.get(("put", which))
        r = Gtk.ListBoxRow(child=box(False, 9, mark, words, count, gap, gtkkit.icon("\uf054", "am-kids-caret", size=12), classes=("am-head-line",)),
                           css_classes=["am-head-row", "am-fold-row"], selectable=False)
        turn = r.add_css_class if on else r.remove_css_class
        if moves and moves[3] is None:   # (just clicked: its arrow starts as it was, and turns)
            if not on:
                r.add_css_class("open")
            GLib.timeout_add(30, lambda: turn("open") and False)
        else:
            turn("open")
        r.project, r.thread, r.fold, r.of = None, None, which, None
        self.ends[which] = r
        self.side_list.append(r)
        return which in self.unfolded or ("put", which) in self.curtains

    def put_away(self):
        """The archived projects the filter lists though no thread is in them."""
        return [p for p in self.archived if self.filter == "archived" and (not self.only or p == self.only) and (not self.query or self.named(p))]

    def bare(self, shown):
        """The projects listed though no thread is under them: the pinned ones, and those with no thread at all (one just
        opened; with all of its threads put away, it's at the list's end instead)."""
        has = {t["project"] for t in self.threads if t["kind"] == "agent"}
        return [p for p in shown if (p in self.pinned or p not in has) and (not self.only or p == self.only)]

    def narrowed(self):
        return bool(self.query) or self.filter != "all"

    def list_threads(self, some, ts, asked, narrowed, headed=False, away="", pins=True, lone=()):
        """headed: under a heading per project, that folds (in another order the projects are mixed, and each card says its own).
        pins: the pinned ones are over them too, under Pinned (not while you search or filter: each is found once). away: the line at the end they're behind; lone: projects that have their
        heading with no thread under it too."""
        head = None
        place = {p: i for i, p in enumerate(self.projects + self.archived)}
        def alone(till=None):
            for p in lone if headed else ():
                if self.head_key(p, away) not in self.heads and (till is None or place[p] < place[till]):
                    self.head_row(p, [], asked, away)
        ends = {k["parent"]: k["name"] for k in some if k.get("depth")}.values()   # each thread's last subthread
        pinned = [t for t in some if t.get("group") == 0 and not t.get("depth")] if headed and pins else []
        if pinned:
            self.pinned_head(pinned, asked)
            head = "pinned"
        for t in pinned:   # (a way to it: what it started hangs under it in its project)
            made = ((), False, "pinned")
            r = self.card_row(t, t["name"] in asked, *made)
            r.head, r.away, r.made = head, away, made
            r.project, r.thread, r.fold, r.depth, r.group, r.of = t["project"], t["name"], None, 0, 0, None
            self.kid(r)
        for t in some:
            if headed and not t.get("depth"):
                was, head = head, self.head_key(t["project"], away)
                if head != was and (was or self.cards and not away):   # (after the pinned ones too)
                    self.space(was, away)
                if head and head not in self.heads:
                    alone(t["project"])
                    self.head_row(t["project"], [k for k in some if k["project"] == t["project"]], asked, away)
            mine = [] if t.get("depth") else self.kids_of(t, ts, narrowed)
            how = head or away
            r = self.card_row(t, t["name"] in asked, mine, t["name"] in ends, how)
            r.head, r.away, r.made = head, away, (mine, t["name"] in ends, how)
            if head and away:
                r.add_css_class("am-in-put")
            r.project, r.thread, r.fold = t["project"], t["name"], None
            r.depth, r.group, r.of = t.get("depth", 0), t.get("group", 1), t["parent"] if t.get("depth") else None
            self.kid(r)
            for a in (a for a in mine if a.get("side")):   # as any thread's row
                r = self.card_row(a, False, (), a is mine[-1] and not any(not k.get("side") for k in mine), head or away)
                r.head, r.away = head, away
                if head and away:
                    r.add_css_class("am-in-put")
                r.project, r.thread, r.fold, r.depth, r.group, r.of = t["project"], a["name"], None, 1, None, t["name"]
                self.kid(r)
        if head or self.cards and headed and not away and any(p not in self.heads for p in lone):
            self.space(head, away)
        alone()

    def side_signature(self, asked):
        """All that the list shows: (what decides which rows there are and where, each thread's own looks, the one shown)."""
        kinds, ts, looks = {}, [], {}
        for a in self.asks.values():
            kinds.setdefault(a["thread"], []).append(a["kind"])
        for t in self.threads:
            # (a subthread's state counts on its parent's row too, and opens what hangs under it)
            ts.append({k: v for k, v in t.items() if k != "depth" and (t.get("parent") or k not in self.LOOKS)})
            looks[t["name"]] = repr(([t.get(k) for k in self.LOOKS], ago(t["created"]), sorted(kinds.get(t["name"], ())), t["name"] in self.drafted, self.own_branch(t)))
        return repr((self.projects, ts, self.query, self.filter, self.sort, self.only, sorted(self.unfolded), self.pinned, self.archived, sorted(self.folded),
                     sorted(self.folded_now), sorted(self.kids_open.items()), lib.read_state().get("app_logos"))), looks, (self.current, self.project)

    started_as = {}   # what a thread started -> its S1, S2 … (count_spawned)
    LOOKS = "state", "began", "took", "title", "note", "queue", "plan", "shares"   # what changes on a thread's row, and nothing else of the list

    def clock_of(self, t, state):
        """How long a thread has worked, running (tick_clocks), or what its last turn took; None: neither is known."""
        began = (t["created"] if t.get("side") else t.get("began")) if state == "working" else 0
        if not began and not (state == "done" and t.get("took")):
            return None
        w = label(worked(time.time() - began if began else t["took"]), "am-thread-age", "am-clock", xalign=1.0)
        if began:
            self.clocks.append((w, began))
            self.clock_in(1)   # (the others may have a minute to go)
        return w

    def clock_in(self, secs):
        """tick_clocks() in that many seconds, or sooner if it's due before that."""
        due = time.monotonic() + secs
        if self.clock_tick and self.clock_due <= due:
            return
        if self.clock_tick:
            GLib.source_remove(self.clock_tick)
        self.clock_tick, self.clock_due = GLib.timeout_add(int(secs * 1000) + 20, self.tick_clocks), due

    def tick_clocks(self):
        """The list's running times: every second only while one is under a minute, else as the next minute comes; none while unseen."""
        self.clock_tick = 0
        self.clocks = [(w, began) for w, began in self.clocks if w.get_root()]   # (a row made again has another)
        if not self.clocks or not getattr(self.host, "shown", True):
            return False
        now = time.time()
        for w, began in self.clocks:
            if w.get_text() != (text := worked(now - began)):
                w.set_text(text)
        wait = min(1 if now - began < 60 else 60 - (now - began) % 60 for _w, began in self.clocks)
        self.clock_in(wait)
        return False

    def touch_up(self, sign, asked):
        """The same rows, some looking different (an agent started or finished, another thread is shown): only those made again,
        in their place. The whole list took a quarter of a second, at each step of any agent. False: it's to be made."""
        if not self.side_sign or sign[0] != self.side_sign[0] or self.narrowed() or self.sort != "manual" or self.curtains:
            return False
        rows = {}   # (a pinned one has two)
        for r in self.cards:
            if getattr(r, "made", None):
                rows.setdefault(r.thread, []).append(r)
        ts = {t["name"]: t for t in self.threads}
        fresh = [n for n, look in sign[1].items() if look != self.side_sign[1].get(n) and n in rows]
        if any(r.get_focus_child() for n in fresh for r in rows[n]):   # (the keyboard is in one: side_place keeps it)
            return False
        self.side_sign = sign
        for n, (r, *_) in rows.items():
            ts[n]["depth"] = r.depth
        for n, row in ((n, r) for n in fresh for r in rows[n]):
            new = self.card_row(ts[n], n in asked, *row.made)
            inner = new.get_child()
            new.set_child(None)
            row.slide = uikit.Curtain(inner)
            row.set_child(row.slide)
            row.set_tooltip_text(new.get_tooltip_text())
            row.menu = new.menu
        for key in {r.head for n in fresh for r in rows[n]} & set(self.heads):
            self.head_says(self.heads[key], [ts[n] for n, rs in rows.items() if any(r.head == key for r in rs)], asked)
        self.select_side()
        return True

    def own_branch(self, t):
        """The branch of a thread that has a worktree of its own ("" for one in the project's folder, whose branch says nothing of it)."""
        if not t.get("worktree"):
            return ""
        folder = self.folder_of(t)
        return lib.git_branch(folder, whole=True) or lib.repos_text(lib.nested_repos(folder), whole=True)   # (one of each repo)

    def kid(self, row):
        """A thread's row, its contents behind a curtain: folded, with its project or under the thread that started it, it slides away."""
        inner = row.get_child()
        row.set_child(None)
        row.slide = uikit.Curtain(inner)
        row.set_child(row.slide)
        row.gap = 0 if row.of else 1 if row.head or row.away else ROW_GAP
        row.set_margin_bottom(row.gap)
        shut = row.shut = self.hidden(row)
        row.set_visible(not shut)
        self.cards.append(row)
        self.side_list.append(row)
        if row.thread and not shut:
            self.rows.setdefault(row.thread, row)   # (a pinned one's: the one under Pinned)

    def hidden(self, row):
        """Folded away, with its project or under the thread that started it."""
        return row.head in self.shut_projects() or bool(row.away) and row.away not in self.unfolded or bool(row.of) and not self.kids_open.get(row.of, True)

    def pinned_head(self, ts, asked):
        """Over the pinned threads: said once, not on each row. It folds as a project's heading does."""
        count, up_to = label(str(len(ts)), "am-head-count"), box(False, 5)
        count.set_valign(Gtk.Align.CENTER)
        up_to.set_halign(Gtk.Align.END)
        r = Gtk.ListBoxRow(child=box(False, 9, label("Pinned", "am-pinned-head"), count, Gtk.Overlay(child=up_to, hexpand=True), gtkkit.icon("\uf054", "am-kids-caret", size=12), classes=("am-head-line",)),
                           css_classes=["am-head-row", "am-pinned-row"], selectable=False)
        r.project = r.thread = r.fold = r.of = r.head = r.group = None
        r.key, r.away, r.holds, r.up_to = "pinned", "", len(ts), up_to
        self.head_says(r, ts, asked)
        self.heads[r.key] = r
        self.head_shut(r, r.key in self.shut_projects())
        self.side_list.append(r)

    def project_heads(self):
        return [r for k, r in self.heads.items() if k != "pinned"]

    def space(self, head, away=""):
        """The space under a project's threads: a row of its own, so it folds and moves with them."""
        r = Gtk.ListBoxRow(child=uikit.Curtain(box(False, 0)), css_classes=["am-space-row"], selectable=False, activatable=False,
                           focusable=False, can_target=False)
        r.slide = r.get_child()
        r.slide.child.set_size_request(-1, HEAD_GAP)
        r.project = r.thread = r.fold = r.of = r.group = None
        r.head, r.gap, r.away, r.spacer = head, 0, away, True
        r.shut = self.hidden(r)
        r.set_visible(not r.shut)
        self.spaces.append(r)
        self.side_list.append(r)

    # ---- folding: one edge moves over a project's rows (or a thread's agents, or what's put away), at an even pace ----
    def slide(self, key, shut):
        """key: ("head", project), ("kids", thread) or ("put", a line at the end). Turned round halfway, it goes back from where it is."""
        at = self.curtains[key][1] if key in self.curtains else 1.0 if shut else 0.0
        self.curtains[key] = [at, at, 0.0 if shut else 1.0, None]
        if not gtkkit.animations_on() or not self.side_list.get_mapped():
            self.curtains.clear()
            self.slid()
        elif not self.sliding:
            self.sliding = self.side_list.add_tick_callback(self.slide_on)
        self.draw_curtains()

    def slide_on(self, _w, clock):
        now = clock.get_frame_time() / 1000
        for key, c in list(self.curtains.items()):
            c[3] = now if c[3] is None else c[3]
            part = min(1, (now - c[3]) / FOLD_MS)
            c[1] = c[0] + (c[2] - c[0]) * part * part * (3 - 2 * part)   # (from rest to rest: at full speed at once, a long project leapt)
            if part == 1:
                del self.curtains[key]
        self.draw_curtains()
        if self.curtains:
            return True
        self.sliding = 0
        self.slid()
        return False

    def slid(self):
        if self.put_opened:
            which, self.put_opened, frames = self.put_opened, None, [0]
            def laid(_w, _clock):   # (once its rows have their full height)
                frames[0] += 1
                return frames[0] < 3 or self.show_put(which)
            self.side_list.add_tick_callback(laid)
        if any(r.away and r.away not in self.unfolded for r in self.cards + self.spaces):   # put away again: no longer listed
            GLib.idle_add(lambda: (setattr(self, "side_sign", None), self.paint_side()) and False)

    def draw_curtains(self):
        rows, seen = self.cards + self.spaces, {}
        for key, (_a, at, _to, _t) in self.curtains.items():
            if key[0] == "head":
                under = [r for r in rows if r.head == key[1] and (not r.of or self.kids_open.get(r.of, True) or ("kids", r.of) in self.curtains)
                         and (not r.away or r.away in self.unfolded or ("put", r.away) in self.curtains)]
            else:
                under = [r for r in rows if (r.of == key[1] if key[0] == "kids" else r.away == key[1] and r.head not in self.shut_projects()
                                             and (not r.of or self.kids_open.get(r.of, True)))]
            under.sort(key=lambda r: r.get_index())   # (the edge goes down them as they're listed)
            tall = [r.slide.full() + r.gap for r in under]
            edge = round(at * sum(tall))
            for r, h in zip(under, tall):
                seen[r] = min(seen.get(r, h), max(0, min(h, edge)))
                edge -= h
        for r in rows:
            px = seen.get(r)
            full = 0 if px is None else r.slide.full()
            r.set_visible(not r.shut if px is None else px > 0)
            r.slide.show(None if px is None or px >= full else px)
            r.set_margin_bottom(r.gap if px is None else max(0, px - full))

    # ---- a project's heading: a click folds its threads ----
    def shut_projects(self):
        return self.folded_now if self.narrowed() else self.folded

    def head_row(self, project, ts, asked, away=""):
        """Its picture, name and how many threads; folded, also what they're up to. Pointed at: New thread there, and its menu."""
        name = label(lib.project_name(project), "am-project", ellipsize=True)
        name.set_hexpand(False)
        up_to = box(False, 5)
        more = button("", lambda: self.project_menu(project, more), "flat", "am-more", tooltip="More", icon="\uf141")
        add = button("", lambda: self.new_in(project), "flat", "am-more", tooltip="New thread here", icon="\uf067")
        tools = box(False, 0, side_icon(add), side_icon(more))
        tools.set_halign(Gtk.Align.END)
        tools.set_valign(Gtk.Align.CENTER)
        up_to.set_halign(Gtk.Align.END)
        count = label(str(len(ts)), "am-head-count", xalign=.5)
        count.set_valign(Gtk.Align.CENTER)
        end = Gtk.Overlay(child=up_to, hexpand=True)   # (the buttons over the words, not beside them: the name needs the room)
        end.set_size_request(56, 26)
        end.add_overlay(tools)
        pin = [gtkkit.icon("\uf08d", "am-pin", size=16) if project in self.pinned else gtkkit.icon("\uf187", "am-pin", size=13)] \
            if project in self.pinned or project in self.archived and self.narrowed() else []
        caret = gtkkit.icon("\uf054", "am-kids-caret", size=12)
        holds = len(ts)
        count.set_visible(bool(ts))
        caret.set_opacity(1 if holds else 0)   # (nothing to fold; its room kept, the buttons stay in one column)
        r = Gtk.ListBoxRow(child=box(False, 9, project_mark(project, 21), name, *pin, count, end, caret, classes=("am-head-line",)),
                           css_classes=["am-head-row"], selectable=False, tooltip_text=os.path.relpath(project, lib.HOME))
        r.project, r.thread, r.fold, r.of, r.head, r.up_to = project, None, None, None, None, up_to
        self.head_says(r, ts, asked)
        r.holds = holds
        r.key, r.away = self.head_key(project, away), away
        if away:   # it slides in and out with its threads (its height is its contents', a row's own can't shrink)
            inner = r.get_child()
            r.set_child(None)
            r.slide, r.gap, r.group = uikit.Curtain(inner), 0, None
            r.set_child(r.slide)
            r.add_css_class("am-put")
            r.shut = self.hidden(r)
            r.set_visible(not r.shut)
            self.spaces.append(r)
        click = Gtk.GestureClick(button=3)
        click.connect("pressed", lambda *_: self.project_menu(project, more))
        r.add_controller(click)
        self.heads[r.key] = r
        self.head_shut(r, r.key in self.shut_projects())
        self.side_list.append(r)

    def head_says(self, r, ts, asked):
        """The most pressing of what a project's threads are up to."""
        states = ["needs" if t["name"] in asked else t["state"] for t in ts]
        state = min(states, key=lambda s: STATE_RANK.get(s, 9), default="idle")
        r.said = {"needs": "Needs you", "error": "Failed", "working": "Working", "done": "Done"}.get(state)
        gtkkit.clear(r.up_to)
        for w in [gtkkit.icon(STATE_GLYPH[state][0], "am-state", size=15), label(r.said)] if r.said else []:
            r.up_to.append(w)
        for c in [c for c in r.up_to.get_css_classes() if c.startswith("am-")]:
            r.up_to.remove_css_class(c)
        for c in ("am-head-said", f"am-said-{state}"):
            r.up_to.add_css_class(c)
        r.up_to.set_visible(bool(getattr(r, "folded", False) and r.said))

    @staticmethod
    def head_shut(row, shut):
        row.folded = shut
        (row.remove_css_class if shut else row.add_css_class)("open")
        row.up_to.set_visible(bool(shut and row.said))   # (open, its threads say it themselves)

    def fold_projects(self, shut, *projects):
        """Those headings (head_key, or "pinned"; none given: all the projects') folded or opened."""
        them = projects or {*self.every, *(r.key for r in self.project_heads())}
        folded = self.shut_projects()
        (folded.update if shut else folded.difference_update)(them)
        if folded is self.folded:
            self.folded &= {"pinned", *(self.head_key(p, a) for p in self.every for a in ("", "away"))}   # (a closed project's is forgotten)
            lib.update_state(app_folded=sorted(self.folded))
        for p in them:
            if p in self.heads and self.heads[p].folded != shut:
                self.head_shut(self.heads[p], shut)
                self.slide(("head", p), shut)
        self.fill_rows()

    # ---- the agents a thread started: its subthreads, and those Claude Code runs by itself ----
    def kids_of(self, t, ts, narrowed):
        """[a thread], those under t; Claude Code's own as threads too ("side"). Says whether they show."""
        out = [k for k in ts if k.get("depth") and k.get("parent") == t["name"]]
        self.count_spawned(t, out)
        if narrowed:   # (what you look for is never hidden, and what isn't isn't shown)
            self.kids_open.pop(t["name"], None)
            return out + [self.side_thread(t, a) for a in t.get("agents") or [] if self.filter == "running" and a["state"] == "working"]
        out += [self.side_thread(t, a) for a in t.get("agents") or []]
        if out and t["name"] not in self.kids_open:
            on = any(k["state"] in ("working", "busy", "needs", "error") or k["name"] == self.current for k in out)
            self.kids_open[t["name"]] = on
            if not on:
                self.kids_quiet.add(t["name"])
        elif t["name"] in self.kids_quiet and any(k["state"] in ("working", "busy", "needs") for k in out):
            self.kids_open[t["name"]] = True   # (closed by itself, not by you: one starts to work, and it opens)
            self.kids_quiet.discard(t["name"])
        return out

    def count_spawned(self, t, subs):
        """S1, S2 …: what a thread started, subthreads and Claude Code's own agents in one count, by when each began."""
        own = [self.side_thread(t, a) | {"n": a.get("n", i)} for i, a in enumerate(t.get("agents") or [], 1)]
        for k in own:   # (its n counts the ones no longer listed too)
            self.started_as[k["name"]] = f"S{k['n'] + sum(s['created'] <= k['created'] for s in subs)}"
        for i, k in enumerate(sorted(subs, key=lambda s: s["created"]), 1):
            before = [o["n"] for o in own if o["created"] < k["created"]]
            self.started_as[k["name"]] = f"S{i + (max(before) if before else own[0]['n'] - 1 if own else 0)}"

    @staticmethod
    def side_thread(t, a):
        """An agent Claude Code started by itself, as a thread of the list: you read it, write to it and stop it there."""
        try:
            began = datetime.fromisoformat(a["at"].replace("Z", "+00:00")).timestamp()
        except ValueError:
            began = t["created"]
        return {**t, "name": f"{t['name']}@{a['id']}", "title": a.get("said") or a["title"], "state": a["state"], "parent": t["name"], "created": began,
                "side": True, "agents": [], "queue": [], "note": "", "shares": [], "depth": 1, "group": 1}

    def kids_button(self, t, mine, small=False):
        """On a thread's own row: how many agents it has under it; a click folds them."""
        on = sum(k["state"] in ("working", "busy") for k in mine)
        caret = gtkkit.icon("\uf054", "am-kids-caret", size=11)
        words = str(len(mine)) if small else f"{len(mine)} agent{'s' * (len(mine) != 1)}"
        b = Gtk.Button(child=box(False, 4, label(words), caret), css_classes=["flat", "am-kids", *(["on"] if on else [])],
                       valign=Gtk.Align.CENTER, tooltip_text=f"{len(mine)} agent{'s' * (len(mine) != 1)} it started"
                       + (f", {on} working" if on else ""))
        b.set_focusable(False)
        b.connect("clicked", lambda *_: self.fold_kids(t["name"], b))
        if self.kids_open.get(t["name"], True):
            b.add_css_class("open")
        self.kids_btns[t["name"]] = b
        return b

    def shares_line(self, t, shares, under):
        """On a thread's row: how many of its files other threads changed too, within the hour. Only words, so that a click there opens
        the thread as anywhere on the row; its menu lists them (shares_menu)."""
        files = list(dict.fromkeys(p for _n, paths in shares for p in paths))
        said = f"Shares {len(files)} file{'s' * (len(files) != 1)} with " + ", ".join(f"#{n}" for n, _ in shares)   # (names pushed the number out of sight)
        line = box(False, 6, gtkkit.icon("\uf071", "am-shares-icon", size=13), label(said, ellipsize=True), classes=("am-shares", *(["am-line-more"] if under else [])))
        names = [os.path.basename(p) for p in files]
        line.set_tooltip_text("Both threads changed these within the hour, so one may undo the other's work:\n" + ", ".join(names[:8])
                              + (f" and {len(names) - 8} more" if len(names) > 8 else "") + "\nTo open them: right-click, Shared files")
        return line

    def shares_menu(self, t, anchor):
        """Those files, under the thread that changed them too (its row goes there): each opens in the Code window."""
        pop = Gtk.Popover(css_classes=["am-menu", "am-shared"], has_arrow=False)
        def row(fn, tip, *line, classes=()):
            b = Gtk.Button(child=box(False, 9, *line), css_classes=["flat", "am-menu-item", *classes], tooltip_text=tip)
            b.connect("clicked", lambda *_: (pop.popdown(), fn()))
            return b
        rows = box(True, 0, label("Changed in both threads", "am-menu-head"))
        for i, (n, paths) in enumerate(self.shared(t)):
            if i:
                rows.append(box(False, 0, classes=("am-menu-line",)))
            name = f"{t['name'].rsplit(lib.SEP, 1)[0]}{lib.SEP}{n}"
            other = self.find(name)
            if other:
                title = label(said_title(other) or harness_name(other["harness"]), "am-shared-title", ellipsize=True)
                title.set_hexpand(True)
                title.set_max_width_chars(30)
                rows.append(row(lambda name=name: self.open_thread(name), f"Go to thread {n}", agent_mark(other["harness"], 16), title,
                                label(f"#{n}", "am-num"), gtkkit.icon("\uf061", "am-shared-go", size=13), classes=("am-shared-thread",)))
            for p in paths:
                g = fileicons.gicon(p)
                mark = Gtk.Image(gicon=g, pixel_size=16) if g else gtkkit.icon("\uf15c", size=14)
                mark.set_size_request(16, -1)
                folder = label(os.path.dirname(os.path.relpath(p, t["project"])), "am-count", xalign=1.0)
                folder.set_ellipsize(Pango.EllipsizeMode.START)   # (its last folder says the most)
                folder.set_hexpand(True)
                rows.append(row(lambda p=p: self.open_file(p), p.replace(lib.HOME, "~", 1), mark, label(os.path.basename(p)), folder))
        long = sum(len(paths) + 1 for _n, paths in self.shared(t)) > 14   # (only then: one that can scroll is made small where there's little room)
        pop.set_child(Gtk.ScrolledWindow(child=rows, hscrollbar_policy=Gtk.PolicyType.NEVER, min_content_height=420) if long else rows)
        pop.set_parent(anchor)
        pop.connect("closed", lambda p: GLib.idle_add(lambda: p.unparent() and False))
        pop.popup()
        return pop

    @staticmethod
    def shared(t):
        """[[another thread's number, [files both changed]]], without those that are gone: nothing to undo there."""
        there = [[n, [p for p in paths if os.path.isfile(p)]] for n, paths in t.get("shares") or ()]
        return [[n, paths] for n, paths in there if paths]

    @staticmethod
    def under(inner, last):
        """What hangs under a thread: on a branch of the line that runs down from it (T3 Code's)."""
        inner.set_hexpand(True)
        branch = Gtk.Overlay(child=box(False, 0, classes=("am-elbow",)), css_classes=["am-branch-line"])   # (one faint
        branch.get_child().set_valign(Gtk.Align.START)   # drawing: each faint, they were darker where they meet)
        if not last:
            branch.add_overlay(box(False, 0, classes=("am-rail",)))
        return box(False, 0, branch, inner, classes=("am-under",))

    def fold_kids(self, name, b):
        on = self.kids_open[name] = not self.kids_open.get(name, True)
        self.kids_quiet.discard(name)
        (b.add_css_class if on else b.remove_css_class)("open")
        self.slide(("kids", name), not on)
        self.fill_rows()

    def fill_rows(self):
        """Which rows show, after a fold."""
        for row in self.cards + self.spaces:
            row.shut = self.hidden(row)
        if not self.curtains:
            self.draw_curtains()
        self.rows = {}
        for row in self.cards:
            if not row.shut:
                self.rows.setdefault(row.thread, row)
        self.side_sign = self.side_signature({a["thread"] for a in self.asks.values()})
        self.select_side()

    def select_side(self):
        """The row of the thread that's shown (folded away: the one that started it)."""
        t = self.thread()
        row = (self.rows.get(self.current) or self.rows.get((t or {}).get("parent"))) if self.current else None
        if row:
            self.side_list.select_row(row)
        else:
            self.side_list.unselect_all()
        for r in self.cards:   # a pinned one is listed twice: its other row is lit with it
            (r.add_css_class if row and r is not row and r.thread == row.thread else r.remove_css_class)("am-twin")
        for p, r in self.heads.items():   # folded with the thread that's shown in it: its heading is lit
            (r.add_css_class if r.folded and t and any(c.head == p and c.thread == self.current for c in self.cards) else r.remove_css_class)("holds")
        if r := self.ends.get("away"):
            (r.add_css_class if t and self.is_away(t) and "away" not in self.unfolded else r.remove_css_class)("holds")

    def is_away(self, t):
        """It's behind the line at the list's end: snoozed, archived, or its project is."""
        return t["project"] in self.archived or t.get("group", 1) >= 3

    def named(self, project):
        """The search is for this project itself (by its name or its folder)."""
        where = f"{lib.project_name(project)} {os.path.relpath(project, lib.HOME)}".lower()
        return bool(self.query) and all(w in where for w in self.query.split())

    def open_found(self):
        """Enter in the search: the first thread found, or the project when it has none."""
        if self.rows:
            return self.open_thread(next(iter(self.rows)))
        row = self.side_list.get_first_child()   # (no thread: a project of that name)
        if row and self.query and getattr(row, "project", None):
            self.picked(row)

    def card_row(self, t, asked, mine=(), last=False, headed=False):
        """A thread as T3 Code's card: its project and what it's up to (else its age); its title; its branch or its account,
        and its agent. Under its project's heading (headed), or the thread that handed it out, without the project."""
        state = "needs" if asked else t["state"]
        title = said_title(t) or f"#{t['name'].rsplit(lib.SEP, 1)[-1]} {harness_name(t['harness'])}"
        said = {"needs": "Needs you", "error": "Failed", "working": "Working", "done": "Done", "limit": "Limit"}.get(state)
        kinds = {a["kind"] for a in self.asks.values() if a["thread"] == t["name"]}
        if kinds - {"question"} or t.get("plan"):
            state, said = "allow", "Approval" if "permission" in kinds else "Plan ready"
        aged = label(ago(t["created"]), "am-thread-age", xalign=1.0)
        if said:   # (on a line, the two that ask nothing of you are their picture alone: the title needs the room)
            short = (headed or t.get("depth")) and state in ("working", "done")
            aged = box(False, 5, gtkkit.icon(STATE_GLYPH["needs" if state == "allow" else state][0], "am-state", size=16 if short else 15),
                       *([] if short else [label(said)]), *([clock] if (clock := self.clock_of(t, state)) else []), classes=("am-said", f"am-said-{state}"))
            aged.set_halign(Gtk.Align.END)
        elif state == "asleep":
            aged = box(False, 0, gtkkit.icon(STATE_GLYPH[state][0], "am-state", size=15), classes=("am-said", "am-said-asleep"))
            aged.set_halign(Gtk.Align.END)
        more = button("", lambda: self.thread_menu(t, more), "flat", "am-more", tooltip="More", icon="\uf141")
        side_icon(more)
        more.set_halign(Gtk.Align.END)
        more.set_valign(Gtk.Align.CENTER)
        end = Gtk.Overlay(child=aged)
        end.set_size_request(28, -1)
        end.add_overlay(more)
        what = label(title, "am-thread-title", *(("am-new",) if state in ("done", "needs", "allow", "error") else ()), ellipsize=True)
        what.set_hexpand(True)
        number = "" if t.get("side") else t["name"].rsplit(lib.SEP, 1)[-1]   # (what you call it by in another thread: "see thread 2")
        shown = self.started_as.get(t["name"], number) if t.get("depth") else number   # (one that a thread started: S1, S2 … under it)
        num = [label(f"#{shown}", "am-num")] if shown else []
        under = bool(t.get("depth"))
        draft = []
        if t["name"] in self.drafted:   # something you wrote there and didn't send
            draft = [gtkkit.icon("\uf044", "am-draft", size=14)]
            words = " ".join(self.drafts.get(t["name"], "").split())
            draft[0].set_tooltip_text("Not sent yet: " + words[:120] + ("\u2026" if len(words) > 120 else ""))
        if under or headed:
            lines = []
        else:
            whose = label(lib.project_name(t["project"]), "am-card-project", ellipsize=True)
            whose.set_hexpand(True)
            # (in your order they're under Pinned too; in another they say it themselves)
            pin = [gtkkit.icon("\uf08d", "am-pin", size=16)] if t.get("group") == 0 and self.sort != "manual" else []
            lines = [box(False, 7, project_mark(t["project"], 17), whose, *draft, *pin, *num, end, classes=("am-card-top",)), what]
        branch = self.own_branch(t)
        words = branch or (lib.account_label(t["harness"], t["account"] or "main") if t["harness"] in lib.ACCOUNT_AGENTS
                           else harness_name(t["harness"]))
        extra = [w for w in (t.get("parent") and not under and "subthread", t.get("queue") and f"{len(t['queue'])} queued") if w]
        gap = box(False, 0)
        gap.set_hexpand(True)
        if not (headed or under):
            lines.append(box(False, 6, gtkkit.icon("\ue725" if branch else "\uf2bd" if t["harness"] in lib.ACCOUNT_AGENTS else "\uf2d0", "am-card-icon", size=14),
                             label(" \u00b7 ".join([words, *extra]), "am-thread-sub", ellipsize=True),
                             *([self.kids_button(t, mine)] if mine else []), gap, agent_mark(t["harness"], 17), classes=("am-card-foot",)))
        if t.get("note") and not (headed or under):
            lines.append(label("\u270e " + t["note"], "am-note", ellipsize=True))
        if headed or under:   # a line: whose agent, the title, what it's up to or its age; a second only for what's special
            # (under Pinned it isn't under its project: its mark says which)
            mark = project_mark(t["project"], 21) if headed == "pinned" else agent_mark(t["harness"], 15 if under else 17)
            mark.set_valign(Gtk.Align.CENTER)
            lines = [box(False, 10, mark, what, *draft, *([self.kids_button(t, mine, True)] if mine else []), *num, end, classes=("am-line", f"am-is-{state}"))]
            if branch or extra:
                lines.append(box(False, 6, *([gtkkit.icon("\ue725", "am-card-icon", size=13)] if branch else []),
                                 label(" \u00b7 ".join([w for w in [branch, *extra] if w]), "am-thread-sub", ellipsize=True), classes=("am-line-more",)))
            if t.get("note"):
                lines.append(label("\u270e " + t["note"], "am-note", "am-line-more", ellipsize=True))
        shares = self.shared(t)
        if shares:   # another thread changed the same file within the hour (agentmux/across.py)
            lines.append(self.shares_line(t, shares, headed or under))
        inner = box(True, 0, *lines, classes=("am-card",))
        r = Gtk.ListBoxRow(child=self.under(inner, last) if under else inner, css_classes=["am-card-row", *(["am-under-row"] if under else []), *(["am-headed"] if headed else []), *(["am-pinned"] if headed == "pinned" else [])],
                           tooltip_text=f"{title}\n{lib.project_name(t['project']) + ' \u00b7 ' if headed == 'pinned' else ''}{harness_name(t['harness'])} \u00b7 {STATE_WORD.get(state, 'needs you')} \u00b7 {ago(t['created'])}"
                           + (f"\nIts last turn took {agentchat.lasted(t['took'])}" if t.get("took") and state != "working" else "")
                           + (" \u00b7 pinned" if t.get("group") == 0 else "")
                           + (f"\nSay \u201cthread {number}\u201d in another thread of this project and its agent can read this one" if number else ""))
        click = Gtk.GestureClick(button=3)
        r.menu = lambda: self.thread_menu(t, more)   # (touch_up gives the row a new one)
        click.connect("pressed", lambda *_: r.menu())
        r.add_controller(click)
        return r

    def nothing(self, text):
        row = Gtk.ListBoxRow(child=label(text, "am-nothing", wrap=True), selectable=False, activatable=False)
        self.side_list.append(row)

    def new_in(self, project):
        self.project = project
        self.new_thread()

    # ---- its order: a row dragged to another place (uikit.Reorder) ----
    def dragged_among(self, row):
        """What a thread moves among: those of its project beside it, as pinned as it is, handed out by the same thread.
        agentmux's own order, as Move up / down."""
        if row in self.heads.values():   # a project, by its heading: with its threads, among the others
            if self.curtains or row.away or not row.project or row.project in self.archived:
                return None
            return [[self.heads[p], *sorted((r for r in self.cards + self.spaces if r.head == p), key=lambda r: r.get_index())] for p in self.peers(row.project) if p in self.heads]
        if not row.thread or row.group is None:   # (Claude Code's own agents: in its order)
            return None
        if self.sort != "manual":
            self.say("To drag threads, choose \u201cYour order\u201d under Filter and sort", "ok", 5)
            return None
        units, mine = [], False   # (a thread's own subthreads go with it)
        for r in self.cards:
            if r.project != row.project or r.head != row.head:   # (a pinned one: under Pinned, or in its project)
                continue
            if r.depth < row.depth:   # another thread's from here on
                if mine:
                    break
                units = []
            elif r.depth > row.depth:
                units[-1].append(r)
            else:
                units.append([r])
                mine = mine or r is row
        return [u for u in units if u[0].group == row.group]

    def dragged(self, row, to):
        lst = self.side_list
        if row in self.heads.values():
            name, beside = row.project, lst.list[to][0].project
            if name in self.every and beside in self.every:
                self.move_project(name, beside, to > lst.at)
            lst.rest()
            return self.paint_side()
        names = [u[0].thread for u in lst.list]
        name, beside, after = names[lst.at], names[to], to > lst.at
        by = {t["name"]: t for t in self.threads}
        among = [t["name"] for t in self.threads if t["project"] == row.project and t["kind"] == "agent"]
        if name in among and beside in among:   # (neither closed meanwhile)
            rest = [x for x in among if x != name]
            at = rest.index(beside) + after
            lib.move_item("thread_order", among, name, at, keep=set(by))
            rest.insert(at, name)   # shown at once: agentmuxd says the same in a moment
            turn = iter(rest)
            self.threads = [by[next(turn)] if t["name"] in among else t for t in self.threads]
        lst.rest()
        self.paint_side()

    def drag_over(self):
        if self.side_late:   # what came while a row was in your hand
            self.paint_side()

    def menu(self, anchor, items, at=None):
        """A small menu under anchor (at: at that place in it): [(glyph or a picture, text, fn)], with a fourth, True / False, for a choice (the
        chosen one has a tick). text may be (text, what the tooltip says)."""
        pop = Gtk.Popover(css_classes=["am-menu"], has_arrow=False)
        def act(fn):
            def run_():
                pop.popdown()
                fn()
            return run_
        rows = box(True, 3)
        for g, text, fn, *ticked in items:   # (heading, None, None): a group's name; ("", None, None): a line between two
            if fn is None:
                rows.append(label(g, "am-menu-head") if g else box(False, 0, classes=("am-menu-line",)))
                continue
            mark = g if isinstance(g, Gtk.Widget) else gtkkit.icon(g) if g else label("")
            mark.set_size_request(18, -1)
            text, tip, end = (*text, "")[:3] if isinstance(text, tuple) else (text, None, "")   # (end: a quiet word at the right)
            words = label(text, ellipsize=True)
            words.set_max_width_chars(46)
            words.set_width_chars(min(46, len(text)))
            line = box(False, 8, mark, words)
            if end:
                words.set_hexpand(True)
                line.append(label(end, "am-count"))
            if ticked:
                words.set_hexpand(True)
                tick = gtkkit.icon("\uf00c", "am-tick", size=13)
                tick.set_opacity(1 if ticked[0] else 0)   # (its room kept: the menu is as wide whatever is chosen)
                if g:
                    line.append(tick)
                else:   # nothing stands before the words: the tick does
                    line.remove(mark)
                    tick.set_size_request(18, -1)
                    line.prepend(tick)
            b = Gtk.Button(child=line, css_classes=["flat", "am-menu-item", *(["chosen"] if ticked and ticked[0] else [])], tooltip_text=tip)
            if text.startswith(("Close", "Remove", "Delete")):
                b.add_css_class("danger")
            b.connect("clicked", lambda _b, fn=fn: act(fn)())
            rows.append(b)
        pop.set_child(rows)
        pop.set_parent(anchor)
        if at:
            spot = Gdk.Rectangle()
            spot.x, spot.y, spot.width, spot.height = int(at[0]), int(at[1]), 1, 1
            pop.set_pointing_to(spot)
            pop.set_halign(Gtk.Align.START)
        pop.connect("closed", lambda p: GLib.idle_add(lambda: p.unparent() and False))
        pop.popup()
        return pop

    def project_menu(self, path, anchor):
        put = path in self.archived
        projects = [path] if put else self.peers(path)
        i = projects.index(path) if path in projects else 0
        def move(by):
            self.move_project(path, projects[i + by], by > 0)
            self.paint_side()
        def new_here():
            self.project = path
            self.new_thread()
        def terms_here():
            self.project = path
            self.close_plan(terms=False)
            self.show_terms(True)
        def code_here():
            self.project = path
            self.close_plan(terms=False)
            self.show_code(True)
        items = [("\uf067", "New thread here", new_here), ("\uea85", "Its terminals", terms_here), ("\uf121", "Its files", code_here)]
        if not put:
            pinned = path in self.pinned
            items.append(("\uf08d", "Unpin" if pinned else "Pin", lambda: self.mark_project(path, "" if pinned else "pin")))
        if i > 0:
            items.append(("\uf062", "Move up", lambda: move(-1)))
        if i < len(projects) - 1:
            items.append(("\uf063", "Move down", lambda: move(1)))
        if len(self.projects) > 1 and not put:
            items.append(("\uf0b0", "Show all projects" if self.only == path else "Show only this project",
                          lambda: self.set_view(project="" if self.only == path else path)))
        if len(heads := self.project_heads()) > 1:
            shut = not all(h.folded for h in heads)
            items.append(("\uf0c9", "Fold all projects" if shut else "Unfold all projects", lambda: self.fold_projects(shut)))
        items.append(("", None, None))
        items.append(("\uf03e", "Choose its picture…", lambda: self.pick_logo(path)))
        if path in (lib.read_state().get("app_logos") or {}):
            items.append(("\uf0e2", "Its own picture again", lambda: self.set_logo(path, "")))
        items.append(("", None, None))
        items.append(("\uf187", ("Unarchive", "Back in the list") if put else
                      ("Archive", "Put away at the list\u2019s end, with its threads. Nothing of it stops"), lambda: self.mark_project(path, "" if put else "archive")))
        items.append(("\uf00d", "Close project…", lambda: self.close_project(path)))
        self.menu(anchor, items)

    def pick_logo(self, path):
        kinds = Gtk.FileFilter(name="Images", mime_types=["image/png", "image/svg+xml", "image/jpeg", "image/webp", "image/x-icon"])
        d = Gtk.FileDialog(title=f"A picture for {lib.project_name(path)}", initial_folder=Gio.File.new_for_path(path), default_filter=kinds)
        def done(dlg, res):
            try:
                f = dlg.open_finish(res).get_path()
            except GLib.Error:
                return
            if not agentlogos.picture(f, 20):
                return self.say("That picture can't be used: it should be about square", "bad", 5)
            self.set_logo(path, f)
        d.open(self.main.get_root(), None, done)

    def set_logo(self, path, file):
        agentlogos.choose(path, file)
        self.head_for = None   # (its picture is in the head too)
        self.paint_side()
        self.paint_head()

    def arrange(self):
        """Your open projects (self.every) as the list has them: the pinned ones first, the archived ones out of it."""
        marks = lib.read_state().get("project_marks") or {}
        self.pinned = [p for p in self.every if marks.get(p) == "pin"]
        self.archived = [p for p in self.every if marks.get(p) == "archive"]
        self.projects = self.pinned + [p for p in self.every if p not in marks]

    def peers(self, path):
        """The projects it moves among: the pinned ones, or the others."""
        return [p for p in self.projects if (p in self.pinned) == (path in self.pinned)]

    def move_project(self, path, beside, after):
        """Right before or after another one, in agentmux's own order."""
        rest = [p for p in self.every if p != path]
        at = rest.index(beside) + after
        lib.move_item("order", list(self.every), path, at)
        rest.insert(at, path)   # shown at once: agentmuxd says the same in a moment
        self.every = rest
        self.arrange()

    def mark_project(self, path, mark):
        """Pinned to the list's top, archived (behind a line at its end; nothing of it stops), or neither."""
        lib.mark_project(path, mark)
        self.arrange()
        if mark == "archive":
            self.say(f"{lib.project_name(path)} archived, its threads go on", "ok", 6)
            if self.project == path and not self.current and not self.page and self.projects:   # a new thread's page was for it
                self.project = self.projects[0]
                self.show_home()
        self.paint_side()

    def move_thread(self, name, by, near):
        """Up or down past the next one of near (agentmux's own order: state "thread_order")."""
        t = next((t for t in self.threads if t["name"] == name), None)
        if not t:
            return
        among = [x["name"] for x in self.threads if x["project"] == t["project"] and x["kind"] == "agent"]
        past = near[near.index(name) + by]
        if past in among:   # (not closed meanwhile; its place, others' between them or not)
            lib.move_item("thread_order", among, name, among.index(past), keep={x["name"] for x in self.threads})

    def close_project(self, path):
        """Its threads and terminals end (agentmux close-project; a VS Code kitty's thread stays), the
        app's own (Codex) ones leave the list; asked first."""
        n = sum(1 for t in self.threads if t["project"] == path and t["kind"] == "agent")
        d = Gtk.AlertDialog(message=f"Close {lib.project_name(path)}?",
                            detail=f"Its {n} thread{'s' if n != 1 else ''} and its terminals stop. Their conversations "
                                   "are kept." if n else "It leaves the list.",
                            buttons=["Cancel", "Close project"], cancel_button=0, default_button=0, icon="\uf07b")
        def done(dlg, res):
            try:
                if dlg.choose_finish(res) != 1:
                    return
            except GLib.Error:
                return
            for t in self.threads:
                if t["project"] == path and t.get("app"):
                    self.send({"op": "close", "thread": t["name"]})
            subprocess.Popen([AGENTMUX, "close-project", path], start_new_session=True,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            self.terms_open.discard(path)   # (they end with it)
            self.code_open.discard(path)
            lib.update_state(app_terms=sorted(self.terms_open), app_code=sorted(self.code_open))
            if self.project == path:
                self.project = next((p for p in self.projects if p != path), None)
                self.show_home()
        d.choose(self.main.get_root(), None, done)

    def thread_menu(self, t, anchor):
        """What you can do with a thread: name it, note, pin, snooze, archive, details, its screen, close it."""
        name = t["name"]
        agentmux = lambda *a: subprocess.Popen([AGENTMUX, *a], start_new_session=True, stdout=subprocess.DEVNULL,
                                               stderr=subprocess.DEVNULL)
        picker = lambda kind: subprocess.Popen([os.path.join(os.path.dirname(os.path.abspath(__file__)), "agentpickgui.py"),
                                                kind, name], start_new_session=True)
        if t.get("side"):
            of, _, aid = name.partition("@")
            return self.menu(anchor, [
                ("\uf044", "Rename", lambda: picker("rename")),
                *([("\uf04d", "Stop", lambda: (self.send({"op": "stop", "thread": name}), self.say("Stopping the agent\u2026", "ok", 8)))]
                  if t["state"] == "working" else []),
                ("", None, None),
                ("\uf062", "Go to its thread", lambda: self.open_thread(of)),
                ("\uf15c", "Its thread's details", lambda: self.details_of(of)),
                ("\uea7a", "Its thread's screen", lambda: (self.open_thread(of), self.show_term())),
                ("", None, None),
                ("\uf00d", "Remove from the list", lambda: self.hide_agent(of, aid))])
        put, group = t["project"] in self.archived, t.get("group", 1)
        # what it can move past: a project's threads as the list has them, those of its own kind (in any other order nothing would move)
        near = [x["name"] for x in self.threads if x["project"] == t["project"] and x["kind"] == "agent" and x.get("parent") == t.get("parent")
                and x.get("depth", 0) == t.get("depth", 0) and x.get("group", 1) == group] if self.sort == "manual" and group < 3 else [name]
        i = near.index(name) if name in near else 0
        away = [("\uf187", ("Unarchive project", f"{lib.project_name(t['project'])} back in the list, with its threads"),
                 lambda: self.mark_project(t["project"], ""))] if put else [
            *[("\uf186", ("Snooze longer" if group == 3 else "Snooze", "Away for 30 minutes. Again: 2 hours, then until tomorrow at 9:00. "
                                                                       "It goes on, and is back sooner if it needs you"),
               lambda: agentmux("mark", "snooze", name))] * (group != 3 or lib.marks(name).get("zstep") != 2),   # (2: till tomorrow)
            *([("\uf185", "Wake up", lambda: agentmux("mark", "wake", name))] if group == 3 else []),
            ("\uf187", ("Unarchive", "Back in the list") if group == 4 else
             ("Archive", "Put away at the list\u2019s end until its next turn. Nothing of it stops"), lambda: agentmux("mark", "shelve", name))]
        items = [("\uf044", "Rename", lambda: picker("rename")),
                 ("\uf0c5", "Copy its name", lambda: self.main.get_clipboard().set(said_title(t) or name)),
                 ("\U000f082e", "Note", lambda: picker("note")),
                 *([] if put else [("\uf08d", "Unpin" if group == 0 else "Pin", lambda: agentmux("mark", "pin", name))]),   # (no place of its own there)
                 ("", None, None),
                 *away,
                 *([("\uf062", "Move up", lambda: self.move_thread(name, -1, near))] if i > 0 else []),
                 *([("\uf063", "Move down", lambda: self.move_thread(name, 1, near))] if i < len(near) - 1 else []),
                 ("", None, None),
                 ("\uf15c", "Details", lambda: self.details_of(name)),
                 *([("\uf071", ("Shared files\u2026", "What another thread changed too, within the hour"), lambda: self.shares_menu(t, anchor))] if self.shared(t) else []),
                 *([("\uf0e2", f"Show {t['hidden']} removed agent{'s' * (t['hidden'] != 1)}", lambda: lib.hide_side_agent(name, None))]
                   if t.get("hidden") else []),
                 *([] if t.get("app") else [("\uea7a", ("Show its screen", "The agent\u2019s own terminal, in this window"), lambda: (self.open_thread(name), self.show_term())),
                                            ("\uf120", ("Open in kitty", "The agent\u2019s own terminal, in a window of its own"), lambda: self.in_kitty(name))]),
                 ("", None, None),
                 ("\uf00d", ("Close thread…", "Its agent stops. The conversation is kept, to reopen"), lambda: self.close_thread(t))]
        self.menu(anchor, items)

    def hide_agent(self, of, aid):
        """One of Claude Code's own agents out of the list (its thread's menu brings it back); it isn't stopped by that."""
        if self.current == f"{of}@{aid}":
            self.open_thread(of)
        lib.hide_side_agent(of, aid)   # (the service sees the state change, and lists anew)

    def close_thread(self, t):
        """Its agent ends (asked first); the conversation stays among the closed ones to reopen."""
        title = said_title(t) or t["name"]
        d = Gtk.AlertDialog(message=f"Close {title}?", detail="Its agent stops. The conversation is kept: "
                                                              "reopen it from the project's closed threads.",
                            buttons=["Cancel", "Close thread"], cancel_button=0, default_button=0, icon="\uf27a")
        def done(dlg, res):
            try:
                if dlg.choose_finish(res) == 1 and t.get("app"):
                    self.send({"op": "close", "thread": t["name"]})
                    if self.current == t["name"]:
                        self.show_home()
                    self.drop_draft(t["name"])
                elif dlg.choose_finish(res) == 1:
                    lib.forget_thread(t["name"])
                    lib.agents("kill-session", "-t", f"={t['name']}")
                    if self.current == t["name"]:
                        self.show_home()
                    self.drop_draft(t["name"])
            except GLib.Error:
                pass
        d.choose(self.main.get_root(), None, done)

    def picked(self, row):
        if row in self.heads.values():
            return self.fold_projects(not row.folded, row.key) if row.holds else self.new_in(row.project)
        if row.fold:
            self.unfolded ^= {row.fold}
            if row.fold in self.unfolded:
                self.put_opened = row.fold
                self.slide(("put", row.fold), False)
                return self.paint_side()
            for r in self.cards + self.spaces:
                r.shut = self.hidden(r)
            self.slide(("put", row.fold), True)
            return self.paint_side()
        self.project = row.project
        if row.thread:
            self.open_thread(row.thread)
        else:
            self.search.set_text("")
            self.show_home()

    def thread(self):
        return self.find(self.current)

    def find(self, name):
        """The thread of that name; "thread@id": an agent Claude Code started in it."""
        of, _, aid = (name or "").partition("@")
        t = next((t for t in self.threads if t["name"] == of), None)
        a = next((a for a in t.get("agents") or [] if a["id"] == aid), None) if t and aid else None
        return t if not aid else self.side_thread(t, a) if a else None

    def side(self):
        """The conversation shown is one of Claude Code's own agents ("thread@id")."""
        return "@" in (self.current or "")

    # ---- the middle: a thread ----------------------------------------------------------------------
    def open_thread(self, name):
        was = self.shown_draft
        self.page_done()
        if self.current and self.current != name:
            self.send({"op": "unwatch", "thread": self.current})
        self.leave_chat()
        self.current = name
        t = self.find(name)
        if t and t.get("side"):
            self.kids_open[t["parent"]] = True
        if t and self.is_away(t) and "away" not in self.unfolded and not self.starting and not self.narrowed():
            self.unfolded.add("away")   # (opened from elsewhere: where it is shows)
            self.paint_side()
        at = None if name in self.rows else next((c.head for c in self.cards[::-1] if c.thread == name), None)   # (a pinned one's: its project's)
        if at in self.shut_projects() and not self.starting:   # opened from elsewhere (a key, the search, a link): its project shows it
            self.fold_projects(False, at)
        if t and t["project"] != self.project:   # its project is the window's (the terminals, New thread)
            self.project = t["project"]
        self.select_side()
        if was != name:
            self.finder.close(False)
            self.close_plan()
            self.plans, self.plan_seen = [], None
            self.card.plans([])
        self.all_items, self.items, self.running = [], {}, []
        self.left_run.forget()
        self.asides.paint([])   # (the thread's own come with it)
        self.rail.changed()   # (its dashes are the last chat's)
        self.effort, self.efforts, self.effort_unread = "", [], False
        self.model_key = self.effort_for = self.effort_key = None   # (asked anew: it may have been changed on its own screen)
        self.models_unread = self.models_asked = False
        self.context, self.model, self.ctx_window, self.tally = 0, "", 0, {}   # the last thread's, until this one's come
        self.stop_term()
        self.stack.set_visible_child_name("chat")
        self.enter_chat()
        self.swap_draft(was)
        self.shown_draft = self.draft_key()
        self.mark_drafts()
        self.watch(name)
        self.paint_head()
        self.paint_asks()
        self.terms_follow()
        self.text.grab_focus()

    def watch(self, name):
        self.send({"op": "watch", "thread": name})

    def show_home(self):
        was = self.shown_draft
        self.page_done()
        self.finder.close(False)
        self.close_plan()
        self.plans = []
        self.card.plans([])
        if self.current:
            self.send({"op": "unwatch", "thread": self.current})
        self.leave_chat()
        self.current = None
        self.stop_term()
        self.stack.set_visible_child_name("home")
        self.home_for = self.project
        self.home_title.set_text("What should we build in " if self.project else "Open a project to start")
        self.home_name.set_text(lib.project_name(self.project) if self.project else "")
        for w in (self.home_project, self.home_mark):
            w.set_visible(bool(self.project))
        self.home_sub.set_visible(not self.project)
        self.fill_projects()
        self.home_open.set_visible(not self.project)
        self.composer.set_visible(bool(self.project))
        (self.text if self.project else self.home_open).grab_focus()
        self.swap_draft(was)
        self.shown_draft = self.draft_key()
        self.mark_drafts()
        self.paint_closed()
        self.paint_head()
        self.agent_picked(self.home_agent)
        self.paint_asks()
        self.terms_follow()

    def new_thread(self):
        self.show_home()
        self.paint_side()
        self.text.grab_focus()

    def paint_queue(self):
        t = self.thread()
        # what the agent has but hasn't read (its own queue: only while a turn goes on, or it's one a stopped agent left)
        waits = self.waits[1] if t and self.waits[0] == self.current and t["state"] not in ("idle", "asleep", "done", "shell") else []
        items = [(text, None) for text in waits] + [(text, n) for n, text in enumerate((t or {}).get("queue") or [])]
        there, late = {" ".join(text.split()) for text, _n in items}, []
        for it in [it for it in self.going.get(self.current, ()) if not it["row"]]:   # sent just now: till it's in one of them
            if " ".join(it["text"].split()) in there:
                self.going[self.current].remove(it)
            else:
                late.append((it["text"], "going"))
        items += late
        self.hurried = {h for h in self.hurried if h[0] != self.current or h[1] in items}
        shown = self.current, items, sorted(self.hurried, key=repr), self.current in self.taking
        if shown == self.queue_shown:   # (made anew under the pointer, they'd flicker)
            return
        self.queue_shown = shown
        who = harness_name(t["harness"]) if t else ""
        gtkkit.clear(self.queue_box)
        self.queue_box.set_visible(bool(items))
        for at, (text, n) in enumerate(items):
            shots, words, marked = agentchat.place_images(text)
            words = agentchat.NUMBERED.sub("", words).strip()
            said = [agentchat.numbered(w, at) if marked else w for at, w in enumerate((agentchat.picture(p, 220, 110) for p in shots), 1) if w]
            if words or not said:
                said.append(agentchat.readable(agentchat.marked_lines(words or text.strip(), 4, "am-queue-text")))
            row = box(True, 2, box(True, 6, *said, classes=("am-queue-row", *(["sent"] if n == "going" else []))))   # a message not read yet: its bubble dashed
            row.set_halign(Gtk.Align.END)
            self.queue_box.append(row)
            if n is None and at + 1 < len(waits):   # (the agent reads its own all at once: said under the last one)
                continue
            if n == "going" or (self.current, (text, n)) in self.hurried:
                foot = box(False, 6, label("Sending\u2026", "am-queue-glyph"))
            elif n is None and self.current in self.taking:
                foot = box(False, 6, label("Taking it back\u2026" if len(waits) == 1 else "Taking them back\u2026", "am-queue-glyph"))
            else:
                it = "it" if n is not None or len(waits) == 1 else "them"
                says = label("Read after this step" if n is None else "Sent when it finishes", "am-queue-glyph")
                says.set_tooltip_text(f"{who} reads {it} after its current step" if n is None else f"Sent when {who} finishes")
                says.set_margin_end(8)
                dot = lambda: label("\u00b7", "am-queue-glyph")
                foot = box(False, 2, says, dot(),
                           button("Edit", lambda i=(text, n): self.edit_waiting(i), "flat", "am-queue-now", icon="\uf044",
                                  tooltip="Back in the box below, to change and send again. It isn't sent meanwhile." if it == "it" else
                                  f"{who} gives back all it hasn't read: together in the box below, to change and send again"),
                           dot(), button("Send now", lambda i=(text, n): self.send_now(i), "flat", "am-queue-now", icon="\U000f048a", tooltip=self.now_means(t, it)),
                           dot(), button("Delete" if it == "it" else "Delete all", lambda i=(text, n): self.delete_waiting(i), "flat", "am-queue-now", "am-queue-off", icon="\uf014",
                                  tooltip=f"{who} never reads {it}; its work goes on" if it == "it" else
                                  f"{who} gives back all it hasn't read, and never reads them; its work goes on. To keep some of them: Edit"))
            foot.set_halign(Gtk.Align.END)
            foot.set_size_request(-1, 24)   # (the same with its button gone)
            row.append(foot)

    @staticmethod
    def now_means(t, it):
        if t.get("app"):
            return f"Stops what it's doing and gives it {it}"
        return f"Reads {it} right away. A command that runs goes on in the background, an answer it's writing is cut short." if t["harness"] == "claude" \
            else f"Types {it} in now, while it works"

    def send_now(self, item):
        """A message that waits, given to the agent without waiting for its step or its turn to end."""
        name, (text, n), t = self.current, item, self.thread()
        key = name, item
        self.hurried.add(key)
        self.paint_queue()
        def over(ok):
            if key in self.hurried and not ok:
                self.say("Not sent: the agent has a question or a menu open. Answer that first.", "bad", 6)
            self.hurried.discard(key)
            self.paint_queue()
            return False
        if t.get("app"):   # (Codex: one turn at a time. The queue's first goes as soon as this one has stopped)
            items = lib.queued(name)
            if text in items:
                items.remove(text)
                lib.set_queue(name, [text] + items)
            self.send({"op": "stop", "thread": name})
            return GLib.timeout_add(8000, over, True)
        def run():
            try:
                ok = subprocess.run([AGENTMUX, "queue", "now", name, *([str(n)] if n is not None else [])], stdin=subprocess.DEVNULL,
                                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=40).returncode == 0
            except (OSError, subprocess.SubprocessError):
                ok = False
            GLib.timeout_add(4000 if ok else 0, over, ok)   # (it says so itself a moment later: the message is in the chat)
        threading.Thread(target=run, daemon=True).start()

    def edit_waiting(self, item):
        """A message that waits, back in the box to be changed. Claude Code's own queue only gives back all it holds."""
        name, (text, n) = self.current, item
        if self.answering():
            return self.say("Answer the question first: the box is for that now", "bad", 5)
        if n is not None:
            if not lib.unqueue(name, n, text):
                return self.say("It has just been sent", "bad", 4)
            t = self.thread()
            if t:
                t["queue"] = lib.queued(name)
            self.paint_queue()
            return self.back_in_box(name, text)
        self.take_back(name, lambda said: self.back_in_box(name, "\n\n".join(said)))

    def delete_waiting(self, item):
        """A message that waits, never sent (all of them, of Claude Code's own queue: take_back)."""
        name, (text, n) = self.current, item
        if n is None:
            return self.take_back(name, lambda said: self.say("Deleted" if len(said) == 1 else f"{len(said)} messages deleted", "ok", 4))
        if not lib.unqueue(name, n, text):
            return self.say("It has just been sent", "bad", 4)
        t = self.thread()
        if t:
            t["queue"] = lib.queued(name)
        self.paint_queue()

    def take_back(self, name, then):
        """What Claude Code has but hasn't read, out of its own queue: then(the messages), or it's said why not."""
        if name in self.taking:
            return
        self.taking.add(name)
        self.paint_queue()
        def over(said, why):
            self.taking.discard(name)
            if said:
                if self.waits[0] == name:   # (agentmuxd says so a moment later)
                    self.waits = name, []
                then(said)
            else:
                self.say(why, "bad", 6)
            self.paint_queue()
            return False
        def run():
            try:
                got = json.loads(subprocess.run([AGENTMUX, "queue", "back", name], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                                stderr=subprocess.DEVNULL, timeout=60).stdout)
            except (OSError, ValueError, subprocess.SubprocessError):
                got = {"messages": [], "why": "The agent didn't answer: look at its own screen"}
            GLib.idle_add(over, got["messages"], got["why"])
        threading.Thread(target=run, daemon=True).start()

    def back_in_box(self, name, text):
        """text in the thread's box again, before what you had begun to write there."""
        after = lambda was: text + (f"\n\n{was}" if (was or "").strip() else "")
        if name != self.shown_draft:   # (you went to another thread meanwhile)
            self.drafts[name] = after(self.drafts.get(name))
            self.mark_drafts()
            return self.drafts_soon()
        if self.answering():   # (a question came meanwhile: once that's answered)
            self.message = name, after(self.message[1] if self.message and self.message[0] == name else "")
            return self.say("It's in the box again once you've answered", "ok", 5)
        self.write(after(self.written()))
        self.text.grab_focus()

    def paint_tree(self):
        """Where a new thread works: the project's folder, said by its branch (each repo's, of several), or a new
        worktree. Not in git: nothing to choose."""
        on = lib.checkouts(self.project) if self.project else []
        self.in_tree = self.in_tree and bool(on)
        self.tree_pick.set_visible(bool(on) and not self.thread())
        if not on:
            return
        now = on[0][1] if len(on) == 1 else lib.repos_text([r for r, _ in on], whole=True)
        said = "\n".join(f"{os.path.basename(r)}: {b}" for r, b in on) if len(on) > 1 else now
        self.tree_pick.fill([(False, now), (True, f"New worktree \u00b7 {len(on)} repos" if len(on) > 1 else f"New worktree from {now}")],
                            self.in_tree, self.tree_picked)
        self.tree_pick.set_tooltip_text(f"A new branch and folder of its own, from\n{said}" if self.in_tree else
                                        f"Works in the project's folder, on\n{said}" if len(on) > 1 else f"Works in the project's folder, on {said}")

    def tree_picked(self, new):
        self.in_tree = new
        self.paint_tree()

    def tree_menu(self, pick):
        """Where a new thread works: on one of the project's branches (a click on another switches the folder to it) or in a
        new worktree. A project of several repos: its folder, and each repo's branch under it, which opens that one's list."""
        on = lib.checkouts(self.project)
        if not on:
            return
        many, (root, now) = len(on) > 1, on[0]
        def switch(root):
            return lambda: agentcard.branch_menu(self, pick, root)
        def go_to(name):
            return lambda: (self.tree_picked(False), self.switch(name, "local", root=root))
        apart = ("New worktree", (f"A folder of its own with all {len(on)} repos, each on a new branch" if many else
                                  "A folder of its own, on a new branch") + ". What isn't committed stays behind", "")
        worktree = ("\uf067", apart, lambda: self.tree_picked(True), self.in_tree)
        if many:
            items = [("\uf07b", ("Project folder", "Shared with the project's other threads", f"{len(on)} repos"),
                      lambda: self.tree_picked(False), not self.in_tree), worktree, ("", None, None)] + \
                [("\ue725", (os.path.basename(r), f"Switch {os.path.basename(r)} to another branch", b), switch(r)) for r, b in on]
        else:
            others = [n for n, how, _ in agentcard.branches(root) if how == "local"]
            items = [("\ue725", (now, "The project's folder, on this branch. Shared with its other threads"),
                      lambda: self.tree_picked(False), not self.in_tree)] + \
                [("\ue725", (n, f"Switches the project's folder to {n}, for its other threads too"), go_to(n), False) for n in others[:BRANCHES]] + \
                [("\uf002", (f"{len(others) - BRANCHES} more\u2026" if len(others) > BRANCHES else "Find or create\u2026",
                             "Every branch, also those only on GitHub, and a new one"), switch(root)), ("", None, None), worktree]
        self.menu(pick, items)

    def paint_head(self):
        t = self.thread()
        if self.call:
            self.call.set_state(GLib.Variant("s", self.current or ""))
        self.paint_queue()
        self.head.set_visible(bool(t or self.project))
        for w in (self.head_slash, self.diff_btn, self.info_btn, self.term_btn, self.about, self.whose_btn, self.branch, self.ctx, self.usage_box, self.card_btn):
            w.set_visible(bool(t))
        for w in (self.agent_pick, self.project_pick):
            w.set_visible(not t)
        self.paint_tree()
        self.account_pick.set_visible(not t and bool(self.account_pick.options))
        if self.project and self.project != getattr(self, "head_for", None):
            self.head_for = self.project
            gtkkit.clear(self.head_mark)
            self.head_mark.append(project_mark(self.project))
            self.head_name.set_text(lib.project_name(self.project))
        self.typed()
        self.paint_activity()   # (first: whether the card fits a new thread's page goes by its height)
        self.fit_card()
        self.paint_mode(t)
        if self.plan.get_visible():   # (not only as the state changes: one repaint that failed left it "answering" for good)
            self.plan.ready_again()
        if (t and (t["name"], t["state"])) != self.screen_key:
            self.screen_key = t and (t["name"], t["state"])
            if self.on_screen and self.on_screen.ask["thread"] != self.current:   # (its own: ask_screen looks whether it still asks)
                self.drop_screen()
            GLib.timeout_add(300, self.ask_screen)
        waits = self.plan_waits()
        if (waits and (waits["text"], waits["via"])) != self.plan_seen:   # (Codex's: said by the thread's state)
            self.plan_seen = waits and (waits["text"], waits["via"])
            self.paint_asks()
        if not t:   # a new thread's page: the project, its card and its terminals
            if self.at_home():
                self.card_btn.set_visible(True)
                self.paint_card(self.project, None)
            self.head_title.set_text("")
            self.paint_start_model()
            self.working.set_opacity(0)
            self.spin.turn(False)
            self.left_run.paint([])
            self.asides.paint([])
            return
        self.head_title.set_text(said_title(t) or t["name"])
        self.term_btn.set_visible(not t.get("app"))   # an app thread (Codex) has no screen of its own here
        whose = t["harness"] in lib.ACCOUNT_AGENTS
        self.whose_btn.set_visible(whose)
        if whose:
            self.whose.set_text(lib.account_label(t["harness"], t["account"] or "main"))
        self.paint_card(self.folder_of(t), (t["name"], t["state"]))
        wrong = t["state"] in ("error", "shell")   # the rest is said by the list, the line over the box, the question
        self.about.set_visible(wrong)
        self.about.set_text(STATE_WORD[t["state"]] if wrong else "")
        self.paint_model(t)
        self.paint_effort(t)
        window = self.window_of(t)
        self.ctx.set_visible(bool(self.context and window))
        self.ctx_cut = False
        if self.context and window:
            used = min(1.0, self.context / window)
            self.fill_meter(self.ctx_bar, self.ctx_label, 100 * used)
            self.ctx.set_tooltip_text(f"Its context: {self.context:,} of {window:,} tokens"
                                      + (", then it compacts itself" if t["harness"] == "claude" else ""))
        self.paint_usage(t)
        self.fit_strip()
        self.paint_working(t)

    # as Claude Code's /model lists them (2.1.358); a newer one a thread is seen to use takes its family's place
    MODEL_SAYS = {"opus": "Complex work and everyday tasks", "sonnet": "Efficient for simpler tasks",
                  "fable": "Your toughest challenges", "haiku": "Fastest, for quick answers"}
    OLDER_MODELS = [("claude-opus-5-5", "Opus 5.5"), ("claude-sonnet-5-5", "Sonnet 5.5"), ("claude-fable-5-1", "Fable 5.1"),
                    ("claude-haiku-4-5", "Haiku 4.5"), ("claude-sonnet-5", "Sonnet 5"), ("claude-opus-5", "Opus 5"),
                    ("claude-fable-5", "Fable 5"), ("claude-opus-4-8", "Opus 4.8"), ("claude-opus-4-7", "Opus 4.7"),
                    ("claude-opus-4-6", "Opus 4.6")]   # its "More models"
    CLAUDE_MODELS = {"opus": "Opus 5.6", "sonnet": "Sonnet 5.6", "fable": "Fable 5.2", "haiku": "Haiku 5.5"}

    def claude_models(self, shown):
        family = shown.split(" ")[0].lower()
        known = self.CLAUDE_MODELS.get(family)
        number = lambda name: [int(n) for n in re.findall(r"\d+", name)]
        if known and number(shown) > number(known):
            type(self).CLAUDE_MODELS = {**self.CLAUDE_MODELS, family: shown}
        return list(self.CLAUDE_MODELS.items())

    def paint_model(self, t):
        """Claude: a picker that types /model <name> into it (as you would); Codex: its app-server's models, used from
        your next message (one in a terminal: picked in its /model); the others: the model's name."""
        key = (t["name"], self.model, t["harness"])
        if getattr(self, "model_key", None) == key:
            return
        self.model_key = key
        shown = lib.pretty_model(self.model) if self.model else ""
        self.model_pick.lead = lambda _v, h=t["harness"]: agent_mark(h)
        self.model_pick.slot.set_visible(True)
        self.model_pick.set_visible(True)
        self.model_pick.set_sensitive(not t.get("side"))
        if t.get("side"):   # its thread chose it
            self.popular = 1
            self.model_pick.fill([(self.model, shown or harness_name(t["harness"]))], self.model, lambda _v: None)
            self.model_pick.caret.set_visible(False)
        elif t["harness"] == "claude" and not t.get("app"):
            shown = shown or lib.configured_model("claude")   # nothing said yet: what it starts with
            opts = self.claude_models(shown)
            now = next((a for a, name in opts if name == shown or a == shown.lower()), "")
            self.popular = len(opts)
            opts += [m for m in self.OLDER_MODELS if m[1] not in dict(opts).values()]
            now = now or next((a for a, name in opts if name == shown), "")
            if shown and not now:   # one it doesn't list
                opts.append(("", shown))
            self.model_pick.fill(opts, now, lambda v: v and self.send({"op": "send", "thread": self.current, "text": f"/model {v}"}))
        else:
            self.popular = 1
            self.model_pick.fill([(self.model, shown or harness_name(t["harness"]))], self.model, lambda _v: None)
            self.model_pick.caret.set_visible(True)
            if t["harness"] in ("codex", "agy", "opencode"):
                self.send({"op": "models", "thread": t["name"]})

    def start_key(self):
        """Whose models a new thread has: (agent, account). Claude Code's are the same on each."""
        return self.home_agent, "" if self.home_agent == "claude" else self.home_account or "main"

    def start_offer(self):
        """(its models [[id, name, levels, its usual level]], its usual one's id, whether it's only known once asked for)."""
        harness, account = key = self.start_key()
        if harness == "claude":
            shown = lib.configured_model(harness)
            opts = self.claude_models(shown)
            usual = next((a for a, name in opts if name == shown or a == shown.lower()), "")
            opts += [m for m in self.OLDER_MODELS if m[1] not in dict(opts).values()]
            usual = usual or next((a for a, name in opts if name == shown), "")
            return [[i, n, modes.CLAUDE, ""] for i, n in opts], usual, False   # (the level: start_choice)
        known = self.start_models.get(key)
        if (not known or time.time() - known["asked"] > 3600) and self.conn and self.project:   # (a plan, or its settings, may change)
            self.start_models[key] = {"models": [], "usual": "", "unread": True, **(known or {}), "asked": time.time()}
            self.send({"op": "start_models", "harness": harness, "account": account, "project": self.project})
            known = self.start_models[key]
        return (known["models"], known["usual"], bool(known.get("unread"))) if known else ([], "", True)

    def start_choice(self):
        """(its model's id, the level) a new thread starts on, as shown; then the same as its agent is told: only what isn't its
        usual anyway."""
        models, usual, _unread = self.start_offer()
        key, rows = self.start_key(), {m[0]: m for m in models}
        model = self.home_model[2] if self.home_model and self.home_model[:2] == key and self.home_model[2] in rows else usual
        if model in rows:
            levels, level = rows[model][2:]
            if key[0] == "claude":
                level = modes.claude_default(self.home_account or "main", model)
        else:   # its usual one isn't known: the levels any of its models has
            levels, level = modes.ordered(l for m in models for l in m[2]), ""
        picked = self.home_level[2] if self.home_level and self.home_level[:2] == (key[0], self.home_account or "main") and self.home_level[2] in levels else ""
        tell = model if model != usual or picked and key[0] == "opencode" else ""   # (opencode's level is its model's)
        return levels, model, picked or level, tell, picked or (level if tell and key[0] == "agy" else "")   # (agy's model is named with one)

    def paint_start_model(self):
        """The model a new thread starts on and how hard it thinks, beside its agent: its usual ones until you pick others, for that thread."""
        pick, key = self.model_pick, self.start_key()
        models, usual, unread = self.start_offer()
        self.model_key = self.effort_key = self.effort_for = None   # (a thread's own, drawn again when one is shown)
        on = key[0] in self.STARTS_ON
        pick.set_visible(on)
        self.effort_pick.set_visible(False)
        if not on:
            return
        self.start_levels, model, level, *_ = self.start_choice()
        pick.lead = None   # (the agent's logo is beside it)
        pick.slot.set_visible(False)
        opts = [(m[0], m[1]) for m in models]
        self.popular = len(self.CLAUDE_MODELS) if key[0] == "claude" else len(opts) if len(opts) <= 6 else 5
        if not usual:
            opts.insert(0, ("", (not models or key[0] == "claude") and lib.configured_model(key[0]) or "Usual model"))
            self.popular += 1
        def picked(v):
            self.home_model = (*key, v) if v != usual else None
            self.paint_start_model()
        pick.fill(opts, model, picked)
        pick.caret.set_visible(True)
        said = lambda l: EFFORT.get(l, (l.capitalize() or "Effort",))[0]
        def level_picked(v):
            self.home_level = (key[0], self.home_account or "main", v)
            self.paint_start_model()
        effort = self.effort_pick
        effort.set_visible(bool(self.start_levels or unread))
        effort.fill([(l, said(l)) for l in self.start_levels] + ([] if level in self.start_levels else [(level, said(level))]), level, level_picked)
        effort.caret.set_visible(True)
        for p in (pick, effort):
            p.set_sensitive(not self.start_asked or self.start_asked[0] != key)

    STARTS_ON = ("claude", "codex", "agy", "opencode")

    def got_start_models(self, m):
        key = m["harness"], m["account"]
        asked = self.start_asked if self.start_asked and self.start_asked[0] == key else None
        if asked and m.get("unread") and not m.get("ask"):   # (the answer to an earlier, quiet question: yours is on its way)
            return
        if asked:
            self.start_asked = None
        if m["models"] or key not in self.start_models:
            self.start_models[key] = {"models": m["models"], "usual": m.get("usual", ""), "unread": not m["models"], "asked": time.time()}
        if self.current or key != self.start_key():
            return
        self.paint_start_model()
        if asked and not self.start_models[key]["models"]:
            self.say(f"{harness_name(key[0])} didn't say which models it has: try again in a moment", "bad", 6)
        elif asked and asked[1] == "model":
            self.model_menu(self.model_pick)
        elif asked and self.start_levels:
            self.effort_menu(self.effort_pick)
        elif asked:
            self.say("This model has no effort levels", "ok", 5)

    start_asked = None   # ((agent, account), "model" or "effort"): that list opens once it's there

    def ask_start(self, which):
        """What it can start on isn't known yet: asked for, and the list you clicked opens with the answer. Says whether it was."""
        key = self.start_key()
        if not self.start_offer()[2]:
            return False
        self.start_asked = key, which
        self.send({"op": "start_models", "harness": key[0], "account": key[1], "project": self.project, "ask": True})
        self.paint_start_model()
        return True

    def model_menu(self, pick):
        """The models: the popular ones with what each is for, the others on a page beside them. A new thread's: what it starts on."""
        t = self.thread() if self.current else None
        harness = t["harness"] if t else self.home_agent
        if not t and self.ask_start("model"):
            return
        if t and self.models_unread:   # agy, opencode: read from their own list first
            self.models_asked = True
            pick.set_sensitive(False)
            self.send({"op": "models", "thread": self.current, "ask": True})
            return
        claude = harness == "claude"
        pop = Gtk.Popover(css_classes=["am-menu", "am-models"], has_arrow=False, position=Gtk.PositionType.TOP)
        def row(value, name, big):
            fam = name.split(" ")[0].lower()
            lead = agentlogos.family(fam, 18 if big else 13) if claude else None   # (the others: one logo, in the heading)
            if claude and not big:
                lead.add_css_class("small")
            words = box(False, 8, label(name, "am-model-name"))
            if value == pick.value:
                words.append(gtkkit.icon("\uf00c", "am-tick", size=14))
            if big and claude and fam in self.MODEL_SAYS:
                words.append(label(self.MODEL_SAYS[fam], "am-model-says"))
            words.set_hexpand(True)
            words.set_valign(Gtk.Align.CENTER)
            b = Gtk.Button(child=box(False, 10, *([lead] if lead else []), words), css_classes=["flat", "am-menu-item", "am-model"])
            if value == pick.value:
                b.add_css_class("chosen")
            b.connect("clicked", lambda *_: (pop.popdown(), (value or not t) and value != pick.value and pick.choose(value)))
            return b
        head = box(False, 8, agent_mark(harness), label(harness_name(harness), "am-models-head"), classes=("am-models-top",))
        rows = box(True, 3, head)
        pages = Gtk.Stack(transition_type=Gtk.StackTransitionType.SLIDE_LEFT_RIGHT, transition_duration=180)
        pages.add_named(rows, "popular")
        first, rest = pick.options[:self.popular], pick.options[self.popular:]
        for value, name in first:
            rows.append(row(value, name, True))
        if rest:
            older = box(True, 1)
            for value, name in rest:
                older.append(row(value, name, False))
            scroll = gtkkit.gliding(Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER, vexpand=True, child=older))
            def line(glyph, text, to, *after):
                name = label(text, "am-model-name")
                name.set_hexpand(True)
                b = Gtk.Button(child=box(False, 10, *([gtkkit.icon(glyph, "am-caret", size=12)] if not after else []), name, *after),
                               css_classes=["flat", "am-menu-item", "am-models-more"])
                b.connect("clicked", lambda *_: pages.set_visible_child_name(to))
                return b
            rows.append(line("", "More models", "older", label(str(len(rest)), "am-count"), gtkkit.icon("\uf054", "am-caret", size=11)))
            # a page beside it, of the same size: a popup that grew while open could lose its place and close
            pages.add_named(box(True, 3, line("\uf060", "More models", "popular"), scroll), "older")
        if not t:
            rows.append(label("For this thread only", "am-models-note"))
        elif harness != "codex":
            rows.append(label("Also becomes the default for new threads", "am-models-note"))
        if pick.value in dict(rest):
            pages.set_visible_child_name("older")
        pop.set_child(pages)
        pop.set_parent(pick)
        pop.connect("closed", lambda p: GLib.idle_add(lambda: p.unparent() and False))
        pop.popup()

    def paint_effort(self, t):
        """The level it thinks at, beside its model. Its model's levels are asked for once, and again for another model."""
        if not t:
            return
        if t.get("side"):
            return self.effort_pick.set_visible(False)
        asked = (t["name"], self.model)
        if getattr(self, "effort_for", None) != asked:
            self.effort_for = asked
            self.effort_asked = False
            self.send({"op": "efforts", "thread": t["name"]})
        key = (t["name"], self.effort, tuple(self.efforts), self.effort_unread)
        if getattr(self, "effort_key", None) == key:
            return
        self.effort_key = key
        self.effort_pick.set_visible(bool(self.efforts or self.effort_unread))
        opts = [(l, EFFORT.get(l, (l.capitalize(),))[0]) for l in self.efforts]
        if self.effort not in self.efforts:   # not known yet, or a level it doesn't list
            opts.append((self.effort, EFFORT.get(self.effort, (self.effort.capitalize() or "Effort",))[0]))
        self.effort_pick.fill(opts, self.effort, lambda l: self.send({"op": "effort", "thread": self.current, "level": l}))
        self.effort_pick.caret.set_visible(True)

    def effort_menu(self, pick):
        t = self.thread() if self.current else None
        if not t and (self.current or self.ask_start("effort")):
            return
        if t and self.effort_unread:   # opencode: read from its own list first, once per model
            self.effort_asked = True
            pick.set_sensitive(False)
            self.send({"op": "efforts", "thread": self.current, "ask": True})
            return
        pop = Gtk.Popover(css_classes=["am-menu", "am-models", "am-efforts"], has_arrow=False, position=Gtk.PositionType.TOP)
        rows = box(True, 3, label("Effort", "am-models-head", "am-models-top"))
        for level in self.efforts if t else self.start_levels:
            name, says, _full = EFFORT.get(level, (level.capitalize(), "", 0))
            words = box(False, 8, label(name, "am-model-name"),
                        *([gtkkit.icon("\uf00c", "am-tick", size=14)] if level == pick.value else []),
                        *([label(says, "am-model-says")] if says else []))
            words.set_hexpand(True)
            b = Gtk.Button(child=box(False, 12, Gauge(level), words), css_classes=["flat", "am-menu-item", "am-model"])
            if level == pick.value:
                b.add_css_class("chosen")
            b.connect("clicked", lambda *_, l=level: (pop.popdown(), l != pick.value and pick.choose(l)))
            rows.append(b)
        note = {"claude": "Also the default for new threads, except Max", "agy": "Also the default for new threads",
                "opencode": "opencode keeps it for this model"}.get(t["harness"] if t else "", "For this thread only")
        rows.append(label(note, "am-models-note"))
        pop.set_child(rows)
        pop.set_parent(pick)
        pop.connect("closed", lambda p: GLib.idle_add(lambda: p.unparent() and False))
        pop.popup()

    def got_models(self, m):
        if m.get("thread") != self.current:
            return
        asked, self.models_asked = self.models_asked, False
        self.model_pick.set_sensitive(True)
        if m.get("named"):   # agy, opencode: their lists have names; the one in use as their own screen says it
            self.models_unread = m["unread"]
            opts, now = [(i, n) for i, n in m["models"]], m.get("now") or ""
            if now not in dict(opts):
                opts.insert(0, (now, now or harness_name(self.thread()["harness"])))
            self.popular = len(opts) if len(opts) <= 6 else 5
            self.model_pick.fill(opts, now, lambda v: self.send({"op": "model", "thread": self.current, "model": v}))
            self.model_pick.caret.set_visible(True)
            if m.get("why"):
                self.say(m["why"], "bad", 6)
            elif asked and not self.models_unread:
                self.model_menu(self.model_pick)
            if m.get("changed"):   # another model: other levels
                self.efforts, self.effort, self.effort_for = [], "", None
                self.paint_effort(self.thread())
            return
        if not m.get("models"):
            return
        opts = [(i, n) for i, n in m["models"]]
        self.model = m.get("now") or self.model   # (one in a terminal: what it says it's on)
        self.model_key = (self.current, self.model, "codex")
        if m.get("why"):
            self.say(m["why"], "bad", 6)
        if self.model and self.model not in dict(opts):
            opts.insert(0, (self.model, self.model))
        self.popular = min(4, len(opts))
        self.model_pick.fill(opts, self.model or opts[0][0], lambda v: self.send({"op": "model", "thread": self.current, "model": v}))
        self.paint_effort(self.thread())

    def paint_working(self, t):
        """Its line keeps its room while nothing works: coming and going, it pushed the whole chat up and down."""
        chat = self.stack.get_visible_child_name() == "chat"
        if t["state"] == "working":
            self.sent_at.pop(t["name"], None)
        begins = time.time() - self.sent_at.get(t["name"], 0) < STARTS and t["state"] not in ("needs", "shell")   # you wrote just now: it's about to
        last = next((i for i in reversed(self.all_items) if i.get("compact") not in ("done", "failed")), {})   # (compacted between turns; within one, that goes on)
        over_now = last.get("turn") and not any(it["row"] for it in self.going.get(t["name"], ()))   # ("Worked for 7s" is there: its state follows)
        # (compacting comes after a turn's end, by your /compact or by itself: that line is no sign it's over)
        on = chat and (t["state"] == "working" and (not over_now or self.compacts()) or begins)
        self.paint_wait(t, on)
        # (what an agent started before this one left running ended with it, unsaid)
        # (nor one of its agents that has finished, or was stopped in its own screen)
        over = {a["id"] for a in t.get("agents") or [] if a["state"] != "working"}
        self.left_run.paint([i for i in self.running if (i.get("ts") or 0) >= t["created"] and i.get("task") not in over]
                            if chat and t["state"] not in ("shell", "asleep") else [], t["name"])
        if t["state"] == "working":
            self.work_since.setdefault(t["name"], time.time())
        else:
            self.work_since.pop(t["name"], None)
        self.working.set_opacity(1 if on else 0)
        self.spin.turn(on and not self.latest_btn.get_visible())
        if on and not self.work_tick:
            self.work_tick = GLib.timeout_add_seconds(1, self.tick_working)
        if (on or chat and t["state"] == "working") and not self.say_tick:
            self.said_at = time.time()
            self.say_tick = GLib.timeout_add(200, self.look_says)
        self.tick_working(again=False)

    def look_says(self):
        """What it says and does now, asked for while it works: five times a second as the words come, else twice."""
        self.say_tick = 0
        t = self.thread()
        seen = self.working.get_opacity() > 0
        if not t or t["harness"] != "claude" or t.get("side") or not seen and t["state"] != "working":
            self.status, self.compact_since = {}, 0
            return False
        if getattr(self.host, "shown", True):
            self.send({"op": "saying", "thread": t["name"]})
        self.say_tick = GLib.timeout_add(1000 if not seen else 200 if time.time() - self.said_at < 3 else 500, self.look_says)
        return False

    def compacts(self):
        return self.status.get("what") == "compact" or agentchat.compacts(self.all_items) \
            or time.time() - self.sent_compact.get(self.current, 0) < STARTS

    def tick_working(self, again=True):
        t = self.thread()
        if not t or not self.working.get_opacity():
            self.work_tick = 0
            return False
        starts = t["name"] in self.sent_at
        if again and starts and time.time() - self.sent_at[t["name"]] > STARTS:   # nothing came of it
            del self.sent_at[t["name"]]
            self.work_tick = 0
            self.paint_working(t)
            return False
        now = time.time()
        # since this window saw it start, or since what you sent, when that was before (the window opened in the middle)
        last = next((i for i in reversed(self.all_items) if i.get("turn") or i["kind"] == "user" and i.get("ts")), {})
        since = now if starts else min(self.work_since.get(t["name"], now), last.get("ts") or now)
        if self.compacts():
            if not self.compact_since:   # (after a turn its screen counts this alone, within one all of the turn)
                self.compact_since = now - (self.status.get("secs", 0) if last.get("turn") else 0)
            secs, tokens = int(now - self.compact_since), self.status.get("tokens")
            self.working_label.set_text("Compacting the conversation" + (f" for {agentchat.lasted(secs)}" if secs > 0 else ""))
            self.working_at.set_text(f"{tokens} token{'s' * (tokens != '1')} written" if tokens else "")
            return again
        self.compact_since = 0
        secs = int(now - since)
        words, at = agentchat.doing(self.all_items, sum(a["state"] == "working" for a in t.get("agents") or []))
        held = int(now - at) if at else 0
        if words == "Thinking" and (self.doing_now or self.saying[0]):   # (its screen knows before its log)
            words = self.doing_now or "Writing"
        if self.status.get("what") == "retry":
            s = self.status
            words, held = f"{s['why']}, trying again in {s['in']} ({s['try']} of {s['of']})", 0
        self.working_label.set_text(f"Working for {agentchat.lasted(secs)}" if secs > 0 else "Working")
        self.working_at.set_text(words + (f", {agentchat.lasted(held)}" if held >= 10 else ""))   # (a step that takes its time)
        return again

    def paint_usage(self, t):
        """The account's limits (what the agents wrote last: no asking their servers),
        read again at most once a minute."""
        if t["harness"] not in lib.ACCOUNT_AGENTS:
            return self.usage_box.set_visible(False)
        key = (t["harness"], t["account"] or "main")
        at, shown = self.usage_seen.get(key, (0, []))
        if time.time() - at > 60:
            wins = self.limits_of(*key)
            tip = lambda w: f"{w[0]}: {round(w[1])}% used" + (f", resets {agentpickgui.until(w[2])}" if w[2] else "")
            # an account's own two; agy has one per group of models: the fullest, that tells of them all
            some = [(w, tip(w)) for w in wins] if len(wins) < 3 else [(max(wins, key=lambda w: w[1]), "\n".join(map(tip, wins)))]
            shown = [({"weekly": "Week", "monthly": "Month"}.get(w[0], w[0]), w[1], agentpickgui.until(w[2]).rpartition(" \u00b7 ")[2] if w[1] >= 90 and w[2] else "", said) for w, said in some]
            self.usage_seen[key] = (time.time(), shown)
        self.usage_box.set_visible(bool(shown))
        if shown != getattr(self, "usage_now", None):
            self.usage_now = shown
            gtkkit.clear(self.usage_box)
            for name, pct, back, said in shown:
                whole, bar, words = self.meter(name, Ring())
                self.fill_meter(bar, words, pct)
                if back:   # nearly used up: when there's more
                    whole.append(label(f"resets {back}", "am-meter-name"))
                b = self.meter_button(whole, self.thread_account)
                b.set_tooltip_text(said)
                self.usage_box.append(b)
            GLib.idle_add(self.fit_strip)

    @staticmethod
    def meter_button(inner, fn):
        """A meter under the box, by itself: pointed at, only this one lights."""
        b = Gtk.Button(child=inner, css_classes=["flat", "am-pick"], valign=Gtk.Align.CENTER)
        b.connect("clicked", fn)
        return b

    @staticmethod
    def meter(name, ring=None):
        """A name, a thin bar and the percent, or a ring before them: (all of it, the bar or ring, the percent's label)."""
        words = label("", "am-pct", xalign=1.0)
        if ring:
            return box(False, 6, ring, label(name, "am-meter-name"), words, classes=("am-meter",)), ring, words
        bar = Gtk.LevelBar(min_value=0, max_value=1, css_classes=["am-ctx"], valign=Gtk.Align.CENTER)
        for offset in ("low", "high", "full"):   # (GTK's own colours for a level: ours are by class)
            bar.remove_offset_value(offset)
        bar.set_size_request(36, -1)
        return box(False, 6, label(name, "am-meter-name"), bar, words, classes=("am-meter",)), bar, words

    @staticmethod
    def fill_meter(bar, words, pct):
        """Quiet until it matters: amber from 75%, red from 90%."""
        bar.set_value(min(1.0, pct / 100))
        words.set_text(f"{round(pct)}%")
        for w in (bar, words):
            for c, on in (("warn", 75 <= pct < 90), ("high", pct >= 90)):
                (w.add_css_class if on else w.remove_css_class)(c)

    def clear_chat(self):
        self.folding = 0
        self.blank.set_visible(False)
        self.chat.clear()
        self.stand_in = False
        self.items, self.made, self.keep_from_end = {}, 0, None
        if self.make_tick:
            GLib.source_remove(self.make_tick)
            self.make_tick = 0

    def paint_chat(self):
        """The thread anew: its newest screenful at once, the messages before that between the next frames."""
        self.lift_going()
        self.clear_chat()
        self.made = len(self.all_items)
        self.paint_more()
        room, wide = 1.3 * max(600, self.chat_scroll.get_height()), min(COLUMN, self.chat_scroll.get_width() or COLUMN) - 100
        while self.made and room > 0:
            for w in self.make_before():
                room -= w.measure(Gtk.Orientation.VERTICAL, max(wide, w.measure(Gtk.Orientation.HORIZONTAL, -1)[0]))[1]
        self.rail.changed()
        self.make_later()
        if self.all_items:
            self.unanswered.pop(self.current, None)
            for i in self.all_items[-6:]:
                if i["kind"] == "user":
                    self.arrived(self.current, i["text"], i.get("ts") or 0)
            self.show_going()
        else:
            self.paint_unanswered()
        self.paint_head()
        if self.stick:
            self.end_soon()

    # ---- the chats you left, still made ----
    ROOM = "chat", "items", "all_items", "first", "made", "open_step", "context", "model", "ctx_window", "effort", "running", "tally"

    def leave_chat(self):
        """Another thread is next: this one's chat is hidden, not taken apart. Made anew, a chat took a third of a second."""
        self.finder.close(False)
        self.lift_going()
        self.saying, self.doing_now, self.status, self.compact_since = ("", None), "", {}, 0
        if not self.current or not self.all_items or self.stand_in:
            return self.clear_chat()
        if self.make_tick:
            GLib.source_remove(self.make_tick)
            self.make_tick = 0
        self.folding, self.keep_from_end = 0, None
        if len(self.chat.rows) > LEFT:
            self.cut_to(LEFT)
        self.drop_room(self.current)
        self.rooms[self.current] = {k: getattr(self, k) for k in self.ROOM}
        self.chat.set_visible(False)
        while len(self.rooms) > ROOMS:
            self.drop_room(next(iter(self.rooms)))
        self.chat = agentchat.Column()
        self.chat.follow(self.chat_scroll.get_vadjustment())
        self.chats.prepend(self.chat)
        self.clear_chat()

    def enter_chat(self):
        """The thread's chat as you left it, at its newest message; what was said since comes with the next event."""
        self.clear_chat()
        self.stick = True
        room = self.rooms.pop(self.current, None)
        if room:
            self.chats.remove(self.chat)
            self.chat.end()
            for k, v in room.items():
                setattr(self, k, v)
            self.chat.set_visible(True)
            self.behind = True   # (its end, once it's laid out)
            self.rail.changed()
            self.show_going()
            self.make_later()
        elif self.unanswered.get(self.current) or self.first_words:
            self.paint_unanswered()
            self.blank.set_visible(False)   # (that it's empty isn't known yet)

    def drop_room(self, name):
        room = self.rooms.pop(name, None)
        if room:
            self.chats.remove(room["chat"])
            room["chat"].end()

    def since(self, items, first):
        """What's new in the thread's items, for the chat there is: ops as agentmuxd's. None: it's to be made anew (another
        conversation, gone back to an earlier message, or a lot was said)."""
        end = self.first + len(self.all_items)
        if not self.all_items or self.stand_in or not first < end <= first + len(items):
            return None
        ops = []
        for i in items:
            if i["id"] < self.first:   # (a row it no longer has: "Show earlier")
                continue
            if i["id"] >= end:
                ops.append(("add", i))
            elif i != (was := self.all_items[i["id"] - self.first]):
                if i["kind"] != was["kind"] or i.get("ts") != was.get("ts") or i["kind"] == "user" and i["text"] != was["text"]:
                    return None
                ops.append(("set", i))
        return ops if len(ops) < 40 else None

    def take(self, ops):
        """New items, and those that changed."""
        lifted = any(op == "add" for op, _i in ops) and self.lift_going()
        for op, item in ops:
            if op == "add":
                if item["kind"] == "user":
                    self.arrived(self.current, item["text"], item.get("ts") or 0, True)
                self.all_items.append(item)
                self.append_item(item)
                continue
            if 0 <= item["id"] - self.first < len(self.all_items):
                self.all_items[item["id"] - self.first] = item
            if item["id"] in self.items:   # (its row may still be to come)
                was = self.items[item["id"]]
                if isinstance(was, agentchat.Steps):
                    was.update(item)
                else:   # a message whose images' files are known now, or an answer with more words
                    self.items[item["id"]] = agentchat.item_widget(item)
                    if item["kind"] == "text":
                        self.items[item["id"]].acts.set_visible(was.acts.get_visible())
                    self.chat.swap(was, self.items[item["id"]])
                    self.rail.changed()
        if lifted:
            self.show_going()

    # ---- what you just sent, before the agent has it (it's typed into its terminal: a second or so) ----
    def sent_now(self, text):
        """Shown at once: in the chat, or in its queue while it works."""
        t = self.thread()
        if t and not self.side() and text.split()[0] == "/compact" and t["state"] not in ("working", "busy", "needs"):
            self.sent_compact[self.current] = self.sent_at[self.current] = time.time()
            self.compact_since, self.keep_from_end = 0, None
            self.stick = self.behind = self.glides = True   # (its line ends the chat: seen, also when you had scrolled up)
            self.chat.queue_resize()
            return self.paint_working(t)
        self.sent_compact.pop(self.current, None)
        if not t or self.side() or text[0] in "/!" or not self.all_items:   # (a command isn't a message; an empty chat: paint_unanswered)
            return
        name = self.current
        it = {"text": text, "at": time.time(), "row": t["state"] not in ("working", "busy", "needs"), "shown": None}
        self.going.setdefault(name, []).append(it)
        if it["row"]:
            self.sent_at[name] = time.time()
            self.paint_working(t)
        GLib.timeout_add_seconds(90, lambda: self.gone(name, it) and False)   # (never said: not left there for good)
        if it["row"]:
            self.show_going()
            self.stick = self.behind = self.glides = True
            self.chat.queue_resize()
        else:
            self.paint_queue()

    def show_going(self):
        """At the chat's end; the row made once, it comes in only then."""
        if self.saying[0] and not self.saying[1]:
            w = agentchat.Growing(self.saying[0])
            self.saying = self.saying[0], w
            self.chat.append(w)
        for it in self.going.get(self.current, ()):
            if it["row"] and not (it["shown"] and it["shown"].get_parent()):
                if not it["shown"]:
                    w = it["shown"] = agentchat.item_widget({"kind": "user", "text": it["text"], "images": 0, "id": -1})
                    w.acts.set_sensitive(False)
                    w.add_css_class("sent")
                    GLib.timeout_add(400, lambda w=w: w.remove_css_class("sent"))
                self.chat.append(it["shown"])

    def lift_going(self):
        """Out of the chat, for what comes before them."""
        text, w = self.saying
        if w:
            self.saying = text, None
            if w.get_parent():
                self.chat.pop(w)
            agentchat.free(w)
        rows = [it["shown"] for it in self.going.get(self.current, ()) if it["shown"] and it["shown"].get_parent()]
        for w in rows:
            self.chat.pop(w)
        return bool(rows or w)

    def says(self, text):
        """What it says now, before its log has it: shown until that does, growing with each line."""
        if text == self.saying[0]:
            return
        near_end = self.at_end()
        w = self.saying[1]
        if text and w and w.get_parent():
            self.saying = text, w
            w.set(text)
            self.glides = self.glides or self.stick   # (the chat moves up with it, it doesn't jump)
            return
        self.lift_going()
        self.saying = text, None
        if self.all_items and not self.stand_in:
            self.show_going()
        if near_end:
            self.stick = self.glides = True

    def arrived(self, name, text, ts=0, new=False):
        """The agent has it, in its own words' form (new: a message of yours came just now, so the oldest one if none is the same)."""
        mine = self.going.get(name, [])
        same = lambda s: " ".join(s.split())
        it = next((it for it in mine if same(it["text"]) == same(text) and (not ts or ts >= it["at"] - 5)), mine[0] if new and mine else None)
        if it:
            self.gone(name, it)

    def gone(self, name, it):
        mine = self.going.get(name, [])
        if it in mine:
            mine.remove(it)
            if it["shown"] and it["shown"].get_parent():
                self.chat.pop(it["shown"])
            if it["shown"]:
                agentchat.free(it["shown"])
            if not it["row"] and name == self.current:
                self.paint_queue()

    def paint_unanswered(self):
        """A thread without a conversation yet: what you sent, and where to look if nothing comes."""
        t, new = self.thread(), self.first_words
        if t and new and t["name"] == self.came:
            self.unanswered[t["name"]], self.first_words = new[3], None
        text = self.unanswered.get(self.current)
        if not text:
            return self.paint_blank(t)
        self.stand_in = True
        self.chat.append(agentchat.item_widget({"kind": "user", "text": text, "images": 0, "id": -1}))
        who = harness_name(t["harness"]) if t else "The agent"
        look = button("Open its own screen", self.toggle_term, "flat")
        look.set_valign(Gtk.Align.CENTER)
        look.set_visible(False)
        words = label(f"Starting {who}\u2026", "am-sub")
        row = box(False, 10, words, look)
        row.set_size_request(-1, 32)   # (the button's height: nothing moves as it comes)
        self.chat.append(row)
        self.wait_row = row, words, look, time.time()
        if t:
            self.paint_working(t)
        GLib.timeout_add_seconds(STARTS, lambda: self.paint_wait(self.thread(), self.working.get_opacity() > 0) and False)

    def paint_wait(self, t, works):
        """The last line of a chat with only your first message in it: it starts; if that takes long, where to look."""
        if not self.wait_row or not self.wait_row[0].get_parent() or not t:
            return
        row, words, look, since = self.wait_row
        row.set_visible(not works)   # ("Working" is in its place)
        if t["state"] == "needs" or time.time() - since >= STARTS - 1:
            words.set_text(f"Waiting for {harness_name(t['harness'])}. A question or an error may be on its own screen.")
            look.set_visible(not t.get("app"))

    def show_starting(self, text):
        """A new thread's first message, before there is a thread (a second or two): in the chat, as it will be there."""
        if self.current or self.page:   # (Codex's may be there already)
            return
        self.clear_chat()
        self.stand_in = True
        w = agentchat.item_widget({"kind": "user", "text": text, "images": 0, "id": -1})
        w.acts.set_sensitive(False)
        w.add_css_class("sent")
        self.chat.append(w)
        row = box(False, 10, label(f"Starting {harness_name(self.home_agent)}\u2026", "am-sub"))
        row.set_size_request(-1, 32)
        self.chat.append(row)
        self.stack.set_visible_child_name("chat")
        self.paint_head()

    def paint_blank(self, t):
        """Nothing said yet, or all of it cleared: whose thread it is and where, as a new thread's page asks it."""
        gtkkit.clear(self.blank)
        if not t:
            return
        mark = agent_mark(t["harness"], 40)
        mark.set_halign(Gtk.Align.CENTER)
        title = label(f"What's next in {lib.project_name(t['project'])}?", "am-home-title", xalign=0.5, wrap=True)
        title.set_justify(Gtk.Justification.CENTER)
        self.blank.append(mark)
        self.blank.append(title)
        if self.current in self.cleared:
            self.blank.append(label(f"Conversation cleared. {harness_name(t['harness'])} starts fresh.", "am-sub", xalign=0.5, wrap=True))
        self.blank.set_visible(True)

    def put_earlier(self, items, first):
        """Older items over the ones there are: their rows are made between the next frames."""
        self.stick = False
        seam = self.open_seam()
        self.all_items, self.first = items + self.all_items, first
        self.made += len(items)
        self.paint_more()
        if seam:   # (at once: gone for a frame, what you read jumped)
            self.make_before()
        self.rail.changed()
        self.make_soon()

    def earlier(self):
        self.send({"op": "earlier", "thread": self.current, "before": self.first})

    def paint_more(self):
        """The button over the oldest message had, while there are older ones."""
        more = button(f"Show earlier ({self.first} more)", self.earlier, "flat") if self.first > 0 else None
        if more:
            more.set_halign(Gtk.Align.CENTER)
        self.chat.set_head(more)

    def open_seam(self):
        """Older messages come before the first row: if that's a run of steps, it's made again with those that belong to it."""
        if self.made:   # (not at the oldest yet: the rows are whole)
            return False
        n = next((n for n, i in enumerate(self.all_items) if i["kind"] not in STEPS), len(self.all_items))
        row = next((self.items[i["id"]] for i in self.all_items[:n] if i["id"] in self.items), None)
        if row:
            self.keep_place()
            self.open_step = self.all_items[n - 1]["id"] if row.opened() else None
            self.chat.drop(1)
            for i in self.all_items[:n]:
                self.items.pop(i["id"], None)
        self.made = n
        return bool(row)

    def keep_place(self):
        """What you're reading stays where it is, whatever comes or goes over it."""
        if not self.stick:
            adj = self.chat_scroll.get_vadjustment()
            self.keep_from_end = adj.get_upper() - adj.get_value()

    def make_before(self):
        """The row before the first one there is: a message, or a whole run of steps. [the widget], [] if it shows nothing."""
        items, till = self.all_items, self.made
        self.made -= 1
        if items[self.made]["kind"] in STEPS:
            while self.made and items[self.made - 1]["kind"] in STEPS:
                self.made -= 1
            steps = [i for i in items[self.made:till] if i["kind"] == "tool" or i.get("text")]
            if not steps:
                return []
            made = agentbrowse.runs(steps)
            for w in made:
                for i in w.all:
                    self.items[i["id"]] = w
                if self.open_step in self.items and self.items[self.open_step] is w:
                    self.open_step = None
                    w.open(True)
            for w in reversed(made):
                self.chat.prepend(w)
            return made
        else:
            item = items[self.made]
            next_ = self.chat.rows[0] if self.chat.rows else None
            if isinstance(next_, agentchat.Divider) and next_.takes(item):
                next_.add(item, first=True)
                self.items[item["id"]] = next_
                return []
            w = self.items[item["id"]] = agentchat.item_widget(item)
            after = next((i["kind"] for i in items[till:] if i["kind"] != "thinking" or i.get("text")), "")
            if item["kind"] == "text" and after in (*STEPS, "text", "plan"):   # the turn goes on
                w.acts.set_visible(False)
        self.chat.prepend(w)
        return [w]

    def make_later(self):
        """Once what's in view has been drawn: made first, the older ones kept it from showing for up to a second."""
        chat, frames = self.chat, [0]
        def drawn(*_):
            frames[0] += 1
            if chat is not self.chat:
                return False
            if frames[0] < 3:
                return True
            self.make_soon()
            return False
        chat.add_tick_callback(drawn) if chat.get_mapped() else self.make_soon()

    def make_soon(self):
        if self.made and not self.make_tick:
            self.make_tick = GLib.idle_add(self.make_some, priority=GLib.PRIORITY_LOW)

    def make_some(self):
        self.keep_place()
        till = time.monotonic() + (HURRY if self.finder.tick else SLICE)   # (each time all of the chat is laid out again)
        rows = 0
        while self.made and time.monotonic() < till:
            rows += len(self.make_before())
        if not rows:   # nothing to make up for
            self.keep_from_end = None
        self.rail.changed()
        if self.made:
            return True
        self.make_tick = 0
        return False

    def let_go(self):
        """A thread followed for hours: its oldest rows go, up to a message of yours if there's one near. Not while you
        read them or write in one."""
        if not self.stick or self.folding or self.made or len(self.chat.rows) <= ROWS or any(
                isinstance(w, agentchat.Mine) and w.box for w in self.chat.rows):
            return
        self.cut_to(KEPT)

    def cut_to(self, kept):
        rows = self.chat.rows
        cut = len(rows) - kept
        cut = next((n for n in range(cut, max(0, cut - 60), -1) if isinstance(rows[n], agentchat.Mine)), cut)
        go = set(rows[:cut])
        n = next((n for n, i in enumerate(self.all_items) if i["id"] in self.items and self.items[i["id"]] not in go), 0)
        for i in self.all_items[:n]:
            self.items.pop(i["id"], None)
        self.chat.drop(cut)
        self.finder.keep(self.all_items[:n])
        del self.all_items[:n]
        self.first += n
        self.paint_more()
        self.rail.changed()

    def append_item(self, item):
        """An item at the end of the chat; the agent's steps (tool calls, thoughts) gather in a Steps fold
        until it says something. A thought it kept to itself (no text) isn't shown."""
        if item["kind"] == "thinking" and not item.get("text"):
            return
        self.blank.set_visible(False)
        if self.stand_in:   # the conversation has begun: your message comes as its own item
            self.chat.clear()
            self.stand_in = False
            self.unanswered.pop(self.current, None)
        self.cleared.discard(self.current)
        before = self.chat.last()
        if before and before.has_css_class("chat-answer") and item["kind"] in ("tool", "thinking", "text", "plan"):   # the turn goes on
            before.acts.set_visible(False)
        if item["kind"] in ("tool", "thinking"):
            if not isinstance(before, agentchat.Steps) or not before.takes(item):
                before = agentbrowse.new(item)
                self.chat.append(before)
            before.add(item)
            self.items[item["id"]] = before
        elif isinstance(before, agentchat.Divider) and before.takes(item):
            before.add(item)
            self.items[item["id"]] = before
        else:
            w = self.items[item["id"]] = agentchat.item_widget(item)
            self.chat.append(w)

    def at_end(self):
        adj = self.chat_scroll.get_vadjustment()
        return adj.get_value() + adj.get_page_size() >= adj.get_upper() - 60

    def can_edit(self, _item):
        """Claude Code goes back to an earlier message (its /rewind); the other agents have nothing like it."""
        t = self.thread() or {}
        return t.get("harness") == "claude" and not t.get("app") and not t.get("side")

    def resend(self, mine, text):
        if (self.thread() or {}).get("state") in ("working", "busy"):
            mine.busy(False)
            return self.say("It's still working: stop it first (Esc in the box below)", "bad", 5)
        self.stick = True
        self.send({"op": "edit", "thread": self.current, "id": mine.item["id"], "text": text})

    def fold_moves(self, on):
        self.folding = max(0, self.folding + (1 if on else -1))
        if on:
            self.stick = False
        elif not self.folding:   # opened past the end, you're reading them: new messages don't pull you away
            # (after the last layout; sets stick, and Latest shows or goes)
            GLib.timeout_add(60, self.fold_done)

    def fold_done(self):
        if not self.folding:
            self.chat_scroll.get_vadjustment().emit("value-changed")
        return False

    def grew(self, adj):
        if self.keep_from_end is not None and adj.get_upper() > self.keep_from_end + 1:
            self.behind = True
        elif self.stick:
            self.behind = True

    def laid_out(self, _clock):
        """Moving the chat here has GTK lay it out again before it paints."""
        if self.to_see:
            widget, self.to_see = self.to_see, None
            ok, at = widget.compute_bounds(self.chat_scroll)
            adj, edge = self.chat_scroll.get_vadjustment(), 28   # clear of the fade
            over = at.get_y() + at.get_height() + edge - adj.get_page_size() if ok else 0
            if over > 0:   # its foot, or its top if it's taller than the room
                adj.set_value(adj.get_value() + min(over, max(0, at.get_y() - edge)))
        if not self.behind:
            return
        self.behind = False
        if self.keep_from_end is not None:
            adj = self.chat_scroll.get_vadjustment()
            to, self.keep_from_end = adj.get_upper() - self.keep_from_end, None
            self.glide.shift(to - adj.get_value())
            adj.set_value(to)
        elif self.stick and (self.glides or self.glide.tick):   # (what you sent comes in, it doesn't jump)
            self.glides = False
            self.glide.to(self.glide.end())
        elif self.stick:
            self.scroll_end()

    def see(self, widget):
        self.to_see = widget
        widget.queue_resize()

    def end_soon(self):
        if not self.end_tick:
            def later():
                self.end_tick = 0
                if self.stick:
                    self.scroll_end()
                return False
            self.end_tick = GLib.idle_add(later, priority=GLib.PRIORITY_LOW)

    def scroll_end(self):
        self.stick = True
        adj = self.chat_scroll.get_vadjustment()
        adj.set_value(adj.get_upper() - adj.get_page_size())
        return False

    # ---- the agents' questions -------------------------------------------------------------------
    def paint_asks(self):
        while self.ask_box.get_first_child():
            self.ask_box.remove(self.ask_box.get_first_child())
        for aid in [i for i, card in self.ask_cards.items() if card.ask != self.asks.get(i)]:   # (agentmuxd started again counts from 1 again)
            card = self.ask_cards.pop(aid)
            card.stop_going()
            if card.ask["kind"] == "question" and not card.sent:
                self.left[card.ask["thread"]] = card
        mine = sorted((i, a) for i, a in self.asks.items() if a["thread"] == self.current)
        for aid, a in mine[:1]:   # one at a time, the first that asked; it says how many wait
            if aid not in self.ask_cards:   # (kept: another question coming doesn't take back what's chosen in this one)
                answer = lambda ans, aid=aid: self.answer(aid, ans)
                card = self.ask_cards[aid] = self.plan_card(a) if a["kind"] == "plan" else \
                    self.question_card(a, answer) if a["kind"] == "question" else agentchat.AskCard(a, answer)
                if a["kind"] != "question":
                    card.waits = bool(self.written())   # what was being written is a message, not its answer
            self.ask_cards[aid].more(len(mine) - 1)
            self.ask_box.append(self.ask_cards[aid])
        if not mine and self.plan_waits():   # no hook waits for the answer, yet one is waited for
            if not (self.term_on and self.plan_waits()["via"] == "screen"):   # (its screen is what's shown: it's asked there)
                self.ask_box.append(self.plan_card({"kind": "plan", "thread": self.current}))
        elif not mine and self.on_screen and not self.term_on:
            self.ask_box.append(self.on_screen)
        self.fit_plan_card()
        card = self.answering()
        if card and card.words() and not self.written():   # (a card with your words from before)
            self.load_words(card)
        self.typed()
        self.sync_plan()

    # ---- a question's answer in your own words: the box to write in is where it's written, for the question shown ----
    def question_card(self, ask, answer):
        card = agentchat.AskCard(ask, answer)
        old, text = self.left.get(ask["thread"]), self.written().strip()
        same = old and old.qs == card.qs
        if same:
            card.take(self.left.pop(ask["thread"]))
        card.waits = bool(text) and not (same and text == card.words())   # what was being written is a message, not its answer
        card.stepped = lambda: self.stepped(card)
        card.writes = lambda: self.write_answer(card)
        return card

    def to_screen(self, card, ask):
        on = modes.as_question(card.qs, claude=True)
        card.ask, card.since = {"kind": "question", "thread": ask["thread"], "tool": ask["tool"], "input": ask["input"], "on": on}, GLib.get_monotonic_time()
        card.on_answer = lambda ans: self.answer_screen(ask["thread"], on, ans)
        self.on_screen = card

    def load_words(self, card):
        if self.written().strip() != card.words():
            self.filling = True
            self.write(card.words())
            self.filling = False
        self.typed()
        return True

    def stepped(self, card):
        """Another question shown: its own words in the box (Enter goes on or sends, whatever was clicked)."""
        self.load_words(card) if self.answering() is card else self.typed()
        self.text.grab_focus()

    def write_answer(self, card):
        if card.waits:   # the message you were writing makes way, and comes back once it's answered
            self.message = self.current, self.written()
            card.waits = False
        self.load_words(card)
        self.text.grab_focus()

    def message_back(self):
        if self.message and self.message[0] == self.current and not self.written() and not self.ask_box.get_first_child():
            text, self.message = self.message[1], None
            self.write(text)
        return False

    def answered(self, card, name):
        """Its answer is sent: the box is a message's again."""
        if name != self.current:
            if self.message and self.message[0] == name:
                self.drafts[name], self.message = self.message[1], None
            elif card and not card.waits and self.drafts.get(name, "").strip() in (*card.own, ""):
                self.drafts.pop(name, None)
            return
        back = self.message[1] if self.message and self.message[0] == name else ""
        if back:
            self.message = None
        if card and not card.waits:
            self.filling = True
            self.write(back)
            self.filling = False
            self.typed()

    def screen_asks(self):
        """A question on its own screen comes before any message (its usage limit doesn't: it takes one)."""
        return bool(self.on_screen and self.on_screen.get_parent() and "limit" not in (self.on_screen.ask["on"] or {}))

    def ask_screen(self):
        """What the thread shown asks on its own screen, when nothing else here asks it: a permission nobody answered in
        time goes there, and nothing you send gets in before it's answered."""
        t = self.thread() if self.current else None
        if t and self.turning == t["name"]:   # an answer is on its way: what comes next is looked for there
            return False
        def asks():   # its state is a second old: between two questions it can say it asks nothing
            return self.thread()["state"] in ("needs", "limit")
        def just():
            return self.on_screen and self.on_screen.ask["thread"] == t["name"] and GLib.get_monotonic_time() - self.on_screen.since < 4_000_000
        def wanted():
            now = self.thread() if self.current else None
            return now and now["name"] == t["name"] and (asks() or just()) and not any(a["thread"] == t["name"] for a in self.asks.values()) \
                and not self.plan_waits()
        if not t or t.get("app") or t.get("side") or not wanted():
            return self.screen_gone()
        def show(on, dialog):
            if self.turning == t["name"] or not wanted():
                return False
            if not asks():
                if on:
                    GLib.timeout_add(1000, self.ask_screen)
                dialog = bool(on)
            if not dialog:   # answered meanwhile
                return self.screen_gone()
            if modes.is_plan(on) and (text := client.kept_plan(t["name"])).strip():   # (its log doesn't say it yet: plan_waits)
                self.there, self.on_screen = (t["name"], text), None
                self.paint_asks()
                return False
            if self.on_screen and self.on_screen.ask["on"] == on and (on and "questions" in on or self.on_screen.keys):
                return False
            return self.screen_turns(t["name"], on)
        shown = self.on_screen.ask["on"] if self.on_screen else None
        def run():
            GLib.idle_add(show, *modes.settled(t["name"], shown))
        threading.Thread(target=run, daemon=True).start()
        return False

    def screen_turns(self, name, on):
        """What its screen asks now: in the card that's there, if one is."""
        if self.on_screen and self.on_screen.ask["kind"] == "question" and not self.on_screen.sent:
            self.left[self.on_screen.ask["thread"]] = self.on_screen
        if on and "questions" in on:   # an agent's own question: the same card as from its hook
            self.on_screen = self.question_card({"kind": "question", "thread": name, "on": on, "tool": "AskUserQuestion",
                                                 "input": {"questions": on["questions"]}}, lambda ans: self.answer_screen(name, on, ans))
            self.paint_asks()
            return False
        ask, answer = self.screen_question(on), lambda n: self.answer_screen(name, on, n)
        card = self.on_screen
        if card and card.turns and card.ask["thread"] == name and card.get_parent() and not card.has_css_class("ask-gone"):
            card.become(ask, answer)
            self.typed()
        else:
            self.on_screen = agentchat.AskCard(ask, answer)
            self.paint_asks()
        if self.on_screen.resumes and not self.written() and not self.term_on:   # (what you type is what you look for)
            self.on_screen.resumes.entry.grab_focus()
        return False

    def drop_screen(self):
        card, self.on_screen = self.on_screen, None
        if card.ask["kind"] == "question" and not card.sent:   # (what you chose waits, should it ask again)
            card.stop_going()
            self.left[card.ask["thread"]] = card
        self.paint_asks()

    def screen_gone(self):
        card = self.on_screen
        def gone():
            if self.on_screen is card:
                self.drop_screen()
        if card and not card.has_css_class("ask-gone"):
            card.leave(gone)
        return False

    def screen_question(self, on):
        """Its card: all of the command, if the one that waits is surely the one on its screen, else what the screen has of it."""
        ask = {"kind": "screen", "thread": self.current, "on": on, "tool": "", "input": dict((on or {}).get("facts") or {})}
        if on and on["shown"]:
            bare = lambda x: "".join(x.split())
            end = bare("".join(on["shown"].split("\n")[-6:]))
            whole = [i for i in self.all_items if i["kind"] == "tool" and i["name"] == "Bash" and i.get("result") is None
                     and end and bare(str((i.get("input") or {}).get("command") or "")).endswith(end)]
            if len(whole) == 1:
                ask.update(tool="Bash", input=whole[0]["input"])
            else:
                ask["input"] = {"command": on["shown"]}
        return ask

    def answer_screen(self, name, on, n):
        if n is None:
            return self.show_term()
        self.turning, card = name, self.on_screen   # the card stays while it's answered, for what it may ask next
        def run():
            why, then = "It didn't take the answer: open its screen (Ctrl+T)", None
            try:
                with lib.typing(name):
                    why = press()
                then = None if why or not n else modes.next_asked(name, on)
            finally:
                GLib.idle_add(done, why, then)
        def press():
            if isinstance(n, dict) and "resume" in n:
                return modes.close_panel(name) if n["open"] else modes.resume(name, n["resume"])
            return modes.answer_question(name, on, n) if isinstance(n, dict) else modes.choose(name, on, n) if n else modes.stop_waiting(name)
        def done(why, then):
            if self.turning == name:
                self.turning = None
            words = isinstance(n, int) and n and (on.get("own") or [False] * n)[n - 1]   # that choice wants words next
            if why and words and name == self.current:   # (they're written into its own screen)
                self.show_term()
            elif why:
                self.say(why, "bad", 6)
            elif isinstance(n, dict) and "resume" in n:
                if n["open"] and name == self.current and self.find(n["open"]):
                    self.drop_screen()
                    return self.open_thread(n["open"])
            elif isinstance(n, dict):
                self.answered(card, name)
            if name == self.current:
                if then:
                    self.screen_turns(name, then)
                elif not why:
                    self.screen_gone()
                    if words:
                        self.say("Write what it should do in the box", "ok", 5)
                        self.text.grab_focus()
                elif card and card.ask["kind"] == "question":
                    card.again()
                GLib.timeout_add(700, self.ask_screen)   # (its next one, or this one again)
                self.look_mode(name)   # ("Yes, and switch to auto mode")
            return False
        threading.Thread(target=run, daemon=True).start()

    def answering(self):
        """The question that what's written in the box answers (None: it's a message)."""
        card = self.ask_box.get_first_child()
        return card if card and card.ask["kind"] == "question" and card.ask["thread"] == self.current and not card.waits and not card.sent else None

    def answer(self, aid, ans):
        card, was = self.ask_cards.get(aid), self.asks.get(aid) or {}
        self.send({"op": "answer", "id": aid, "answer": ans})
        self.asks.pop(aid, None)
        if card and card.ask["kind"] == "question" and ans is not None:
            self.answered(card, was.get("thread"))
        if ans is not None and card and card.get_parent() and hasattr(card, "leave") and not any(a["thread"] == self.current for a in self.asks.values()):
            card.leave(self.paint_asks)   # (nothing else waits: it slides away)
        else:
            self.paint_asks()
        self.paint_side()
        if ans is None:   # answered in the terminal: its real screen
            self.show_term()

    # ---- a plan's review (agentplan.py) ----------------------------------------------------------
    def ask_plans(self):
        """Every plan of the conversation, also those before what the window has of it."""
        if self.current:
            self.send({"op": "plans", "thread": self.current})

    def plan_waits(self):
        """{"text", "via", "id"} of the plan that waits for you in the thread shown, or None (PlanCard says what via is)."""
        first = min(((i, a) for i, a in self.asks.items() if a["thread"] == self.current and a["kind"] == "plan"), default=None, key=lambda x: x[0])
        if first:
            return {"text": str((first[1].get("input") or {}).get("plan") or ""), "via": "hook", "id": first[0]}
        t, last = self.thread() or {}, self.plans[-1] if self.plans else None
        if self.there and (self.there[0] != self.current or t.get("state") != "needs"):
            self.there = None
        if self.there:
            return {"text": self.there[1], "via": "screen", "id": None}
        if not last or last["state"] != "waiting" or any(a["thread"] == self.current for a in self.asks.values()):
            return None
        via = "codex" if t.get("app") and t.get("plan") else "screen" if not t.get("app") and t.get("state") == "needs" else None
        return {"text": last["text"], "via": via, "id": None} if via else None

    def plan_via(self, row):
        """How the plan with these versions can be answered (PlanCard, agentplan.AGAIN), or None. One you wrote about waits no
        more; while its thread still plans, it can be started from here."""
        waits, last = self.plan_waits(), self.plans[-1] if self.plans else None
        if waits:
            return waits["via"] if any(p["text"] == waits["text"] for p in row) else None
        if last and last["state"] == "changes" and self.mode == "plan" and any(p["text"] == last["text"] for p in row) and not self.side():
            return "codex-again" if (self.thread() or {}).get("app") else "again"
        return None

    def start_again(self, text, mode, done):
        """Start working on a plan that no longer waits: out of plan mode, into the mode you chose, then told to go."""
        name = self.current
        if self.again or not name:
            return
        def go():
            self.sent_last = (name, text)
            self.send({"op": "send", "thread": name, "text": text})
            done()
            if name == self.current:
                self.close_plan()
            self.say("It starts working", "ok", 4)
        if (self.thread() or {}).get("app"):
            self.stop_mode()
            self.send({"op": "plan_mode", "thread": name, "on": False})
            return go()
        self.stop_mode()
        self.again, turn = True, self.mode_turn
        self.plan.paint_buttons()

        def moved(why, now):
            self.again = False
            self.moded(name, turn, now)
            if why:
                self.plan.paint_buttons()
                self.say(why, "bad", 6)
            else:
                go()
            return False

        def run():
            why, now = "It didn't change its mode", ""
            try:
                with lib.typing(name):
                    why = modes.set_mode(name, "manual" if mode == "default" else mode, "claude") or ""
                now = modes.mode_now(name, "claude")
            finally:
                GLib.idle_add(moved, why, now)
        threading.Thread(target=run, daemon=True).start()

    def fit_plan_card(self):
        """The card makes way while the panel has its plan: the same buttons twice."""
        card = self.ask_box.get_first_child()
        if isinstance(card, agentplan.PlanCard):
            card.set_visible(not self.plan.get_visible() or self.plan.writing and self.plan.plan() != (self.plan_waits() or {}).get("text"))
            card.say(self.plan.mode)

    def plan_card(self, ask):
        plan = self.plan_waits()
        version = len(plans.versions(self.plans, plan["text"]))
        card = agentplan.PlanCard(ask, plan, version, self.open_plan, self.start_plan, self.plan_screen,
                                  lambda b: self.plan.choose_mode(b, card.say))
        card.say(self.plan.mode)
        return card

    def open_plan(self, text=None):
        """The panel, on that plan (None: the one that waits)."""
        waits = self.plan_waits()
        text = text or waits and waits["text"]
        if not text or not self.current:
            return
        row = plans.versions(self.plans, text)
        at = max(i for i, p in enumerate(row) if p["text"] == text)
        self.plan.show(self.current, row, at, self.plan_via(row))
        self.plan.set_visible(True)
        if self.small_card and self.small_card.get_mapped():   # (on the agent's screen: the panel is beside the chat)
            self.card_pop.popdown()
        self.card.paint_plans()
        self.terms_follow()   # (one of them at a time)
        self.fit_plan_card()
        self.plan.take_keys()

    def plan_shown(self):
        """The text of the version open beside the chat, or None."""
        return self.plan.plan() if self.plan.get_visible() else None

    def note_plan(self, text, changed=False):
        """Notes on a plan that waits for no answer: a message as any other."""
        self.sent_last = (self.current, text)
        self.send({"op": "send", "thread": self.current, "text": text})
        self.say("Your changes were sent" if changed else "Sent: the answer comes in the chat", "ok", 4)
        self.to_answer()

    def to_answer(self):
        """The chat, at its end: what you wrote about the plan is answered there."""
        if self.plan.filled:
            self.plan.fill()
        self.scroll_end()

    def sync_plan(self):
        """The panel follows: a new version comes up by itself, one that's answered is only read."""
        if not self.plan.get_visible():
            return
        waits, shown = self.plan_waits(), self.plan.plan()
        if self.plan.writing and waits and waits["text"] != shown:   # (a new one doesn't take the text from under you: its card is there)
            self.fit_plan_card()
        elif waits and waits["text"] != shown and self.plan.newest() and waits["text"] not in [p["text"] for p in self.plan.row]:
            return self.open_plan()
        row = plans.versions(self.plans, shown)
        at = max(i for i, p in enumerate(row) if p["text"] == shown)
        if self.plan.newest() and not self.plan.writing and row[-1]["state"] == "waiting":   # (its log can say it before its hook asks)
            at = len(row) - 1
        self.plan.show(self.current, row, at, self.plan_via(row))
        self.plan.paint_buttons()   # (it may have started or ended its answer)

    def close_plan(self, terms=True):
        if not self.plan.get_visible():
            return
        self.plan.keep_now()
        if self.plan.filled:
            self.plan.fill()
        self.plan.set_visible(False)
        self.card.paint_plans()
        self.fit_plan_card()
        if terms:   # back, where they're open
            self.terms_follow()
        if self.current:
            self.text.grab_focus()

    def fill_plan(self, on):
        self.stage.set_visible(not on)

    def plan_screen(self):
        """Its own dialog answers it instead: the hook steps aside, and its screen is shown."""
        waits = self.plan_waits()
        self.close_plan()
        if waits and waits["via"] == "hook":
            return self.answer(waits["id"], None)
        self.show_term()

    def start_plan(self):
        """The card's Start working: with comments written and not sent, the panel asks about them first."""
        waits = self.plan_waits()
        if not waits:
            return
        comments, note = plans.draft(waits["text"])
        if comments or note.strip() or waits["via"] != "hook" and plans.edited(waits["text"]) is not None or self.plan.get_visible() and self.plan.written():
            self.open_plan()
            return self.plan.go()
        self.answer_plan(True, "", self.plan.mode)

    def answer_plan(self, go, text, mode):
        """Go, or what to change: to the plan that waits, never to another one than the panel shows."""
        waits = self.plan_waits()
        if not waits or self.turning == self.current or self.plan.get_visible() and self.plan.plan() != waits["text"]:
            return self.say("That plan isn't waiting any more", "bad", 5)
        if waits["via"] == "screen":
            return self.answer_plan_there(waits["text"], go, text, mode)
        mine = plans.edited(waits["text"]) if go and waits["via"] == "hook" else None
        self.plan_said = (waits["text"], *(plans.draft(waits["text"])), mine)
        self.send({"op": "plan_answer", "thread": self.current, "id": waits["id"], "allow": go, "mode": mode, "text": text,
                   **({"plan": mine} if mine else {})})
        self.asks.pop(waits["id"], None)
        for p in self.plans:   # (until it's written in the conversation)
            if p["text"] == waits["text"]:
                p["state"] = "approved" if go else "changes"
        if go:
            self.close_plan()
            self.say("It starts working", "ok", 4)
        else:
            self.say("Sending\u2026", "ok", 15)
            self.to_answer()
        self.paint_asks()
        self.paint_side()

    def answer_plan_there(self, plan, go, text, mode):
        """The same on its own screen, where no hook waits (the window was closed as it came): pressed into it, what to change
        typed as your message once it has stopped."""
        name = self.turning = self.current
        was, self.there = self.there, None
        self.plan_said = (plan, *plans.draft(plan), None)
        def put(state):   # (until it's written in the conversation)
            for p in self.plans if name == self.current else ():
                if p["text"] == plan:
                    p["state"] = state
            self.paint_asks()
        def run():
            why = "It didn't take the answer: open its screen (Ctrl+T)"
            try:
                with lib.typing(name):
                    why = modes.start_plan(name, mode) if go else modes.stop_plan(name)
            finally:
                GLib.idle_add(done, why)
        def done(why):
            self.turning = None
            if why:
                self.there = was
                put("waiting")
            else:
                client.keep_plan(name, None)
            if not why and not go:
                self.sent_last = (name, text)
                self.send({"op": "send", "thread": name, "text": text})
            if name == self.current:
                self.plan_answered({"ok": not why, "why": why, "thread": name, "text": "" if why else text})   # (not sent: its comments are still there)
                self.look_mode(name)
            GLib.timeout_add(700, self.ask_screen)
            return False
        put("approved" if go else "changes")
        if go:
            self.close_plan()
            self.say("It starts working", "ok", 4)
        else:
            self.say("Sending\u2026", "ok", 15)
            self.to_answer()
        threading.Thread(target=run, daemon=True).start()

    def plan_answered(self, m):
        """What became of the answer: comments that didn't get through are yours again."""
        text, comments, note, mine = self.plan_said or ("", {}, "", None)
        if m.get("ok"):
            if m.get("text") and text:
                if self.plan.get_visible() and self.plan.plan() == text:
                    self.plan.went()
                else:
                    plans.sent(text, comments, note, plans.edited(text))
                self.say("Sent: the answer comes in the chat", "ok", 4)
            elif mine:   # it started with your changes: they stay in the plan you see
                plans.sent(text, {}, "", mine)
                if self.plan.plan() == text:
                    self.plan.load()
                    self.plan.paint()
        else:
            self.say(m.get("why") or "It didn't go through", "bad", 9)
            if m.get("text") and m["thread"] == self.current and not self.written().strip():
                self.write(m["text"])
        self.plan_said = None

    # ---- its mode (each agent has its own) ------------------------------------
    def mode_list(self):
        """The ones it can be in, in the order of its own Shift+Tab."""
        harness = self.mode_of()
        if self.current or harness == "codex":
            return modes.MODES.get(harness, [])
        if not self.holds:   # (agentmuxd from before it could start one in any)
            return list(dict.fromkeys([modes.usual_mode(), "plan"])) if harness == "claude" else []
        return modes.STARTS.get(harness, ("", []))[1]

    def mode_of(self):
        """Whose modes: the thread's agent, or the one a new thread would have."""
        t = self.thread() if self.current else None
        return t["harness"] if t else self.home_agent

    def first_mode(self):
        return modes.usual_mode(self.home_agent)

    def paint_mode(self, t):
        can = bool(self.mode_list()) and not (t and t.get("side"))
        self.mode_pick.set_visible(can)
        self.mode_can = not t or t["state"] != "needs"   # (its keys go to the question it asks)
        key = (t["name"], t["state"]) if t else (self.project, self.home_agent, self.holds)
        if key == self.mode_key:
            return
        same = self.mode_key and self.mode_key[0] == key[0]
        self.mode_key = key
        if not t:
            self.show_mode(self.first_mode())
        elif can:
            if not same:   # another's: not known yet
                self.stop_mode()
                self.show_mode("")
            self.show_mode(self.mode)
            self.look_mode(t["name"])

    def stop_mode(self):
        self.mode_turn += 1
        if self.mode_due:
            GLib.source_remove(self.mode_due)
            self.mode_due = 0

    def show_mode(self, mode):
        self.mode = mode
        self.mode_pick.fill([(m, mode_words(self.mode_of(), m)[0]) for m in dict.fromkeys([*self.mode_list(), mode])], mode, self.pick_mode)
        self.mode_pick.set_sensitive(self.mode_can)
        (self.mode_pick.add_css_class if mode == "plan" else self.mode_pick.remove_css_class)("plan")
        self.mode_pick.set_tooltip_text(f"{mode_words(self.mode_of(), mode)[2] or 'Its mode'} (Shift+Tab)" if self.mode_can else "Answer its question first")
        if hasattr(self, "plan"):   # (the box is made first)
            self.sync_plan()   # (a plan you wrote about can be started while it's in plan mode)

    def look_mode(self, name):
        """Which mode it's in now, unless one you chose is on its way."""
        t = self.thread() if name == self.current else None
        if t and not self.mode_due and self.mode_pick.get_visible():
            if t.get("app"):
                self.send({"op": "plan_mode", "thread": name})
            else:
                self.with_mode(name, self.mode_turn)
        return False

    def with_mode(self, name, turn, mode=None):
        """Off the main loop: mode set, if one is given, and the one it's in then read from its screen."""
        harness = self.mode_of()

        def run():
            why = ""
            if mode:
                with lib.typing(name):
                    why = modes.set_mode(name, mode, harness) or ""
            GLib.idle_add(self.moded, name, turn, modes.mode_now(name, harness), why)
        threading.Thread(target=run, daemon=True).start()

    def moded(self, name, turn, mode, why=""):
        if name == self.current and turn == self.mode_turn:
            self.show_mode(mode or self.mode)   # ("": a question lies over the line that says it)
            if why:
                self.say(why, "bad", 6)
        return False

    def pick_mode(self, mode):
        self.show_mode(mode)
        if self.current:
            self.stop_mode()
            if (self.thread() or {}).get("app"):
                self.send({"op": "plan_mode", "thread": self.current, "on": mode == "plan"})
            else:
                self.with_mode(self.current, self.mode_turn, mode)

    def next_mode(self):
        """Shift+Tab: the next one, as in Claude Code. A few presses in a row are one change."""
        if not self.mode_can or not self.mode:
            return
        every = self.mode_list()
        mode = every[(every.index(self.mode) + 1) % len(every)] if self.mode in every else every[0]
        self.stop_mode()
        self.show_mode(mode)
        if self.current:
            def go(name=self.current):
                self.mode_due = 0
                if name == self.current:
                    self.pick_mode(mode)
                return False
            self.mode_due = GLib.timeout_add(450, go)

    def mode_menu(self, pick):
        pop = Gtk.Popover(css_classes=["am-menu", "am-models", "am-modes"], has_arrow=False, position=Gtk.PositionType.TOP)
        rows = box(True, 3, box(False, 8, agent_mark(self.mode_of()), label(harness_name(self.mode_of()), "am-models-head"), classes=("am-models-top",)))
        for mode in dict.fromkeys([*self.mode_list(), *([self.mode] if self.mode else [])]):
            name, glyph, says = mode_words(self.mode_of(), mode)
            words = box(False, 8, label(name, "am-model-name"), *([gtkkit.icon("\uf00c", "am-tick", size=14)] if mode == self.mode else []))
            b = Gtk.Button(child=box(False, 12, gtkkit.icon(glyph, size=16), box(True, 0, words, *([label(says, "am-model-says")] if says else []))),
                           css_classes=["flat", "am-menu-item", "am-model", *(["chosen"] if mode == self.mode else [])])
            b.connect("clicked", lambda *_, m=mode: (pop.popdown(), m != self.mode and pick.choose(m)))
            rows.append(b)
        rows.append(label("Shift+Tab goes to the next one", "am-models-note"))
        pop.set_child(rows)
        pop.set_parent(pick)
        pop.connect("closed", lambda p: GLib.idle_add(lambda: p.unparent() and False))
        pop.popup()

    # ---- sending ---------------------------------------------------------------------------------
    def attach(self, paths):
        """Files go with the message as their paths (each agent reads an image or a file it's given by path): shown
        over the words, an image as its picture and as [Image 1] where the caret is."""
        buf = self.text.get_buffer()
        for p in paths:
            if p and agentchat.image_spans(f"'{p}'"):
                if p in self.shots:
                    continue
                buf.delete_selection(True, True)
                at = buf.get_iter_at_mark(buf.get_insert())
                before = at.copy()
                if before.backward_char() and not before.get_char().isspace():
                    buf.insert_at_cursor(" ")
                self.put_mark(p, buf.get_iter_at_mark(buf.get_insert()))
                after = buf.get_iter_at_mark(buf.get_insert())
                if after.get_char() == " ":   # (one's there: you write on after it)
                    after.forward_char()
                    buf.place_cursor(after)
                else:
                    buf.insert_at_cursor(" ")
            elif p and p not in self.files:
                self.files.append(p)
        self.paint_shots()
        self.text.grab_focus()

    def pick_files(self):
        d = Gtk.FileDialog(title="Attach", initial_folder=Gio.File.new_for_path(self.project or lib.HOME))
        def done(dlg, res):
            try:
                files = dlg.open_multiple_finish(res)
            except GLib.Error:
                return
            self.attach([files.get_item(i).get_path() for i in range(files.get_n_items())])
        d.open_multiple(self.main.get_root(), None, done)

    def paste_image(self):
        """An image on the clipboard (a screenshot): saved where only you can read it, for the session,
        and attached by its path. False when the clipboard holds no image (Ctrl+V pastes text as usual)."""
        clip = self.main.get_clipboard()
        formats = clip.get_formats()
        if not formats.contain_gtype(Gdk.Texture) or formats.contain_mime_type("text/plain"):
            return False
        def got(cb, res):
            try:
                texture = cb.read_texture_finish(res)
            except GLib.Error:
                return
            folder = os.path.join(lib.RUN, "pasted")
            os.makedirs(folder, mode=0o700, exist_ok=True)
            path = os.path.join(folder, time.strftime("paste-%Y%m%d-%H%M%S.png"))
            texture.save_to_png(path)
            self.attach([path])
        clip.read_texture_async(None, got)
        return True

    def composer_key(self, _c, keyval, _code, state):
        if self.complete.key(keyval):
            return True
        card = self.answering() or (self.on_screen if self.screen_asks() else None)
        if card and not self.written() and not state & (Gdk.ModifierType.CONTROL_MASK | Gdk.ModifierType.ALT_MASK | Gdk.ModifierType.SHIFT_MASK) \
                and card.arrow(keyval):
            return True
        if keyval == Gdk.KEY_v and state & Gdk.ModifierType.CONTROL_MASK and self.paste_image():
            return True
        if keyval in (Gdk.KEY_Return, Gdk.KEY_KP_Enter) and not state & Gdk.ModifierType.SHIFT_MASK:
            self.send_text()
            return True
        if keyval in (Gdk.KEY_Return, Gdk.KEY_KP_Enter) and self.text.new_line():   # (Shift+Enter in a list: its next item)
            return True
        if keyval in (Gdk.KEY_Tab, Gdk.KEY_ISO_Left_Tab) and not state & Gdk.ModifierType.CONTROL_MASK \
                and self.text.shift(keyval == Gdk.KEY_ISO_Left_Tab):
            return True
        if keyval == Gdk.KEY_ISO_Left_Tab and not state & Gdk.ModifierType.CONTROL_MASK and self.mode_pick.get_visible():   # as in Claude Code
            self.next_mode()
            return True
        if keyval == Gdk.KEY_BackSpace and self.text.back():
            return True
        if keyval == Gdk.KEY_Escape and self.big:
            self.expand(False)
            return True
        if keyval in (Gdk.KEY_Up, Gdk.KEY_Down) and not state & (Gdk.ModifierType.ALT_MASK | Gdk.ModifierType.SHIFT_MASK | Gdk.ModifierType.CONTROL_MASK) \
                and self.recall(keyval == Gdk.KEY_Up):
            return True
        if keyval == Gdk.KEY_Escape and self.asides.items and not self.asides.asking:   # as on the agent's own screen
            self.close_asides()
            return True
        if keyval == Gdk.KEY_Escape and self.current and (self.thread() or {}).get("state") == "working":
            self.stop()
            return True
        return False

    def recall(self, older):
        """\u2191 in an empty box: your last message again, then the ones before it; \u2193 back to the newest, then the empty box.
        Only while it's as it came, the caret at its end: once you're in it, the arrows move the caret."""
        now, buf = self.written(), self.text.get_buffer()
        if not self.current or now and not (self.recalled and self.recalled[0] == self.current and now == self.recalled[2]
                                            and buf.props.cursor_position == buf.get_char_count()):
            return False
        back = self.recalled[1] if now else 0
        if not back and not older:
            return False
        mine = []
        for i in self.all_items:
            text = agentchat.NUMBERED.sub("", i["text"]) if i["kind"] == "user" and i.get("text") else ""
            if text and mine[-1:] != [text]:
                mine.append(text)
        back = min(len(mine), back + 1) if older else back - 1
        self.write(mine[-back] if back else "")
        buf.place_cursor(buf.get_end_iter())
        self.recalled = self.current, back, self.written()
        self.complete.hush()   # (a /command among them: the arrows go on through your messages)
        return True

    def ask_aside(self):
        self.write("/btw ")
        self.text.grab_focus()

    def close_asides(self):
        self.asides.paint([])
        self.send({"op": "aside_close", "thread": self.current})
        self.text.grab_focus()

    def send_text(self):
        text = self.written().strip()
        if aside.question(text) is not None and not self.side():   # beside the conversation: also while it asks you something, or a plan waits
            if not self.current:
                return self.say("A side question is about a conversation: open a thread first", "bad", 5)
            if not aside.question(text):
                return self.say("Write your question after /btw", "bad", 4)
            self.sent_last = (self.current, text)
            self.send({"op": "send", "thread": self.current, "text": text})
            self.write("")
            return self.expand(False)
        card = self.answering()
        if card and text and card.reviewing():   # the questions have their answers: it's a message
            card = None
        if card:   # your own answer, or (nothing written) what's chosen
            if text and card.ask.get("must"):
                return self.say("Choose one above first: what you wrote stays here", "bad", 5)
            if not card.reviewing() and not text and not card.settled(card.at):
                return self.say("Choose one above, or write your answer", "bad", 4)
            return card.say_own(text) if text else card.forward()
        if not text:
            return
        waits = self.plan_waits() if self.current else None
        if waits and waits["via"] == "hook" and not self.ask_box.get_first_child().waits:   # what to change in the plan
            self.plan.keep_now()
            comments, note = plans.draft(waits["text"])
            self.write("")
            return self.answer_plan(False, plans.message(waits["text"], comments, "\n\n".join(x for x in (note.strip(), text) if x), plans.edited(waits["text"])), None)
        if self.current and self.screen_asks():
            return self.say("Answer its question first: this stays here", "bad", 5)
        if self.current:
            word = text[1:].split(None, 1)[0] if text[0] == "/" and text[1:].strip() else ""
            if (self.thread() or {}).get("app") and word == "compact":
                if text != "/compact":
                    return self.say("Codex compacts without instructions: write only /compact", "bad", 6)
            elif (self.thread() or {}).get("app") and word in {n for n, _ in agentcomplete.BUILTIN["codex"]}:   # (it has no screen: Codex would read it as words)
                return self.say(f"/{word} works on Codex's own screen, which this thread doesn't have: this stays here", "bad", 6)
            self.sent_last = (self.current, text)
            self.send({"op": "send", "thread": self.current, "text": text})
            self.sent_now(text)
            if self.side():   # typed in through its thread's screen, which takes a few seconds
                self.say("Sending it to the agent\u2026", "ok", 8)
            if not self.all_items and not text.startswith("/"):
                self.unanswered[self.current], self.sent_at[self.current] = text, time.time()
                self.paint_chat()
        elif self.project:
            self.start_thread(text)
            self.write("")
            self.expand(False)
            return self.show_starting(text)
        else:
            self.say("Open a project first", "bad", 4)
            return
        self.write("")
        self.expand(False)

    def start_thread(self, text):
        """A new thread in the project, its first message what you wrote (agentmuxd starts it: Codex through
        its app-server, the others as their own program in tmux)."""
        self.first_words, self.came = (self.project, self.home_agent, time.time(), text), None
        *_shown, model, level = self.start_choice()
        self.send({"op": "new", "harness": self.home_agent, "project": self.project, "text": text,
                   "account": self.home_account, "worktree": self.in_tree,
                   "plan": self.mode_pick.get_visible() and self.mode == "plan",
                   "mode": self.mode if self.home_agent in modes.STARTS and self.mode != self.first_mode() else "",
                   "model": model, "level": level})
        self.home_model = self.home_level = None
        self.tree_picked(False)
        self.show_mode(self.first_mode())
        self.account_chosen = None   # (for that thread)

    def stop(self):
        if self.current:
            self.send({"op": "stop", "thread": self.current})
            if self.side():
                self.say("Stopping the agent\u2026", "ok", 8)

    def details(self):
        if self.current:
            self.details_of(self.current.partition("@")[0])   # (an agent's: its thread's)

    def open_project(self):
        subprocess.Popen([os.path.join(os.path.dirname(os.path.abspath(__file__)), "agentpickgui.py"), "project", "--app"],
                         start_new_session=True)

    def accounts(self):
        """The Accounts panel as a page of this window (the same view agentmux's popup shows)."""
        # made again each time: it's about the thread shown ("this thread", Enter moves it to an account)
        self.show_page("accounts", lambda: agentpickgui.Account(self.page_from or self.current or ""), "Accounts",
                       fresh=True)

    def settings(self):
        import agentmuxgui
        self.show_page("settings", lambda: agentmuxgui.AgentmuxSettings(self.keys), "Settings")

    def show_page(self, name, make_view, title, fresh=False):
        """Another panel's view as a page here, with a way back: built once, its CSS added (its own and the
        style's panels/<its module>.css, scoped to its classes), refreshed on its timer only while shown."""
        self.close_plan()
        if not self.page:   # where Back goes
            self.page_from = self.current
        if fresh and name in self.pages and self.page != name:
            self.stack.remove(self.stack.get_child_by_name(name))
            del self.pages[name]
        if name not in self.pages:
            view = make_view()
            view.host = Guest(self.host, self.leave_page)
            view.embedded, view.menu = True, self.menu
            module = gtkkit.panel_module(view)
            if module not in self.page_css:   # once per panel, also when its page is made again
                css = Gtk.CssProvider()
                css.load_from_string(recolor(view.css + themelib.panel_css(f"panels/{module}.css")))
                Gtk.StyleContext.add_provider_for_display(Gdk.Display.get_default(), css,
                                                          Gtk.STYLE_PROVIDER_PRIORITY_USER + 2)   # over gtkkit's, as in its own window
                self.page_css.add(module)
            extra = view.header_extra()   # (asked before build(), as its own window does: build may use them)
            content = view.build()
            content.set_vexpand(True)
            back = button("", self.leave_page, "flat", "am-back", tooltip="Back to the threads (Esc)", icon="\uf060")
            back.set_valign(Gtk.Align.CENTER)
            name_lbl = label(title, "am-title", "am-page-name")
            name_lbl.set_hexpand(True)
            head = box(False, 4, back, name_lbl, *extra, classes=("am-head", "am-page-head"))
            head.set_size_request(-1, HEAD)   # as a thread's
            self.stack.add_named(box(True, 0, head, content, classes=("am-page",)), name)
            self.pages[name] = view
        view = self.pages[name]
        if not self.page:   # the thread unwatched meanwhile (its events would paint over this)
            if self.current:
                self.send({"op": "unwatch", "thread": self.current})
            self.current = None
        self.page = name
        self.stop_term()
        self.stack.set_visible_child_name(name)
        for w in (self.head, self.composer, self.ask_box):
            w.set_visible(False)
        self.terms_follow()
        view.refresh()
        if self.page_tick:
            GLib.source_remove(self.page_tick)
            self.page_tick = 0
        if view.interval:
            self.page_tick = GLib.timeout_add(int(view.interval * 1000), self.tick_page)

    def tick_page(self):
        view = self.pages.get(self.page)
        if not view:
            self.page_tick = 0
            return False
        view.refresh()
        return True

    def leave_page(self):
        """Back where you were: the thread, or the project's home."""
        name = self.page_from
        if self.find(name):
            self.open_thread(name)
        else:
            self.show_home()

    def page_done(self):
        """Something else takes the middle (a thread, home): the page stops, the chat's parts come back."""
        if not self.page:
            return
        if self.page_tick:
            GLib.source_remove(self.page_tick)
            self.page_tick = 0
        self.page = self.page_from = None
        self.ask_box.set_visible(True)
        self.composer.set_visible(True)

    def changes(self, *what):
        """agentmux's Changes panel on the thread: what each prompt changed (what: "prompt:25", that one open)."""
        if self.current:
            subprocess.Popen([AGENTMUX, "diff", self.current.partition("@")[0], *what], start_new_session=True, stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL)

    # ---- the card at the chat's right (agentcard.py): its folder's branch, what isn't committed ----
    def folder_of(self, t):
        """Where a thread's agent works: its worktree, the folder it was started in, or the project."""
        st, name = lib.read_state(), t["name"].partition("@")[0]
        rec = st.get("sessions", {}).get(name) or st.get("app_threads", {}).get(name) or {}
        return lib.rec_dir(rec) or t["project"]

    def at_home(self):
        """A new thread's page, of a project: the card is the project's folder's."""
        return not self.current and bool(self.project) and self.stack.get_visible_child_name() == "home"

    def home_room(self):
        """There the card is in the corner over the title and the box, wherever what's under them leaves these: it must
        end above the title, or there is room for it beside the box."""
        wide, high = self.stage.get_width(), self.stack.get_height()
        return wide >= COLUMN + 2 * agentcard.ASIDE or \
            wide - agentcard.ASIDE >= CHAT_LEAST and high >= self.card.high() + HOME_TITLE

    def fit_card(self):
        """The card floats over the chat's corner, whatever the width: nothing moves for it. Minimized, its numbers and its
        branch are in the header and under the box."""
        chat = bool(self.current) and self.stack.get_visible_child_name() == "chat"
        shown = bool(self.card_on and (chat or self.at_home() and self.home_room()))
        self.card.set_visible(shown)
        (self.card_btn.add_css_class if shown else self.card_btn.remove_css_class)("on")
        self.diff_btn.set_visible(bool(self.thread()) and not shown)
        self.follow_stats()
        self.fit_strip()
        return False

    def toggle_card(self):
        """Shown or minimized, and kept so. On the agent's own screen, or a new thread's page
        without the room for it, it opens under the button."""
        home = self.at_home()
        if not self.thread() and not home:
            return
        if home and self.home_room() or self.stack.get_visible_child_name() == "chat":
            self.card_on = not self.card_on
            lib.update_state(app_card=self.card_on)
            return self.fit_card()
        card = self.small_card = agentcard.Card(self)
        card.paint(self.facts)
        card.plans(plans.rows(self.plans))
        card.activity(self.card.now)
        pop = Gtk.Popover(child=card, css_classes=["am-menu", "am-info-pop"], has_arrow=False, position=Gtk.PositionType.BOTTOM, halign=Gtk.Align.END)
        pop.set_parent(self.card_btn)
        pop.connect("closed", lambda p: GLib.idle_add(lambda: p.unparent() and False))
        for b in card.leaving:   # (the branches open over it)
            b.connect("clicked", lambda *_: pop.popdown())
        card.leave = pop.popdown
        self.card_pop = pop
        pop.popup()
        self.follow_stats()

    def paint_card(self, folder, state):
        """The thread's folder (a new one's: the project) in the card: known at once when it's the last one's, and looked at anew."""
        if folder != self.facts_for:
            self.facts_for = folder
            self.facts = agentcard.known(folder)
            self.show_facts()
            self.follow_logs()
            self.look_soon(1)
        elif state != self.card_state:   # another thread, a turn over
            self.look_soon()
        self.card_state = state

    def follow_logs(self):
        """A commit or a switch, whoever makes it, in the folder's repo or in each of those it holds."""
        roots = [self.facts["root"]] if self.facts.get("root") else [r["root"] for r in self.facts.get("repos") or []]
        logs = {log for r in roots if (log := agentcard.log_of(r))}
        for log in set(self.git_logs) - logs:
            self.git_logs.pop(log).cancel()
        for log in logs - set(self.git_logs):
            self.git_logs[log] = Gio.File.new_for_path(log).monitor_file(Gio.FileMonitorFlags.NONE, None)
            self.git_logs[log].connect("changed", lambda *_: self.look_soon(300))

    def look_soon(self, ms=900):
        """git asked again, once for all that comes meanwhile; not while the window isn't on a screen (shown_changed)."""
        if not self.look_tick:
            self.look_tick = GLib.timeout_add(ms, self.look_now)

    def look_now(self):
        self.look_tick = 0
        host = self.host
        if not getattr(host, "shown", True):
            self.stale = True
            return False
        if self.looking:
            self.look_again = True
            return False
        self.looking, folder = True, self.facts_for

        def go():
            try:
                facts = agentcard.look(folder)
            except Exception as e:   # (a folder gone under it)
                facts = {"folder": folder, "root": "", "why": repr(e)}
            GLib.idle_add(self.looked, facts)
        threading.Thread(target=go, daemon=True).start()
        return False

    def looked(self, facts):
        self.looking = False
        if facts["folder"] == self.facts_for and facts != self.facts:
            self.facts = facts
            self.show_facts()
            self.follow_logs()
            self.paint_side()
        if self.look_again or facts["folder"] != self.facts_for:
            self.look_again = False
            self.look_soon()
        return False

    def shown_changed(self, shown):
        if shown and self.stale:
            self.stale = False
            self.look_soon(1)
        if shown:
            self.follow_stats()
            if self.clocks and not self.clock_tick:
                self.tick_clocks()

    # ---- what the thread used and uses, in the card ----
    def window_of(self, t):
        """How many tokens its context may hold (0: not known)."""
        return self.ctx_window or (lib.claude_compacts(self.model, self.context) if t["harness"] == "claude" else 0)

    def paint_activity(self):
        t = self.thread()
        if not t and not self.at_home():
            return
        subs = [k for k in self.threads if t and k.get("parent") == t["name"]]
        own = (t or {}).get("agents") or []   # (only the newest are listed: their n counts them all)
        folder, harness = (self.folder_of(t), t["harness"]) if t else (self.project, self.home_agent)
        has = self.tally.get("has") if t else None   # (what a Claude Code thread really has, by its own log)
        besides = [(s, agentstats.named(s)) for s in has] if has is not None else \
            agentstats.own(harness, (t["account"] if t else self.home_account) or "main", folder)
        now = {"tally": self.tally if t else {}, "stats": self.stats if t and self.stats_for == t["name"] else {},
               "servers": agentstats.servers(folder), "elsewhere": agentstats.elsewhere(folder), "own": besides, "agent": harness_name(harness),
               "agents": (len(subs) + max((a.get("n", 1) for a in own), default=0),
                          sum(k["state"] in ("working", "busy") for k in subs) + sum(a["state"] == "working" for a in own)),
               "context": self.context if t else 0, "window": self.window_of(t) if t and self.context else 0}
        self.card.activity(now)
        if self.small_card and self.small_card.get_mapped():
            self.small_card.activity(now)

    def follow_stats(self):
        """Its CPU, memory and browsers are read while the card is in sight: every 3 s while it works or has a browser open,
        every 10 s else. Out of sight nothing runs."""
        t = self.thread()
        name = t and t.get("pid") and t["name"]
        if name != self.stats_for:
            self.stats_for, self.stats, self.stats_last = name, {}, None
            if self.stats_tick:
                GLib.source_remove(self.stats_tick)
                self.stats_tick = 0
        if name and not self.stats_tick and self.card_seen():
            self.stats_tick = GLib.idle_add(self.read_stats)

    def card_seen(self):
        return getattr(self.host, "shown", True) and (self.card.get_visible() or bool(self.small_card and self.small_card.get_mapped()))

    def read_stats(self):
        self.stats_tick, t = 0, self.thread()
        if not t or not t.get("pid") or t["name"] != self.stats_for or not self.card_seen():
            return False
        if self.stats_last and time.time() - self.stats_last[1] > 40:   # (it wasn't in sight for a while: what it uses now, not since)
            self.stats_last = None
        first = not self.stats_last
        now, self.stats_last = agentstats.read(t["pid"], self.stats_last)
        if not now:   # its pane is gone
            self.stats = {}
            self.paint_activity()
            return False
        # as the card says it: it isn't drawn again for less. (CPU is told from two readings)
        self.stats = {**now, "cpu": self.stats.get("cpu", 0) if first else round(now["cpu"]), "memory": round(now["memory"], -6)}
        self.paint_activity()
        wait = 1 if first else 3 if t["state"] in ("working", "busy") or self.stats["cpu"] >= 3 or now["browser"] or now["chrome"] else 10
        self.stats_tick = GLib.timeout_add(1000 * wait, self.read_stats)
        return False

    def panel(self, name):
        self.launch(os.path.join(os.path.dirname(os.path.abspath(__file__)), name))

    def show_kids(self):
        """The agents it started, under it in the list: shown or folded, as the button on its row does."""
        b = self.kids_btns.get(self.current)
        if b and b.get_mapped():
            b.emit("clicked")

    def show_facts(self):
        f = self.facts
        self.card.paint(f)
        if self.small_card and self.small_card.get_mapped():
            self.small_card.paint(f)
        agentcard.counts(self.diff_nums, f)
        if self.code.get_mapped():   # (something in it changed)
            self.code.load()
        self.paint_tree()   # (a branch switched, here or anywhere)
        self.on_branch.set_text(f.get("branch") or "")
        where = (f.get("root") or f["folder"]).replace(lib.HOME, "~", 1)
        self.branch.set_tooltip_text(f"The branches in {where}: {f['branch']}" if f.get("repos") else f"Its branch, in {where}: switch to another")
        self.fit_strip()

    def sharing(self, root):
        """(the title of a thread at work in that checkout or "", how many others are in it)"""
        here = [t for t in self.threads if t["kind"] == "agent" and root in agentcard.roots_of(self.folder_of(t))]
        busy = next((t for t in here if t["state"] in ("working", "busy", "needs") or any(a["state"] == "working" for a in t.get("agents") or [])), None)
        me = (self.current or "").partition("@")[0]
        return (said_title(busy) or busy["name"]) if busy else "", sum(t["name"] != me for t in here)

    def switch(self, name, how, where="", root=""):
        root = root or self.facts.get("root")
        busy, _ = self.sharing(root)   # (one may have started since the list was opened)
        if busy:
            return self.say(f"\u201c{busy}\u201d is working in this folder: switch once it's done", "bad", 6)

        def go():
            GLib.idle_add(self.switched, root, name, *agentcard.switch(root, name, how, where))
        threading.Thread(target=go, daemon=True).start()

    def switched(self, root, name, ok, said, files):
        self.look_soon(1)
        if ok:   # (the card says it)
            return False
        if not files:
            self.say(said, "bad", 8)
            return False
        names = ", ".join(files[:3]) + (f" and {len(files) - 3} more" if len(files) > 3 else "")
        d = Gtk.AlertDialog(message=f"Can't switch to {name} yet", detail=f"It would overwrite changes that aren't committed: {names}. "
                            "Nothing was touched. Commit them first.", buttons=["Cancel", "Commit\u2026"], cancel_button=0, default_button=1, icon="\ue725")

        def done(dlg, res):
            try:
                if dlg.choose_finish(res) == 1:
                    self.commit(root)
            except GLib.Error:
                pass
        d.choose(self.main.get_root(), None, done)
        return False

    def launch(self, *argv):   # (not "beside": self.beside is the box beside the chat, and hid it)
        subprocess.Popen(argv, start_new_session=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def open_file(self, path):
        """A file the agent changed (or wrote about), in the files column, beside the others of its folder."""
        folder = self.folder_of(self.thread()) if self.thread() else ""
        path = os.path.normpath(os.path.join(folder, os.path.expanduser(path)))
        if not os.path.isfile(path):
            return self.say("It isn't there any more", "bad", 5)
        folder = folder if folder and path.startswith(folder.rstrip("/") + "/") else os.path.dirname(path)
        self.code_at(folder, os.path.relpath(path, folder))

    def open_code(self):
        self.launch("uwsm", "app", "--", "code", self.facts.get("root") or self.facts["folder"])

    def commit(self, root=""):
        """Commit (commitgui.py), which takes a path from ~/code. root: that one of the folder's repos."""
        self.launch(os.path.join(os.path.dirname(os.path.abspath(__file__)), "commitgui.py"),
                    os.path.relpath(root or self.facts["root"], os.path.expanduser("~/code")))

    def uncommitted(self, root=""):
        if not self.current:   # (Changes is a thread's; Commit lists the folder's changes)
            return self.commit(root)
        self.launch(AGENTMUX, "diff", self.current.partition("@")[0], "uncommitted", *([root] if root else []))

    def in_kitty(self, name):
        """The thread's own screen in a kitty window of its own (the thread keeps running when it closes)."""
        subprocess.Popen(["uwsm", "app", "--", "kitty", "--config", os.path.expanduser("~/.config/kitty/agentmux.conf"),
                          "--title", name, *lib.AGENTS, "attach", "-t", f"={name}"], env=lib.no_tmux_env(),
                         start_new_session=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def details_of(self, name):
        subprocess.Popen([os.path.join(os.path.dirname(os.path.abspath(__file__)), "threadgui.py"), name],
                         start_new_session=True)

    # ---- the real screen -------------------------------------------------------------------------
    def toggle_term(self):
        if self.stack.get_visible_child_name() == "term":
            self.stop_term()
            self.stack.set_visible_child_name("chat")
            self.paint_head()
            self.text.grab_focus()
        else:
            self.show_term()

    def show_term(self):
        if not self.current:
            return
        self.stop_term()
        self.finder.close(False)
        self.term_on = True
        self.paint_asks()
        env = [f"{k}={v}" for k, v in lib.no_tmux_env().items()] + ["TERM=xterm-256color"]
        self.term.spawn_async(Vte.PtyFlags.DEFAULT, None, lib.AGENTS + ["attach", "-t", f"={self.current.partition('@')[0]}"], env,
                              GLib.SpawnFlags.SEARCH_PATH, None, None, -1, None, self.spawned)
        self.stack.set_visible_child_name("term")
        self.term_btn.add_css_class("on")
        self.composer.set_visible(False)   # you type into the screen itself
        self.term.grab_focus()

    def spawned(self, _t, pid, _err, *_):
        self.term_child = pid if pid and pid > 0 else None

    def stop_term(self):
        """The screen's client goes (the thread keeps running: it's only a view of it)."""
        if self.term_on:
            self.term_on = False
            self.paint_asks()
        self.composer.set_visible(True)
        self.term_btn.remove_css_class("on")
        end_view(self.term_child)
        self.term_child = None

    def fit_terms(self):
        """The same share of the window for the chat when its width changes (or the terminals come)."""
        width = self.body.get_width()
        if self.beside.get_visible() and self.stage.get_visible() and width > 0 and not self.dragging:
            name, least = self.beside_what()
            only = name == "app_code_share" and self.code.alone()   # the folders without a file: as wide as they are, not a share
            self.body.set_position(int(width - max(least, min(self.code.kept["alone"], width // 2)) if only else min(width * self.shares[name], width - least)))
        return False

    def beside_what(self):
        """(the name its share is kept by, its narrowest) of what is beside the chat."""
        return ("app_plan_share", PLAN_LEAST) if self.plan.get_visible() else ("app_code_share", self.code.least()) if self.code.get_visible() \
            else ("app_share", TERMS_LEAST)

    def place_grip(self, *_):
        """The strip stays over the line, wherever that goes."""
        self.grip.set_margin_start(0 if self.code.filled else max(0, self.body.get_position() - GRIP // 2))

    def grip_held(self, drag, x, _y):
        at = self.body.get_position()
        if self.code.filled:   # (at the window's left edge: the chat is drawn back from there)
            at = 0
        if not self.grip.get_visible() or abs(x - at) > (GRIP if self.code.filled else GRIP / 2):
            drag.set_state(Gtk.EventSequenceState.DENIED)   # a press anywhere else
            return
        self.dragging, self.drag_at = True, at
        self.drag_least = self.stage.measure(Gtk.Orientation.HORIZONTAL, -1)[0]
        self.grip.add_css_class("held")

    def grip_moved(self, drag, dx, _dy):
        if self.dragging and dx:
            drag.set_state(Gtk.EventSequenceState.CLAIMED)
            least = self.drag_least
            if self.code.get_visible() and not self.code.alone():   # the files may cover the chat, to the window's edge; let go there, they have it all
                least = 0
                self.body.set_shrink_start_child(True)
                if self.code.filled and dx > 0:
                    self.code.fill_width(False)
                    self.drag_least = self.stage.measure(Gtk.Orientation.HORIZONTAL, -1)[0]
            self.body.set_position(int(max(least, min(self.drag_at + dx, self.body.get_width() - self.beside_what()[1]))))

    def grip_left(self, *_):
        if not self.dragging:
            return
        self.dragging = False
        self.grip.remove_css_class("held")
        if self.code.get_visible() and not self.code.filled and not self.code.alone():
            at = self.body.get_position()
            if at < self.drag_least / 2:
                self.code.fill_width(True)
            elif at < self.drag_least:   # (no half chat)
                self.body.set_position(self.drag_least)
            self.body.set_shrink_start_child(False)
        if self.code.filled:
            return self.place_grip()
        if self.body.get_position() != self.drag_at:
            self.set_share(self.body.get_position() / self.body.get_width())
        else:   # a click: a double one chose the usual width while it was held
            self.fit_terms()

    def set_share(self, share):
        """The chat's part of the width, kept for the next time."""
        name = self.beside_what()[0]
        if name == "app_code_share" and self.code.alone():
            self.code.kept["alone"] = codepane.ALONE if share == CODE_SHARE else int((1 - share) * self.body.get_width())
            self.code.keep(self.code.kept)
            return self.fit_terms()
        self.shares[name] = round(share, 3)
        lib.update_state(**{name: self.shares[name]})
        self.fit_terms()

    def terms_shown(self, *_):
        self.beside.set_visible(self.terms.get_visible() or self.code.get_visible() or self.plan.get_visible())
        on = self.beside.get_visible() and self.stage.get_visible()
        (self.head.add_css_class if on else self.head.remove_css_class)("beside")
        self.grip.set_visible(on or self.code.filled)
        self.place_grip()
        GLib.idle_add(self.fit_terms, priority=GLib.PRIORITY_HIGH)

    def toggle_terms(self):
        """This project's terminals, shown or away: each project has its own (state "app_terms")."""
        if self.page:   # (beside a thread, not beside Settings)
            return
        on = not self.terms.get_visible()
        self.close_plan(terms=False)
        if on and not self.project:
            return self.say("Open a project first", "bad", 3)
        self.show_terms(on)

    def show_terms(self, on):
        (self.terms_open.add if on else self.terms_open.discard)(self.project)
        if on:   # (the one place beside the chat)
            self.code_open.discard(self.project)
        lib.update_state(app_terms=sorted(self.terms_open), app_code=sorted(self.code_open))
        self.terms_follow(focus=True)
        if not on:
            self.text.grab_focus()

    def terms_follow(self, focus=False):
        """The column is the shown project's: its terminals or its files if they're open there, away otherwise (and beside a page or a plan)."""
        room = self.listed is not None and not self.page and not self.plan.get_visible()
        self.code_follow(room, focus)
        on = bool(self.project in self.terms_open and room)
        if on and (not self.terms.get_visible() or self.terms.at != self.project):
            self.terms.set_visible(True)
            self.terms.open(focus)
        elif on and focus:
            self.terms.view.grab_focus()
        elif not on and self.terms.get_visible():
            self.terms.close()
            self.terms.set_visible(False)
        (self.terms_btn.add_css_class if on else self.terms_btn.remove_css_class)("on")

    # ---- the project's files ------------------------------------------------------------------------
    def toggle_code(self):
        """This project's files beside the chat (codepane.py), in the terminals' place: shown or away, each project its own (state "app_code")."""
        if self.page:
            return
        on = not self.code.get_visible()
        self.close_plan(terms=False)
        if on and not self.project:
            return self.say("Open a project first", "bad", 3)
        self.show_code(on)

    def show_code(self, on):
        (self.code_open.add if on else self.code_open.discard)(self.project)
        self.code_asked = None
        if on:
            self.terms_open.discard(self.project)
        elif self.code.filled:   # (the chat back)
            self.code.fill_width(False)
        lib.update_state(app_terms=sorted(self.terms_open), app_code=sorted(self.code_open))
        self.terms_follow(focus=True)
        if not on:
            self.text.grab_focus()

    def code_folder(self):
        """Whose files: the thread's own folder (its worktree), or the project's."""
        return self.code_asked[1] if self.code_asked and self.code_asked[0] == self.draft_key() else \
            self.folder_of(self.thread()) if self.thread() else self.project

    def code_follow(self, room, focus):
        on = bool(self.project in self.code_open and room)
        came = on and not self.code.get_visible()
        if self.code.filled and not on:
            self.code.fill_width(False)
        self.code.set_visible(on)
        if on:
            folder = self.code_folder()
            if came or folder != self.code.folder:
                self.code.go(folder, against=self.code.against if folder == self.code.folder else "")
            if focus:
                self.code.take_keys()
        (self.code_btn.add_css_class if on else self.code_btn.remove_css_class)("on")

    def code_at(self, folder, file="", against="", mode="diff"):
        """That file there, whichever is shown now; a folder that is no project's too."""
        self.close_plan(terms=False)
        if not self.project:
            return self.say("Open a project first", "bad", 3)
        folder = os.path.abspath(folder)
        self.show_code(True)
        if folder != self.code.folder:
            self.code_asked = self.draft_key(), folder
        self.code.go(folder, file, against, mode)

    def code_called(self, folder, file, against):
        """From another panel (codeopen.py): the project it's in comes up first."""
        folder = os.path.abspath(folder)
        here = self.folder_of(self.thread()) if self.thread() else self.project
        whose = max((p for p in self.every if (folder + "/").startswith(p.rstrip("/") + "/")), key=len, default=None)
        if self.page or folder != here and whose and whose != self.project:
            self.project = whose or self.project
            self.show_home()
            self.paint_side()
        self.code_at(folder, file, against)

    # ---- keys ------------------------------------------------------------------------------------
    def step(self, by):
        """The next (by 1) or previous (-1) thread as the list shows them."""
        order = [n for n in self.rows]   # paint_side filled it top to bottom
        if not order:
            return
        at = order.index(self.current) if self.current in order else (-1 if by > 0 else len(order))
        self.open_thread(order[max(0, min(len(order) - 1, at + by))])

    def key_early(self, _c, keyval, _code, state):
        """The keys that work inside a terminal too."""
        ctrl, alt = state & Gdk.ModifierType.CONTROL_MASK, state & Gdk.ModifierType.ALT_MASK
        if self.page and getattr(self.pages[self.page], "recording", None):
            return False   # Settings is taking a new shortcut
        action = self.keys.action(keyval, state)
        in_terminal = self.terms.view.has_focus() or self.term.has_focus()
        if self.code.holds_keys():
            if self.code.key(keyval, state):
                return True
            if keyval == Gdk.KEY_Escape and not self.code.typing():
                self.code.fill_width(False) if self.code.filled else self.text.grab_focus()
                return True
        swept = [w for w in (self.chat, getattr(self.ask_box.get_first_child(), "inner", None), self.plan.page)
                 if w and w.sweep.parts and w.get_mapped()] if not self.code.holds_keys() else []
        if keyval in (Gdk.KEY_c, Gdk.KEY_Insert) and ctrl and not alt and swept and not in_terminal:
            self.main.get_clipboard().set(swept[-1].sweep.text())   # selected across several texts (one's own: GTK's)
            return True
        if action in ("previous", "next", "terminals", "screen") or action and not in_terminal and action != "search":
            self.act(action)
        elif alt and not ctrl and self.ask_box.get_visible() and self.ask_box.get_first_child() \
                and self.ask_box.get_first_child().key(keyval):
            pass
        else:
            return False
        return True

    def act(self, action):
        {"previous": lambda: self.step(-1), "next": lambda: self.step(1), "needs": self.next_needs,
         "search": self.search.grab_focus, "find": self.find_words, "new": self.new_thread, "open": self.open_project, "screen": self.toggle_term,
         "terminals": self.toggle_terms, "code": self.toggle_code, "changes": self.changes, "details": self.details, "card": self.toggle_card,
         "expand": lambda: self.composer.get_mapped() and self.expand(not self.big)}[action]()

    def find_words(self):
        """In the conversation shown; anywhere else (home, a page, the agent's own screen) in the threads."""
        if self.current and not self.page and self.stack.get_visible_child_name() == "chat":
            return self.finder.open()
        self.search.grab_focus()

    def tips(self):
        """The buttons' tooltips name their keys."""
        self.counted = None   # (*needs you* names its own: paint_counts)
        for b, text, action in self.tipped:
            b.set_tooltip_text(f"{text} ({self.keys.text(action)})")

    def key_pressed(self, _c, keyval, _code, state):
        ctrl = state & Gdk.ModifierType.CONTROL_MASK
        if self.page and not ctrl and not self.typing() and self.pages[self.page].key(keyval, state):
            return True   # the page's own (F2, Del, Esc…)
        if keyval == Gdk.KEY_Escape and self.page and not self.typing():
            self.leave_page()
            return True
        if self.keys.action(keyval, state) == "search":
            self.search.grab_focus()
        elif keyval == Gdk.KEY_Escape and self.plan.get_visible() and not self.typing():
            self.close_plan()
        elif keyval == Gdk.KEY_F1:
            self.show_keys()
        else:
            return False
        return True


def make():
    return Agents()


def main():
    try:   # the terminals' clients of the window this one replaced (restart: the same process, so still its children)
        while os.waitpid(-1, os.WNOHANG)[0]:
            pass
    except ChildProcessError:
        pass
    lib.log_uncaught("agentsgui.py")
    lib.own_share("app", 400)   # as your Chrome's (closedlib.YOURS)
    run(make(), APP_ID, (1280, 760), toggle=False)


if __name__ == "__main__":
    main()
