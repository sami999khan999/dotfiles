#!/usr/bin/env panel
# netgui.py — the network panel as a GTK window (Tokyo Night): the connection, live traffic and
# its details. Running it again closes it. Also a section of the Control Center.
#
#   Enter / "Manage connections"   the Connections panel over this one (connectionsgui.py: Wi-Fi, saved
#                                  connections and their settings, the hostname)
#   v                              1.1.1.1 (Cloudflare WARP) on / off
#
# The readings are netpanel.py's (nmcli, ip, /sys/class/net) and warplib.py's (1.1.1.1); this only draws them.
import os, subprocess, sys, threading

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from gtkkit import (Gdk, GLib, Gtk, View, box, button, dropdown, label, rgbf, rule_heading, run, scrolled, setting_row,
                    switch, themelib)
from uikit import carded
import netpanel
import warplib   # local/lib/hypr, on the path through gtkkit

CSS = ".red { color: #f7768e; } .setting-sub.green { color: #9ece6a; }"
TYPES = {"ethernet": "Cable", "wifi": "Wi-Fi"}
ACCENT, TRACK = rgbf("#6b8fe0"), rgbf("#292e42")
CYAN, MAGENTA = rgbf("#7dcfff"), rgbf("#bb9af7")   # the card: down, up
CONNECTIONS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "connectionsgui.py")


def graph(values, height=34, colour=ACCENT):
    """A bar chart of the last HISTORY seconds of one direction, scaled to its own peak."""
    area = Gtk.DrawingArea(hexpand=True, content_height=height, valign=Gtk.Align.END)

    def draw(_area, cr, w, h):
        cr.set_source_rgb(*TRACK)
        cr.rectangle(0, h - 1, w, 1)
        cr.fill()
        vals = values()
        top = max(vals + [1])
        step = w / len(vals)
        cr.set_source_rgb(*colour)
        for i, v in enumerate(vals):
            bar = max(v / top * (h - 2), 1 if v else 0)
            cr.rectangle(i * step, h - 1 - bar, max(step - 2, 1), bar)
        cr.fill()
    area.set_draw_func(draw)
    return area


MODERN = themelib.style() != themelib.TERMINAL


class Network(View):
    title = "Network"
    interval = netpanel.INTERVAL
    hints = [("Enter", "manage connections"), ("v", "1.1.1.1 on / off"), ("Esc", "close")]
    css = CSS

    def __init__(self):
        super().__init__()
        self.net = netpanel.NetworkPanel()   # keeps the traffic history between readings
        self.net.on_details = lambda: GLib.idle_add(lambda: self.update() and False)   # nmcli in a thread
        self.rows = None   # the details' keys as drawn: their labels are only rebuilt when these change
        self.has_warp = warplib.installed()
        self.warp, self.warp_mode, self.warp_follow = None, "", None   # its state: None until first read

    @property
    def icon(self):
        return "\U000f05a9" if self.net.typ == "wifi" else "\U000f0200"   # as the terminal card

    @property
    def tile_info(self):
        return f"{self.net.dev} · {self.net.typ}"

    def build_card(self):
        """The Control Center card, as the terminal one: the connection, down / up with their last
        minute as bars (cyan, purple), and the details."""
        self.hints = [("enter", "manage connections")] + ([("v", "1.1.1.1")] if self.has_warp else [])
        self.dot, self.conn = label("\u25cf"), label("", "bold", ellipsize=True)
        self.state = label("", xalign=1.0)
        traffic = Gtk.Grid(column_spacing=12, row_spacing=4)
        traffic.set_margin_top(10)
        self.rates = {}
        for i, (arrow, attr, colour, cls) in enumerate((("\u2193", "down", CYAN, "cyan"), ("\u2191", "up", MAGENTA, "magenta"))):
            rate = label("", xalign=1.0)
            rate.set_width_chars(10)
            g = graph(lambda a=attr: getattr(self.net, a), 16, colour)
            self.rates[attr], self.rates[attr + "_graph"] = rate, g
            for c, w in enumerate((label(arrow, cls), rate, g)):
                traffic.attach(w, c, i, 1, 1)
        self.details = Gtk.Grid(column_spacing=12, row_spacing=2)
        details = box(True, 4, rule_heading("Details"), self.details)
        details.set_margin_top(12)
        page = box(True, 0, box(False, 10, self.dot, self.conn, self.state), traffic, details)
        self.update()
        self.follow_warp()
        return page

    def traffic(self, height, size="readout"):
        """The two directions beside each other: the rate, its last minute, and what went through."""
        tiles = box(False, 12)
        tiles.set_homogeneous(True)
        self.rates, self.totals = {}, {}
        for name, attr in (("Down", "down"), ("Up", "up")):
            rate = self.rates[attr] = label("", size)
            bars = self.rates[attr + "_graph"] = graph(lambda a=attr: getattr(self.net, a), height, ACCENT)
            self.totals[attr] = label("", "setting-sub", xalign=1.0)
            self.totals[attr].set_hexpand(True)
            top = box(False, 8, label(name, "caption"), self.totals[attr])
            tiles.append(box(True, 4, top, rate, bars, classes=("hub-tile" if self.compact else "card",)))
        return tiles

    def build_hub(self):
        """The Control Center card in a style."""
        self.hints = [("Enter", "manage connections")] + ([("v", "1.1.1.1")] if self.has_warp else [])
        self.dot, self.conn = label("\u25cf"), label("", "bold", ellipsize=True)
        self.state = label("", xalign=1.0)
        self.details = Gtk.Grid(column_spacing=12, row_spacing=5)
        self.details.set_margin_top(10)
        traffic = self.traffic(26, "readout-small")
        traffic.set_margin_top(10)
        page = box(True, 0, box(False, 9, self.dot, self.conn, self.state), traffic, self.details)
        self.update()
        self.follow_warp()
        return page

    def build_modern(self):
        """The connection, the two directions beside each other as Overview's figures, then the rest on cards."""
        self.dot, self.conn = label("\u25cf"), label("", "heading", ellipsize=True)
        self.state, self.device = label("", xalign=1.0), label("", "setting-sub")
        head = box(False, 12, self.dot, box(True, 0, self.conn, self.device), self.state,
                   button("Manage connections", self.manage, tooltip="Wi-Fi, saved connections, hostname (Enter)"))
        for w in (self.dot, self.state, head.get_last_child()):
            w.set_valign(Gtk.Align.CENTER)
        traffic = self.traffic(46)
        traffic.set_margin_top(18)
        for w in (head, traffic):
            w.add_css_class("bare")
        page = box(True, 0, head, traffic, classes=("stage-page",))
        if self.has_warp:
            page.append(rule_heading("1.1.1.1", spaced=True))
            page.append(self.build_warp())
        else:
            self.hints = [h for h in self.hints if h[0] != "v"]
        self.details = Gtk.Grid(column_spacing=16, row_spacing=8)
        page.append(rule_heading("Details", spaced=True))
        page.append(box(False, 0, self.details, classes=("setting",)))
        self.update()
        self.follow_warp()
        return scrolled(carded(page))

    def build(self):
        if self.compact:
            return self.build_hub() if MODERN else self.build_card()
        if MODERN:
            return self.build_modern()
        page = box(True, 0)
        for edge in ("start", "end", "top", "bottom"):
            getattr(page, f"set_margin_{edge}")(24)

        self.dot = label("\u25cf")
        self.conn = label("", "heading", ellipsize=True)
        self.state = label("", xalign=1.0)
        self.device = label("", "dim")
        head = box(False, 12, self.dot, box(True, 0, self.conn, self.device), self.state,
                   button("Manage connections", self.manage, tooltip="Wi-Fi, saved connections, hostname (Enter)"))
        for w in (self.dot, self.state, head.get_last_child()):
            w.set_valign(Gtk.Align.CENTER)
        page.append(head)

        # traffic: each direction's rate as a readout, its last minute as bars beside it
        traffic = Gtk.Grid(column_spacing=24, row_spacing=16)
        traffic.set_margin_top(18)
        self.rates, self.totals = {}, {}
        for i, (name, attr, colour, cls) in enumerate((("\u2193 Down", "down", CYAN, "cyan"),
                                                        ("\u2191 Up", "up", MAGENTA, "magenta"))):
            eyebrow = label(name, cls, "bold")
            rate = label("", "readout")
            self.totals[attr] = label("", "setting-sub")
            left = box(True, 0, eyebrow, rate, self.totals[attr])
            left.set_size_request(170, -1)
            self.rates[attr] = rate
            g = graph(lambda a=attr: getattr(self.net, a), 58, colour)
            self.rates[attr + "_graph"] = g
            traffic.attach(left, 0, i, 1, 1)
            traffic.attach(g, 1, i, 1, 1)
        page.append(traffic)

        if self.has_warp:
            page.append(rule_heading("1.1.1.1", spaced=True))
            page.append(self.build_warp())
        else:
            self.hints = [h for h in self.hints if h[0] != "v"]

        self.details = Gtk.Grid(column_spacing=16, row_spacing=6)
        page.append(rule_heading("Details", spaced=True))
        page.append(self.details)
        self.update()
        self.follow_warp()
        return scrolled(page)

    # ---- 1.1.1.1 ----
    def build_warp(self):
        self.warp_switch = switch(False, self.set_warp)
        self.warp_pick = dropdown(warplib.MODES, "warp", self.pick_warp_mode)
        for w in (self.warp_switch, self.warp_pick):
            w.set_sensitive(False)   # until its state is known
        row = setting_row("Cloudflare WARP", "", self.warp_pick, self.warp_switch)
        self.warp_sub = label("Checking\u2026", "setting-sub")
        row.get_first_child().append(self.warp_sub)
        return row

    def follow_warp(self):
        if self.has_warp and not self.warp_follow:
            self.warp_follow = warplib.Follow(lambda *now: GLib.idle_add(self.warp_changed, *now))

    def warp_changed(self, state, mode):
        self.warp, self.warp_mode = state, mode
        self.update()
        if self.compact:
            return False
        on, what = warplib.is_on(state), warplib.WHAT.get(mode, f"Mode: {mode}")
        for w in (self.warp_switch, self.warp_pick):
            w.set_sensitive(bool(state))
        self.warp_switch.quiet = True
        self.warp_switch.set_active(on)
        self.warp_switch.quiet = False
        modes = [m for m, _ in warplib.MODES]
        if mode in modes:
            self.warp_pick.set_selected(modes.index(mode))
        self.warp_sub.set_text("Not available: its service (warp-svc) isn't running" if not state else
                               f"Connected \u00b7 {what}" if state == "Connected" else
                               f"Off \u00b7 {what} when on" if state == "Disconnected" else f"{state}\u2026")
        self.warp_sub.remove_css_class("green")
        if state == "Connected":
            self.warp_sub.add_css_class("green")
        return False

    def warp_do(self, fn, value):
        """A warp-cli command in a thread; the state it leads to comes through follow_warp()."""
        def work():
            error = fn(value)
            if error:
                GLib.idle_add(self.warp_failed, error)
        threading.Thread(target=work, daemon=True).start()

    def warp_failed(self, error):
        self.warp_changed(self.warp or "", self.warp_mode)   # the switch back to what is
        self.say(error, "bad", 8)
        return False

    def set_warp(self, on):
        self.warp_do(warplib.switch, on)

    def pick_warp_mode(self, mode):
        if mode != self.warp_mode:   # not when warp_changed() shows the current one
            self.warp_do(warplib.set_mode, mode)

    def refresh(self):
        self.net.tick()
        self.update()

    def hidden_refresh(self):
        self.net.tick(details=False)   # the traffic graphs keep their last minute while hidden

    def shown_changed(self, shown):
        if shown:
            self.net.refresh_later()   # the connection may have changed meanwhile (nmcli was skipped)
            self.update()

    def update(self):
        n = self.net
        ip, gw, dns, wifi = n.info
        self.conn.set_text(n.conn or "Not connected")
        ok = n.state == "connected"
        self.state.set_text(n.state if self.compact else n.state.capitalize())
        for w in (self.dot, self.state):   # green when connected, red when not
            w.remove_css_class("green" if not ok else "red")
            w.add_css_class("green" if ok else "red")
        if not self.compact:
            self.device.set_text(f"{TYPES.get(n.typ, n.typ)} · {n.dev}")
        self.rates["down"].set_text(netpanel.rate(n.down[-1]))
        self.rates["up"].set_text(netpanel.rate(n.up[-1]))
        self.rates["down_graph"].queue_draw()
        self.rates["up_graph"].queue_draw()

        if self.warp == "Connected" and self.warp_mode in warplib.WHAT:   # both modes answer DNS themselves
            dns = "1.1.1.1, encrypted"
        kv = [("IP" if self.compact else "IP address", ip), ("Gateway" if self.compact else "Router", gw), ("DNS", dns)] + ([("Wi-Fi", wifi)] if wifi else [])
        if self.compact and self.has_warp:
            kv.append(("1.1.1.1", "Off" if self.warp == "Disconnected" else "\u2026" if self.warp is None else
                       "Not available" if not self.warp else
                       dict(warplib.MODES).get(self.warp_mode, self.warp_mode) if self.warp == "Connected" else
                       f"{self.warp}\u2026"))
        through = netpanel.total(n.prev[0]), netpanel.total(n.prev[1])
        if not self.compact or MODERN:   # beside each direction's rate
            self.totals["down"].set_text(f"{through[0]} received")
            self.totals["up"].set_text(f"{through[1]} sent")
        else:
            kv += [("Received", through[0]), ("Sent", through[1])]
        keys = [k for k, _ in kv]
        if keys != self.rows:   # (Wi-Fi came or went) built again; otherwise only their text changes
            while (child := self.details.get_first_child()) is not None:
                self.details.remove(child)
            self.values = []
            for i, k in enumerate(keys):
                key = label(k, "dim")
                key.set_size_request(80 if self.compact else 90, -1)
                self.details.attach(key, 0, i, 1, 1)
                self.values.append(label("", ellipsize=True))
                self.details.attach(self.values[-1], 1, i, 1, 1)
            self.rows = keys
        for value, (_, v) in zip(self.values, kv):
            if value.get_text() != v:
                value.set_text(v)

    def manage(self):
        # a popup over this one: this one hides until it closes (gtkkit's hide_under), then is back
        subprocess.Popen([CONNECTIONS], start_new_session=True,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def key(self, keyval, state):
        if keyval in (Gdk.KEY_Return, Gdk.KEY_KP_Enter) and not self.typing():
            self.manage()
            return True
        if keyval == Gdk.KEY_v and self.warp and not self.typing():
            self.set_warp(not warplib.is_on(self.warp))
            return True
        return False


def make():
    """The view, for run() here and for the Control Center."""
    return Network()


def main():
    run(make(), "panels.network", (680, 620))


if __name__ == "__main__":
    main()
