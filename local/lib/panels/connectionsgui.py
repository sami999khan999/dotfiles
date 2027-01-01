#!/usr/bin/env panel
# connectionsgui.py — the network connections manager as a GTK window (Tokyo Night), in place of nmtui:
# the Wi-Fi networks in range, the other saved connections (wired, VPN, Wi-Fi out of range) and this PC's
# name. The Network panel's "Manage connections" (Enter there) opens it; running it again closes it.
#
#   Wi-Fi      in range, strongest first: Connect (asks a new secured one's password), Disconnect, Forget;
#              Hidden network joins one that doesn't announce its name
#   Saved      every other connection NetworkManager keeps (not Docker's bridges): Connect / Disconnect, Forget
#   Settings   a saved one's name, connect automatically, IPv4 (automatic or a fixed address), DNS, the Wi-Fi
#              password; Save applies them at once to a connection that's up (nmcli device reapply)
#   This PC    the hostname (hostnamectl, which asks for the password)
#   keys       ↑↓ select   Enter connect / disconnect   f forget   r scan   w Wi-Fi on / off
#
# Reads and most changes are nmcli, in a thread; NetworkManager's D-Bus signals say when to read again
# (nothing polls). A Wi-Fi password never goes on a command line, where any process can read it: a new
# network is added over D-Bus (AddAndActivateConnection), a saved one's password changed with Update.
import ipaddress, os, re, socket, subprocess, sys, threading

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from gtkkit import (Gdk, Gio, GLib, Gtk, View, box, button, clear, dropdown, label, rule_heading, run, scrolled,
                    setting_row, show_icon, switch, themelib)
from uikit import carded
from uiframe import Frame, nav_list

NM, NM_PATH = "org.freedesktop.NetworkManager", "/org/freedesktop/NetworkManager"
SETTINGS, CONNECTION = NM + ".Settings", NM + ".Settings.Connection"
ENV = dict(os.environ, LC_ALL="C")   # nmcli's words in English whatever the locale: they're parsed
WIFI = "802-11-wireless"
SKIP = {"loopback", "bridge", "tun", "veth", "dummy", "wifi-p2p"}   # Docker's and libvirt's: not ours to manage
KINDS = {"802-3-ethernet": "Wired", WIFI: "Wi-Fi network", "vpn": "VPN", "wireguard": "WireGuard",
         "gsm": "Mobile broadband", "bluetooth": "Bluetooth", "pppoe": "DSL"}
ICONS = {"802-3-ethernet": "\U000f0200", "vpn": "\U000f0582", "wireguard": "\U000f0582", WIFI: "\U000f092e"}
ICON_OTHER, ICON_HIDDEN, ICON_PC = "\U000f0318", "\U000f0415", "\U000f0379"
STRENGTH = ("\U000f091f", "\U000f0922", "\U000f0925", "\U000f0928")   # the bar's; each +2 is the same with a lock

CSS = """
.cx-row { padding: 2px 0; }
list > row.cx-plain .rule-head { margin: 8px 0 2px 0; }
.cx-icon { color: #6b8fe0; font-size: 13pt; min-width: 26px; }
.cx-empty { color: #565f89; padding: 8px 0; }
list > row.cx-plain, list > row.cx-plain:hover { background: transparent; padding-left: 0; padding-right: 0; }
.cx-form { margin-top: 4px; }
"""

# why an activation ended (NMActiveConnectionStateReason), for the person who clicked Connect
REASONS = {5: "no address from the network (DHCP)", 6: "it took too long", 9: "wrong password",
           10: "the login was refused", 14: "the device went away"}
ERRORS = [("Secrets were required", "wrong or missing password: type it under Settings, then Connect"),
          ("802-1x", "an enterprise (802.1X) network: not supported here"),
          ("No network with SSID", "not in range"), ("Timeout", "it took too long"),
          ("not authorized", "not allowed (polkit)"), ("Not authorized", "not allowed (polkit)")]


def friendly(text):
    text = re.sub(r"^GDBus\.Error:\S+: ", "", str(text).strip())
    return next((say for key, say in ERRORS if key in text), text.split("\n")[-1].removeprefix("Error: "))


def nmcli(*args, timeout=60):
    """(ok, stdout, or what went wrong) of one nmcli command."""
    try:
        p = subprocess.run(["nmcli", *args], capture_output=True, text=True, timeout=timeout, env=ENV)
    except (OSError, subprocess.TimeoutExpired) as e:
        return False, str(e)
    return p.returncode == 0, p.stdout if p.returncode == 0 else (p.stderr or p.stdout).strip()


def fields(line):
    """One line of nmcli -t, split at its colons (one inside a value comes as '\\:')."""
    out, cur, esc = [], [], False
    for ch in line:
        if esc:
            cur.append(ch)
            esc = False
        elif ch == "\\":
            esc = True
        elif ch == ":":
            out.append("".join(cur))
            cur = []
        else:
            cur.append(ch)
    out.append("".join(cur))
    return out


def rows(*args):
    ok, out = nmcli("-t", *args, timeout=15)
    return [fields(l) for l in out.splitlines() if l] if ok else []


def key_mgmt(security):
    """nmcli's SECURITY column -> (key-mgmt for a new connection, or None if open; why we can't, or "")."""
    sec = security.replace("--", "").split()
    if not sec:
        return None, ""
    if "802.1X" in sec:
        return None, "an enterprise (802.1X) network: not supported here"
    if sec == ["WEP"]:
        return None, "WEP, long broken: not supported here"
    if sec == ["OWE"]:
        return "owe", ""
    return ("sae" if "WPA3" in sec and not {"WPA1", "WPA2"} & set(sec) else "wpa-psk"), ""


def read_state(ssids):
    """Everything the list shows. ssids: uuid -> SSID of saved Wi-Fi, filled in here (the name is usually
    the SSID, but not always), kept between reads."""
    general = rows("-f", "WIFI-HW,WIFI", "general")
    hw, on = (general[0] + ["", ""])[:2] if general else ("", "")
    active = {r[0]: {"dev": r[1], "state": r[2]} for r in rows("-f", "UUID,DEVICE,STATE", "connection", "show", "--active")
              if len(r) == 3}
    wifi_dev = next((r[0] for r in rows("-f", "DEVICE,TYPE", "device") if len(r) == 2 and r[1] == "wifi"), None)
    conns = []
    for r in rows("-f", "NAME,UUID,TYPE,TIMESTAMP", "connection"):
        if len(r) != 4 or r[2] in SKIP:
            continue
        c = {"name": r[0], "uuid": r[1], "type": r[2], "ts": int(r[3] or 0), **active.get(r[1], {})}
        if c["type"] == WIFI:
            if r[1] not in ssids:
                got = rows("-f", "802-11-wireless.ssid", "connection", "show", r[1])
                ssids[r[1]] = got[0][-1] if got else r[0]
            c["ssid"] = ssids[r[1]]
        conns.append(c)
    aps = {}
    if wifi_dev and on == "enabled":
        # --rescan no: the list NetworkManager has (otherwise a list over 30 s old makes the command wait for
        # a scan); r and opening the panel ask for one
        for r in rows("-f", "IN-USE,SSID,SIGNAL,SECURITY,FREQ", "device", "wifi", "list", "--rescan", "no"):
            if len(r) != 5 or not r[1]:
                continue
            ap = {"ssid": r[1], "signal": int(r[2] or 0), "security": r[3], "freq": r[4], "in_use": r[0] == "*"}
            old = aps.get(r[1])
            if not old or ap["signal"] > old["signal"] or ap["in_use"]:
                ap["in_use"] = ap["in_use"] or bool(old and old["in_use"])
                aps[r[1]] = ap
    return {"wifi_hw": hw == "enabled" and bool(wifi_dev), "wifi_on": on == "enabled", "wifi_dev": wifi_dev,
            "conns": conns, "aps": aps, "host": socket.gethostname()}


def read_detail(uuid):
    """A saved connection's settings and, while it's up, its addresses."""
    want = ("connection.id,connection.type,connection.autoconnect,ipv4.method,ipv4.addresses,ipv4.gateway,"
            "ipv4.dns,802-11-wireless-security.key-mgmt,GENERAL.STATE,GENERAL.DEVICES,IP4.ADDRESS,IP4.GATEWAY,IP4.DNS")
    d = {}
    for r in rows("-f", want, "connection", "show", uuid):
        if len(r) >= 2:
            k = re.sub(r"\[\d+\]$", "", r[0])
            v = ":".join(r[1:])
            d[k] = f"{d[k]}, {v}" if k in d and v else v or d.get(k, "")
    return d


MODERN = True   # one layout in every style


class Connections(View):
    title = "Connections"
    icon = STRENGTH[-1]
    framed = False   # Modern: the frame round the list and the settings (uiframe.py) is the window's own
    interval = 0   # NetworkManager's signals say when something changed
    hints = [("↑↓", "select"), ("Enter", "connect / disconnect"), ("f", "forget"), ("r", "scan"),
             ("w", "Wi-Fi"), ("Esc", "close")]
    css = CSS

    def __init__(self):
        super().__init__()
        self.bus = Gio.bus_get_sync(Gio.BusType.SYSTEM, None)
        self.state = {"wifi_hw": False, "wifi_on": False, "wifi_dev": None, "conns": [], "aps": {}, "host": ""}
        self.ssids = {}          # uuid -> SSID of saved Wi-Fi (read_state)
        self.items = []          # the list's rows: dicts with "key"
        self.rows = {}           # key -> its row's widgets
        self.shape = None
        self.sel = None          # the selected row's key
        self.busy = {}           # key -> "Connecting…" while an action runs
        self.armed, self.armed_timer = None, 0
        self.loading = self.again = False
        self.pending = 0
        self.scanning = False
        self.detail_for = None   # (key, uuid) the detail pane was built for
        self.form = {}           # the settings form's widgets
        self.info, self.info_uuid = {}, None   # read_detail() of the selected saved connection, and its uuid

    # ---- reading --------------------------------------------------------------------------------
    def reload(self):
        """Read NetworkManager again, in a thread; a change meanwhile reads once more after."""
        if self.loading:
            self.again = True
            return
        self.loading, self.again = True, False
        uuid = self.item_uuid(self.current())

        def work():
            state = read_state(self.ssids)
            info = read_detail(uuid) if uuid else {}
            GLib.idle_add(self.loaded, state, uuid, info)
        threading.Thread(target=work, daemon=True).start()

    def loaded(self, state, uuid, info):
        self.loading = False
        self.state = state
        if uuid and uuid == self.item_uuid(self.current()):
            self.info, self.info_uuid = info, uuid
        self.update()
        self.ready("detail")
        if self.again:
            self.reload()
        return False

    def changed(self, *_):
        """A NetworkManager signal: read again once the burst is over (a scan sends one per network, and
        Docker's containers come and go as devices)."""
        if not self.pending:
            self.pending = GLib.timeout_add(600, self.on_changed)

    def on_changed(self):
        self.pending = 0
        self.reload()
        return False

    def scan(self):
        if not (self.state["wifi_dev"] and self.state["wifi_on"]) or self.scanning:
            return
        self.scanning = True
        self.paint_headings()

        def work():
            nmcli("device", "wifi", "rescan", timeout=30)   # "not allowed so soon after the last": fine
            GLib.timeout_add(4000, self.scan_done)   # the results come in as signals over a few seconds
        threading.Thread(target=work, daemon=True).start()

    def scan_done(self):
        self.scanning = False
        self.paint_headings()
        return False

    # ---- the list's items ------------------------------------------------------------------------
    def build_items(self):
        s = self.state
        conns = s["conns"]
        by_ssid = {}
        for c in sorted(conns, key=lambda c: (not c.get("state"), -c["ts"])):   # the one up, else the newest
            if c["type"] == WIFI:
                by_ssid.setdefault(c["ssid"], c)
        wifi = []
        for ap in s["aps"].values():
            c = by_ssid.get(ap["ssid"])
            wifi.append({"key": "ssid:" + ap["ssid"], "kind": "wifi", "ap": ap, "conn": c})
        wifi.sort(key=lambda i: (not (i["conn"] and i["conn"].get("state")), not i["conn"], -i["ap"]["signal"]))
        in_range = {i["conn"]["uuid"] for i in wifi if i["conn"]}
        saved = [{"key": "uuid:" + c["uuid"], "kind": "conn", "conn": c} for c in conns
                 if c["uuid"] not in in_range and not (c["type"] == WIFI and c["ssid"] in s["aps"])]
        saved.sort(key=lambda i: (not i["conn"].get("state"), i["conn"]["type"] == WIFI, i["conn"]["name"].lower()))
        return wifi, saved

    def current(self):
        return next((i for i in self.items if i["key"] == self.sel), None)

    @staticmethod
    def item_uuid(item):
        return item and item.get("conn") and item["conn"]["uuid"]

    def item_name(self, item):
        if item["kind"] == "wifi":
            return item["ap"]["ssid"]
        return {"conn": lambda: item["conn"]["name"], "hidden": lambda: "Hidden network",
                "host": lambda: "This PC"}[item["kind"]]()

    # ---- actions --------------------------------------------------------------------------------
    def act(self, item=None):
        """Enter / the main button: disconnect, connect, or join a new network."""
        item = item or self.current()
        if not item or item["key"] in self.busy:
            return
        c = item.get("conn")
        if item["kind"] == "host":
            self.set_hostname()
        elif item["kind"] == "hidden":
            self.join_hidden()
        elif c and c.get("state") in ("activated", "activating"):
            self.run_nmcli(item, "Disconnecting…", ["connection", "down", c["uuid"]], f"{c['name']} disconnected")
        elif c:
            pw = self.form.get("password")
            psk = pw.get_text() if pw is not None and self.detail_for[:2] == (item["key"], c["uuid"]) else ""
            self.connect_saved(item, psk)
        else:
            self.join(item)

    def run_nmcli(self, item, doing, args, ok_msg, then=None):
        key = item["key"]
        self.busy[key] = doing
        self.update()

        def work():
            ok, out = nmcli(*args)
            GLib.idle_add(done, ok, out)

        def done(ok, out):
            self.busy.pop(key, None)
            if not ok:
                self.say(f"{self.item_name(item)}: {friendly(out)}", "bad", 8)
            elif then:
                then()
            else:
                self.say(ok_msg)
            self.reload()
            return False
        threading.Thread(target=work, daemon=True).start()

    def connect_saved(self, item, psk=""):
        c = item["conn"]
        if psk:   # a new password first: over D-Bus, never on nmcli's command line
            try:
                self.set_psk(c["uuid"], psk)
            except GLib.Error as e:
                self.say(f"{c['name']}: {friendly(e.message)}", "bad", 8)
                return
            self.form["password"].set_text("")
        self.run_nmcli(item, "Connecting…", ["--wait", "45", "connection", "up", c["uuid"]], f"{c['name']} connected")

    def join(self, item):
        """A network in range that isn't saved yet: its password from the field, then NetworkManager adds
        and connects it. A wrong password removes it again (an unusable one would only retry on its own)."""
        ap = item["ap"]
        mgmt, why = key_mgmt(ap["security"])
        if why:
            self.say(f"{ap['ssid']}: {why}", "bad", 8)
            return
        pw = self.form.get("password")
        psk = pw.get_text() if pw is not None else ""
        if mgmt in ("wpa-psk", "sae") and len(psk) < 8:
            self.say("Type its password (8 characters at least), then Enter")
            if pw is not None:
                pw.grab_focus()
            return
        self.add_and_activate(item, ap["ssid"], mgmt, psk)

    def join_hidden(self):
        f = self.form
        ssid = f["ssid"].get_text().strip()
        mgmt = f["security"]
        psk = f["password"].get_text()
        if not ssid:
            self.say("Type the network's name first")
            f["ssid"].grab_focus()
            return
        if mgmt and len(psk) < 8:
            self.say("Type its password (8 characters at least), then Enter")
            f["password"].grab_focus()
            return
        self.add_and_activate(self.current(), ssid, mgmt, psk, hidden=True)

    def add_and_activate(self, item, ssid, mgmt, psk, hidden=False):
        dev = self.state["wifi_dev"]
        if not dev:
            return
        wifi = {"ssid": GLib.Variant("ay", ssid.encode()), "mode": GLib.Variant("s", "infrastructure")}
        if hidden:
            wifi["hidden"] = GLib.Variant("b", True)
        settings = {"connection": {"id": GLib.Variant("s", ssid), "type": GLib.Variant("s", WIFI)}, WIFI: wifi}
        if mgmt:
            settings["802-11-wireless-security"] = {"key-mgmt": GLib.Variant("s", mgmt)}
            if psk:
                settings["802-11-wireless-security"]["psk"] = GLib.Variant("s", psk)
        key = item["key"]
        self.busy[key] = "Connecting…"
        self.update()
        try:
            path = self.bus.call_sync(NM, NM_PATH, NM, "GetDeviceByIpIface", GLib.Variant("(s)", (dev,)),
                                      GLib.VariantType("(o)"), Gio.DBusCallFlags.NONE, 5000, None).unpack()[0]
        except GLib.Error as e:
            self.busy.pop(key, None)
            self.say(friendly(e.message), "bad", 8)
            return

        def added(bus, res):
            try:
                conn, active = bus.call_finish(res).unpack()
            except GLib.Error as e:
                self.busy.pop(key, None)
                self.say(f"{ssid}: {friendly(e.message)}", "bad", 8)
                self.update()
                return
            self.follow(key, ssid, conn, active)
        self.bus.call(NM, NM_PATH, NM, "AddAndActivateConnection",
                      GLib.Variant("(a{sa{sv}}oo)", (settings, path, "/")), GLib.VariantType("(oo)"),
                      Gio.DBusCallFlags.NONE, 30000, None, added)

    def follow(self, key, ssid, conn, active):
        """Watch the new connection come up, or fail (then it's deleted: a wrong password stays wrong)."""
        sub = None

        def state(_bus, _sender, _path, _iface, _member, params):
            st, reason = params.unpack()
            if st == 2:   # activated
                end(None)
            elif st == 4:   # deactivated
                end(REASONS.get(reason, "couldn't connect"))

        def end(err):
            end_once(err)

        def finish(err):
            self.busy.pop(key, None)
            if err:
                self.bus.call(NM, conn, CONNECTION, "Delete", None, None, Gio.DBusCallFlags.NONE, 5000, None, None)
                self.say(f"{ssid}: {err}", "bad", 8)
            else:
                self.say(f"{ssid} connected")
                pw = self.form.get("password")
                if pw is not None:
                    pw.set_text("")
            self.reload()
        def end_once(err):
            nonlocal sub
            if sub is not None:
                self.bus.signal_unsubscribe(sub)
                sub = None
                finish(err)
        sub = self.bus.signal_subscribe(NM, NM + ".Connection.Active", "StateChanged", active, None,
                                        Gio.DBusSignalFlags.NONE, state)
        # NetworkManager gives up on its own well before this; only if its signal never came
        GLib.timeout_add_seconds(120, lambda: end_once("no answer from NetworkManager") or False)

    def set_psk(self, uuid, psk):
        """A saved Wi-Fi's new password: its settings as they are, with the psk, back through Update."""
        call = lambda path, iface, method, args, out: self.bus.call_sync(
            NM, path, iface, method, args, GLib.VariantType(out) if out else None, Gio.DBusCallFlags.NONE, 10000, None)
        path = call(NM_PATH + "/Settings", SETTINGS, "GetConnectionByUuid", GLib.Variant("(s)", (uuid,)), "(o)").unpack()[0]
        current = call(path, CONNECTION, "GetSettings", None, "(a{sa{sv}})").get_child_value(0)
        settings = {}
        for i in range(current.n_children()):   # unpack() would lose each value's D-Bus type
            name, props = current.get_child_value(i).get_child_value(0), current.get_child_value(i).get_child_value(1)
            settings[name.get_string()] = {props.get_child_value(j).get_child_value(0).get_string():
                                           props.get_child_value(j).get_child_value(1).get_variant()
                                           for j in range(props.n_children())}
        sec = settings.setdefault("802-11-wireless-security", {})
        sec.setdefault("key-mgmt", GLib.Variant("s", "wpa-psk"))
        sec["psk"] = GLib.Variant("s", psk)
        call(path, CONNECTION, "Update", GLib.Variant("(a{sa{sv}})", (settings,)), None)

    def forget(self, item=None):
        item = item or self.current()
        c = item and item.get("conn")
        if not c or item["key"] in self.busy:
            return
        btn = self.form.get("forget")
        if self.armed != item["key"]:   # the first press arms it (red); again within 3 s forgets
            self.disarm()
            self.armed = item["key"]
            if btn is not None:
                btn.add_css_class("armed")
            self.say(f"Forget {c['name']}? Again to confirm: its password and settings go")
            self.armed_timer = GLib.timeout_add(3000, self.disarm)
            return
        self.disarm()
        self.run_nmcli(item, "Forgetting…", ["connection", "delete", c["uuid"]], f"{c['name']} forgotten")

    def disarm(self):
        if self.armed_timer:
            GLib.source_remove(self.armed_timer)
            self.armed_timer = 0
        self.armed = None
        btn = self.form.get("forget")
        if btn is not None:
            btn.remove_css_class("armed")
        return False

    def save(self):
        """The settings form: nmcli connection modify, then reapply on the device if it's up."""
        item = self.current()
        c = item and item.get("conn")
        if not c:
            return
        f = self.form
        name = f["name"].get_text().strip() or c["name"]
        args = ["connection.id", name, "connection.autoconnect", "yes" if f["auto"].get_active() else "no"]
        if f["method"] == "manual":
            addr, gw = f["address"].get_text().strip(), f["gateway"].get_text().strip()
            try:
                if "/" not in addr:
                    raise ValueError
                ipaddress.ip_interface(addr)
                if gw:
                    ipaddress.ip_address(gw)
            except ValueError:
                self.say("A fixed address needs its prefix, as 192.168.1.50/24 (and the gateway an address)", "bad", 8)
                return
            args += ["ipv4.method", "manual", "ipv4.addresses", addr, "ipv4.gateway", gw]
        else:
            args += ["ipv4.method", "auto", "ipv4.addresses", "", "ipv4.gateway", ""]
        dns = [d for d in re.split(r"[\s,;]+", f["dns"].get_text()) if d]
        try:
            for d in dns:
                ipaddress.ip_address(d)
        except ValueError:
            self.say(f"Not a DNS server's address: {d}", "bad", 8)
            return
        # servers typed here replace the network's own (DHCP's would be asked first otherwise)
        args += ["ipv4.dns", ",".join(dns), "ipv4.ignore-auto-dns", "yes" if dns else "no"]
        psk = f["password"].get_text() if "password" in f else ""
        if psk and len(psk) < 8:
            self.say("A Wi-Fi password has 8 characters at least", "bad")
            return
        if psk:
            try:
                self.set_psk(c["uuid"], psk)
            except GLib.Error as e:
                self.say(f"{c['name']}: {friendly(e.message)}", "bad", 8)
                return
            f["password"].set_text("")
        dev = c.get("dev") if c.get("state") == "activated" else None

        def reapplied():
            ok, _ = nmcli("device", "reapply", dev) if dev else (True, "")
            GLib.idle_add(saved, ok)

        def saved(ok):
            self.say(f"{name} saved" + ("" if ok else ": it takes effect when it next connects"))
            self.detail_for, self.info_uuid = None, None   # the form again, as saved
            self.reload()
            return False
        self.run_nmcli(item, "Saving…", ["connection", "modify", c["uuid"], *args], "",
                       then=lambda: threading.Thread(target=reapplied, daemon=True).start())

    def set_hostname(self):
        name = self.form["host"].get_text().strip() if "host" in self.form else ""
        if not re.fullmatch(r"[A-Za-z0-9]([A-Za-z0-9-]{0,61}[A-Za-z0-9])?", name):
            self.say("Letters, digits and '-' only (not at either end), 63 at most", "bad", 8)
            return
        if name == self.state["host"]:
            return
        item = self.current()
        self.busy[item["key"]] = "Saving…"
        self.update()

        def work():
            # hostnamectl asks polkit, which shows the password prompt (polkitgui)
            p = subprocess.run(["hostnamectl", "set-hostname", name], capture_output=True, text=True)
            GLib.idle_add(done, p.returncode == 0, p.stderr.strip())

        def done(ok, err):
            self.busy.pop(item["key"], None)
            self.say(f"This PC is now {name}" if ok else friendly(err or "not changed"), "ok" if ok else "bad", 8)
            self.reload()
            return False
        threading.Thread(target=work, daemon=True).start()

    def set_wifi(self, on):
        def work():
            ok, out = nmcli("radio", "wifi", "on" if on else "off")
            if not ok:
                GLib.idle_add(self.say, friendly(out), "bad")
            elif on:
                GLib.timeout_add(1500, lambda: self.scan() and False)
        threading.Thread(target=work, daemon=True).start()

    # ---- drawing --------------------------------------------------------------------------------
    def header_extra(self):
        self.wifi_switch = switch(False, self.set_wifi)
        self.wifi_switch.set_focusable(False)   # Enter belongs to the list
        self.wifi_switch.set_valign(Gtk.Align.CENTER)
        self.wifi_switch.set_tooltip_text("Wi-Fi on / off (w)")
        return [label("Wi-Fi", "dim"), self.wifi_switch]

    def build(self):
        self.list = nav_list() if MODERN else Gtk.ListBox(selection_mode=Gtk.SelectionMode.SINGLE)
        self.list.set_activate_on_single_click(False)
        self.list.connect("row-selected", lambda _l, row: row and getattr(row, "key", None) and self.select(row.key))
        self.list.connect("row-activated", lambda _l, row: getattr(row, "key", None) and self.act())
        self.list.set_margin_top(4)
        side = box(True, 0, scrolled(self.list), classes=() if MODERN else ("side",))
        self.detail = box(True, 0, classes=("stage-page",) if MODERN else ())
        if not MODERN:
            side.set_size_request(340, -1)
            for edge in ("start", "end"):
                getattr(self.list, f"set_margin_{edge}")(10)
            for edge in ("start", "end", "top", "bottom"):
                getattr(self.detail, f"set_margin_{edge}")(20)
        frame = None
        page = scrolled(self.detail)
        page.set_hexpand(True)

        if MODERN:
            frame = Frame(side, page, self.list, width=300)
        self.bus.signal_subscribe(NM, None, None, None, None, Gio.DBusSignalFlags.NONE, self.changed)
        self.state = read_state(self.ssids)   # the first frame complete, not an empty list
        self.update()
        if self.loading:   # the chosen one's settings are on their way (paint_detail)
            self.wait_for("detail")
        self.scan()
        return frame or box(False, 0, side, page)

    def update(self):
        s = self.state
        if hasattr(self, "wifi_switch"):
            self.wifi_switch.quiet = True
            self.wifi_switch.set_active(s["wifi_on"])
            self.wifi_switch.set_sensitive(s["wifi_hw"])
            self.wifi_switch.quiet = False
        up = [c["name"] for c in s["conns"] if c.get("state") == "activated"]
        self.set_subtitle(f"{s['host']} · " + (f"{len(up)} connected" if up else "not connected"))

        wifi, saved = self.build_items()
        self.items = wifi + ([{"key": "hidden", "kind": "hidden"}] if s["wifi_hw"] and s["wifi_on"] else []) + saved
        self.items.append({"key": "host", "kind": "host"})
        # which rows, not the Wi-Fi's order: signal strengths change with every scan, and each change rebuilt
        # the list (the order is renewed with it)
        shape = (s["wifi_hw"], s["wifi_on"],
                 frozenset((i["key"], bool(i["conn"]), (i["conn"] or {}).get("state")) for i in wifi),
                 tuple(i["key"] for i in self.items[len(wifi):]))
        if shape != self.shape:
            self.shape = shape
            self.rebuild(wifi, saved)
        for item in self.items:
            self.fill_row(item)
        self.paint_detail()

    def rebuild(self, wifi, saved):
        win = self.host and self.host.win
        focus = win.get_focus() if win else None
        had_focus = focus is None or focus.is_ancestor(self.list)   # the list had the keys: it keeps them
        clear(self.list)
        self.rows = {}
        self.heads = {}

        def heading(key, text):
            row = Gtk.ListBoxRow(selectable=False, activatable=False, css_classes=["cx-plain"])
            head = rule_heading(text, " ", spaced=True)
            self.heads[key] = head.get_last_child()   # the dim text at its end
            row.set_child(head)
            self.list.append(row)

        def note(text):
            row = Gtk.ListBoxRow(selectable=False, activatable=False, css_classes=["cx-plain"])
            row.set_child(label(text, "cx-empty", wrap=True))
            self.list.append(row)

        s = self.state
        if s["wifi_hw"]:
            heading("wifi", "Wi-Fi")
            if not s["wifi_on"]:
                note("Wi-Fi is off. The switch above or w turns it on.")
            elif not wifi:
                note("No networks found yet.")
        for item in self.items:
            if item["key"] == "host":
                heading("host", "This PC")
            elif item is (saved[0] if saved else None):
                heading("saved", "Saved")
            self.add_row(item)
        self.paint_headings()
        if not self.current():
            self.reselect()
        else:
            self.list.select_row(self.rows[self.sel]["row"])
        if had_focus and self.sel in self.rows:
            row = self.rows[self.sel]["row"]
            GLib.idle_add(lambda: self.typing() or row.grab_focus() and False)

    def reselect(self):
        """The selection went (a network out of range, a connection forgotten): the same connection if it's
        still listed under its other key, else the first row."""
        uuid = self.detail_for and self.detail_for[1]
        item = (next((i for i in self.items if uuid and self.item_uuid(i) == uuid), None)
                or (self.items[0] if self.items else None))
        if item:
            self.list.select_row(self.rows[item["key"]]["row"])   # select() follows

    def paint_headings(self):
        heads = getattr(self, "heads", {})
        if "wifi" in heads:
            n = len(self.state["aps"])
            heads["wifi"].set_text(("scanning…" if self.scanning else "r to scan") if self.state["wifi_on"] else "off")
            if self.state["wifi_on"] and n and not self.scanning:
                heads["wifi"].set_text(f"{n} in range · r to scan")
        if "saved" in heads:
            heads["saved"].set_text(str(sum(1 for i in self.items if i["kind"] == "conn")))
        if "host" in heads:
            heads["host"].set_text("")

    def add_row(self, item):
        icon = Gtk.Box()   # its glyph: fill_row
        name = label("", "bold", ellipsize=True)
        detail = label("", "dim", xalign=1.0)
        row = Gtk.ListBoxRow()
        row.key = item["key"]
        row.set_child(box(False, 10, icon, name, detail, classes=("cx-row",)))
        self.list.append(row)
        self.rows[item["key"]] = {"row": row, "icon": icon, "name": name, "detail": detail}

    def row_text(self, item):
        """(icon, name, what's at the right, its colour class)."""
        k, c = item["kind"], item.get("conn")
        st = (c or {}).get("state")
        busy = self.busy.get(item["key"])
        if k == "host":
            return ICON_PC, self.state["host"], "hostname", ""
        if k == "hidden":
            return ICON_HIDDEN, "Hidden network", "join by name", ""
        if k == "wifi":
            ap = item["ap"]
            locked = bool(ap["security"].replace("--", "").strip())
            glyph = chr(ord(STRENGTH[min(ap["signal"] // 25, 3)]) + (2 if locked else 0))
            right = busy or ("connected" if st == "activated" else "connecting…" if st == "activating"
                             else f"saved · {ap['signal']}%" if c else f"{ap['signal']}%")
            return glyph, ap["ssid"], right, "amber" if busy or st == "activating" else "green" if st == "activated" else ""
        icon = ICONS.get(c["type"], ICON_OTHER)
        right = busy or ("connected" if st == "activated" else "connecting…" if st == "activating"
                         else "out of range" if c["type"] == WIFI else "not connected")
        return icon, c["name"], right, "amber" if busy or st == "activating" else "green" if st == "activated" else ""

    def fill_row(self, item):
        w = self.rows.get(item["key"])
        if not w:
            return
        icon, name, right, cls = self.row_text(item)
        show_icon(w["icon"], icon, "cx-icon")
        w["name"].set_text(name)
        w["detail"].set_text(right)
        for c in ("green", "amber"):
            w["detail"].remove_css_class(c)
        if cls:
            w["detail"].add_css_class(cls)

    def select(self, key):
        if key != self.sel:
            self.sel = key
            self.disarm()
            self.info, self.info_uuid = {}, None
            self.paint_detail()

    def paint_detail(self):
        """The pane at the right: built again when another row (or another connection under it) is chosen,
        or its settings are read; otherwise only its words change, so what's being typed stays."""
        item = self.current()
        if not item:
            clear(self.detail)
            self.detail_for = None
            return
        uuid = self.item_uuid(item)
        ready = not uuid or (self.info_uuid == uuid and bool(self.info))
        if uuid and self.info_uuid != uuid:
            self.reload()   # its settings and addresses (once: a reload sets info_uuid, read or not)
        want = (item["key"], uuid, ready)
        if want != self.detail_for:
            self.detail_for = want
            self.build_detail(item, ready)
        self.fill_detail(item)

    def build_detail(self, item, ready):
        clear(self.detail)
        self.form = {}
        k, c = item["kind"], item.get("conn")
        eyebrow = label({"wifi": "Wi-Fi network", "hidden": "Wi-Fi", "host": "This PC"}.get(k) or
                        KINDS.get(c["type"], c["type"]), "section", "flush")
        eyebrow.set_margin_bottom(2)
        self.form["title"] = label("", "heading", ellipsize=True)
        self.form["status"] = label("", "dim", wrap=True)
        self.form["status"].set_margin_top(2)
        words = box(True, 0, eyebrow, self.form["title"], self.form["status"])
        words.set_hexpand(True)
        head = box(False, 8, words, classes=("bare",))   # not on a card (uikit.carded)
        head.set_margin_bottom(0 if MODERN else 8)
        self.detail.append(head)

        if k in ("host", "hidden"):
            self.build_host() if k == "host" else self.build_hidden()
            carded(self.detail)
            return

        main = button("Connect", lambda: self.act(), tooltip="Enter")
        self.form["main"] = main
        if k == "wifi" and not c:   # a new network: its password, if it has one, before Connect
            mgmt, why = key_mgmt(item["ap"]["security"])
            if mgmt in ("wpa-psk", "sae"):
                pw = self.password_entry("Password")
                pw.connect("activate", lambda *_: self.act())
                self.form["password"] = pw
                self.detail.append(setting_row("Password", "Saved with the network once it connects", pw))
            self.form["blocked"] = bool(why)
        if c:   # a saved one's actions beside its name: its settings have the height
            forget = button("Forget", lambda: self.forget(), "flat", "danger", tooltip="Delete this connection (f)")
            self.form["forget"] = forget
            for b in (forget, main):
                b.set_valign(Gtk.Align.CENTER)
                head.append(b)
        else:
            acts = box(False, 8, main, classes=("bare",))
            acts.set_margin_top(14)
            self.detail.append(acts)
        self.form["addresses"] = box(True, 0, classes=("bare",))
        self.detail.append(self.form["addresses"])
        if c and ready:
            self.build_settings(c)
        carded(self.detail)

    def password_entry(self, hint):
        pw = Gtk.PasswordEntry(show_peek_icon=True, placeholder_text=hint)
        pw.set_size_request(260, -1)
        return pw

    def build_settings(self, c):
        """Name, connect automatically, IPv4, DNS, the Wi-Fi password; Save."""
        d, f = self.info, self.form
        save = f["save"] = button("Save", self.save, "small", tooltip="Enter in a field")
        f["changed"] = False

        def changed(*_):   # something to save: until then the button waits
            f["changed"] = True
            save.set_sensitive(True)
            save.add_css_class("primary")
        head = rule_heading("Settings", spaced=True)
        head.append(save)   # beside the heading: under the form it was below the window's edge
        self.detail.append(head)
        f["name"] = Gtk.Entry(text=d.get("connection.id", c["name"]))
        f["name"].set_size_request(260, -1)
        self.detail.append(setting_row("Name", "", f["name"]))
        f["auto"] = switch(d.get("connection.autoconnect") == "yes", changed)
        self.detail.append(setting_row("Connect automatically", "Whenever it's in range or plugged in", f["auto"]))
        f["method"] = "manual" if d.get("ipv4.method") == "manual" else "auto"

        def method(m):
            if m != f["method"]:
                changed()
            f["method"] = m
            fixed.set_visible(m == "manual")
        self.detail.append(setting_row("IP address", "Automatic: the router gives one",
                                       dropdown([("auto", "Automatic"), ("manual", "Fixed address")], f["method"], method)))
        f["address"] = Gtk.Entry(text=d.get("ipv4.addresses", ""), placeholder_text="192.168.1.50/24")
        f["gateway"] = Gtk.Entry(text=d.get("ipv4.gateway", "").replace("--", ""), placeholder_text="192.168.1.1")
        for e in (f["address"], f["gateway"]):
            e.set_size_request(260, -1)
        fixed = box(True, 0, setting_row("Address", "With its prefix: /24 is 255.255.255.0", f["address"]),
                    setting_row("Gateway", "The router", f["gateway"]))
        fixed.set_visible(f["method"] == "manual")
        self.detail.append(fixed)
        f["dns"] = Gtk.Entry(text=d.get("ipv4.dns", "").replace("--", ""), placeholder_text="The router's")
        f["dns"].set_size_request(260, -1)
        self.detail.append(setting_row("DNS", "Servers, separated by commas", f["dns"]))
        if c["type"] == WIFI and d.get("802-11-wireless-security.key-mgmt") in ("wpa-psk", "sae"):
            f["password"] = self.password_entry("Unchanged")
            f["password"].connect("activate", lambda *_: self.save())
            self.detail.append(setting_row("Password", "Type a new one to change it", f["password"]))
        for e in (f["name"], f["address"], f["gateway"], f["dns"]):
            e.connect("activate", lambda *_: self.save())
        for e in (f["name"], f["address"], f["gateway"], f["dns"], *([f["password"]] if "password" in f else [])):
            e.connect("changed", changed)

    def build_hidden(self):
        f = self.form
        f["ssid"] = Gtk.Entry(placeholder_text="Its exact name")
        f["ssid"].set_size_request(260, -1)
        f["security"] = "wpa-psk"
        f["password"] = self.password_entry("Password")

        def security(v):
            f["security"] = v
            f["password_row"].set_visible(bool(v))
        f["password_row"] = setting_row("Password", "", f["password"])
        for w in (setting_row("Name", "As the router has it, capitals too", f["ssid"]),
                  setting_row("Security", "", dropdown([("wpa-psk", "WPA / WPA2 Personal"), ("sae", "WPA3 Personal"),
                                                        (None, "None (open)")], "wpa-psk", security)),
                  f["password_row"]):
            self.detail.append(w)
        for e in (f["ssid"], f["password"]):
            e.connect("activate", lambda *_: self.act())
        f["main"] = button("Connect", lambda: self.act(), "primary")
        acts = box(False, 8, f["main"], classes=("bare",))
        acts.set_margin_top(14)
        self.detail.append(acts)

    def build_host(self):
        f = self.form
        f["host"] = Gtk.Entry(text=self.state["host"])
        f["host"].set_size_request(260, -1)
        f["host"].connect("activate", lambda *_: self.act())
        self.detail.append(setting_row("Name on the network",
                                       "What the router and other devices call it. Asks for your password",
                                       f["host"]))
        f["main"] = button("Rename", lambda: self.act(), "primary")
        acts = box(False, 8, f["main"], classes=("bare",))
        acts.set_margin_top(14)
        self.detail.append(acts)

    def fill_detail(self, item):
        f = self.form
        k, c = item["kind"], item.get("conn")
        busy = self.busy.get(item["key"])
        st = (c or {}).get("state")
        f["title"].set_text(self.item_name(item) if k != "host" else self.state["host"])
        if k == "host":
            status = "" if MODERN else "The hostname"
        elif k == "hidden":
            status = "One that doesn't show its name: type it to join"
        else:
            bits = []
            if busy:
                bits.append(busy)
            elif st == "activated":
                bits.append("Connected")
            elif st == "activating":
                bits.append("Connecting…")
            elif c:
                bits.append("Saved, not connected" if k == "wifi" or c["type"] != WIFI else "Saved, out of range")
            else:
                bits.append("New network")
            if k == "wifi":
                ap = item["ap"]
                mgmt, why = key_mgmt(ap["security"])
                band = "5 GHz" if ap["freq"].startswith("5") else "6 GHz" if ap["freq"].startswith("6") else "2.4 GHz"
                bits += [f"{ap['signal']}% signal", band, ap["security"].replace("--", "").strip() or "no password"]
                if why and not c:
                    bits.append(why)
            status = " · ".join(bits)
        about = MODERN and k == "hidden"   # not a state: the title's tooltip
        f["title"].set_tooltip_text(status if about else None)
        f["status"].set_text("" if about else status)
        f["status"].set_visible(bool(f["status"].get_text()))
        for cls in ("green", "amber", "dim"):
            f["status"].remove_css_class(cls)
        f["status"].add_css_class("amber" if busy or st == "activating" else "green" if st == "activated" else "dim")

        main = f.get("main")
        if main is not None:
            if c:
                main.set_label("Disconnect" if st in ("activated", "activating") else "Connect")
            (main.remove_css_class if st in ("activated", "activating") else main.add_css_class)("primary")
            main.set_sensitive(not busy and not f.get("blocked"))
        if f.get("save") is not None:
            f["save"].set_sensitive(not busy and f["changed"])
        if f.get("forget") is not None:
            f["forget"].set_sensitive(not busy)
        if "addresses" in f:
            self.fill_addresses(c)

    def fill_addresses(self, c):
        """While it's up: the addresses it has now (its settings may say "automatic")."""
        out = self.form["addresses"]
        d = self.info if c and c.get("state") == "activated" and self.info_uuid == c["uuid"] else {}
        kv = [(n, d.get(k, "")) for n, k in (("IP", "IP4.ADDRESS"), ("Router", "IP4.GATEWAY"), ("DNS", "IP4.DNS"),
                                             ("Device", "GENERAL.DEVICES"))]
        kv = [(n, v) for n, v in kv if v]
        if kv == getattr(out, "shown", None):
            return
        out.shown = kv
        clear(out)
        if not kv:
            return
        out.append(rule_heading("Addresses", spaced=True))
        grid = Gtk.Grid(column_spacing=16, row_spacing=6)
        for i, (n, v) in enumerate(kv):   # two beside each other: half the height
            key = label(n, "dim")
            key.set_size_request(64, -1)
            grid.attach(key, i % 2 * 2, i // 2, 1, 1)
            value = label(v, ellipsize=True)
            value.set_selectable(True)
            grid.attach(value, i % 2 * 2 + 1, i // 2, 1, 1)
        out.append(box(False, 0, grid, classes=("setting",)) if MODERN else grid)
        carded(out)

    def key(self, keyval, state):
        if self.typing():
            return False
        item = self.current()
        if keyval in (Gdk.KEY_Return, Gdk.KEY_KP_Enter) and item:
            self.act(item)
        elif keyval in (Gdk.KEY_f, Gdk.KEY_Delete) and item and item.get("conn"):
            self.forget(item)
        elif keyval == Gdk.KEY_r:
            self.scan()
        elif keyval == Gdk.KEY_w and self.state["wifi_hw"]:
            self.set_wifi(not self.state["wifi_on"])
        else:
            if keyval not in (Gdk.KEY_Up, Gdk.KEY_Down) and self.armed:   # any other key disarms Forget
                self.disarm()
            return False
        return True


def make():
    return Connections()


def main():
    run(make(), "panels.connections", (900, 690))


if __name__ == "__main__":
    main()
