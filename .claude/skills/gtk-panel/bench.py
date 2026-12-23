#!/usr/bin/env python3
# bench.py — is a style as fast as Terminal? Opens a panel in real windows (they take the screen and the keyboard for
# about a minute: ask the user first), both styles in turn, and compares with the limits in SKILL.md.
#
#   bench.py [module] [--style modern] [--opens 20]
#
#   opening     from starting the process to its first frame drawn, a cold start (median; the warm spare is faster)
#   idle        frames drawn in 3 s with nothing happening
#   scrolling   3 s of its longest scrolling area moving: the time spent making each frame (95th percentile),
#               and the share of screen refreshes missed
#   memory      private memory once open (median of the openings) and after the scrolling, each after a collection:
#               taken once and without one, it was off by 60 MB
import argparse, json, os, statistics, subprocess, sys, time

REPO = os.path.realpath(os.path.join(os.path.dirname(os.path.realpath(__file__)), "..", "..", ".."))


def inside(module, measure):
    """One panel: prints its numbers as JSON and closes."""
    started = float(os.environ["BENCH_T0"])
    sys.path.insert(0, os.path.join(REPO, "local", "lib", "panels"))
    import importlib
    import gtkkit
    from gtkkit import GLib, Gtk
    view = importlib.import_module(module).make()
    out, begun, work = {}, [0.0], []

    def scrollers(w):
        found = [w] if isinstance(w, Gtk.ScrolledWindow) and w.get_mapped() else []
        c = w.get_first_child()
        while c:
            found += scrollers(c)
            c = c.get_next_sibling()
        return found

    def end():
        gtkkit.collect()
        rollup = open("/proc/self/smaps_rollup").read()
        out["mb"] = sum(int(l.split()[1]) for l in rollup.splitlines() if l.startswith("Private_")) / 1024
        print("BENCH" + json.dumps(out), flush=True)
        view.host.quit()
        return False

    def before(_c):
        begun[0] = time.monotonic()

    def after(clock):
        now = time.monotonic()
        if "open" not in out:
            out["open"] = (now - started) * 1000
            if measure:
                GLib.timeout_add(1500, idle, clock)
            else:
                GLib.timeout_add(150, end)
        work.append((now - begun[0]) * 1000)

    def idle(clock):
        work.clear()
        GLib.timeout_add(3000, idle_done, clock)
        return False

    def idle_done(clock):
        out["idle"] = len(work)
        areas = [a.get_vadjustment() for a in scrollers(view.host.win)]
        adj = max(areas, key=lambda a: a.get_upper() - a.get_page_size(), default=None)
        room = adj.get_upper() - adj.get_page_size() if adj else 0
        if room <= 0:
            return end()
        work.clear()
        t0 = time.monotonic()
        shown = clock.get_frame_counter()

        def move(_w, _clock):
            t = time.monotonic() - t0
            adj.set_value(room * abs((t * .7) % 2 - 1))   # to and fro
            if t < 3:
                return True
            refresh = clock.get_refresh_info(0)[0] or 16667
            out["frame"] = statistics.quantiles(work, n=20)[18]
            out["missed"] = max(0.0, 1 - (clock.get_frame_counter() - shown) / (t * 1e6 / refresh)) * 100
            GLib.idle_add(end)
            return False
        view.host.win.add_tick_callback(move)
        return False

    build = gtkkit.ViewHost.build_window

    def build_window(self, *args):
        win = build(self, *args)

        def mapped(_w):
            clock = win.get_frame_clock()
            clock.connect("before-paint", before)
            clock.connect("after-paint", after)
        win.connect("map", mapped)
        return win
    gtkkit.ViewHost.build_window = build_window
    gtkkit.run(view, f"panels.bench{os.getpid()}", (1000, 680))


def once(module, style, measure=False):
    env = dict(os.environ, DOTFILES_STYLE=style, BENCH_T0=repr(time.monotonic()))
    r = subprocess.run([sys.executable, os.path.realpath(__file__), module, "--inside"] + (["--measure"] if measure else []),
                       env=env, capture_output=True, text=True, timeout=30)
    line = next((l for l in r.stdout.splitlines() if l.startswith("BENCH")), None)
    if not line:
        sys.exit(f"bench.py: {module} in {style} gave no numbers:\n{r.stderr[-1500:]}")
    return json.loads(line[5:])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("module", nargs="?", default="gallerygui")
    ap.add_argument("--style", default="modern")
    ap.add_argument("--opens", type=int, default=15)
    ap.add_argument("--inside", action="store_true")
    ap.add_argument("--measure", action="store_true")
    a = ap.parse_args()
    if a.inside:
        return inside(a.module, a.measure)
    pair = ("terminal", a.style)
    for s in pair:   # not counted: the files come into the disk cache
        once(a.module, s)
    opens = {s: [] for s in pair}
    for _ in range(a.opens):   # in turn, so whatever else the PC does falls on both
        for s in pair:
            opens[s].append(once(a.module, s))
    runs = {s: [] for s in pair}
    for _ in range(3):
        for s in pair:
            runs[s].append(once(a.module, s, True))
    full = {s: {k: statistics.median(r[k] for r in runs[s]) for k in runs[s][0]} for s in pair}
    base, new = (dict(full[s], scrolled=full[s]["mb"], **{k: statistics.median(o[k] for o in opens[s]) for k in ("open", "mb")}) for s in pair)
    rows = [("opening, ms", "open", new["open"] <= base["open"] * 1.10, "at most 10 % more"),
            ("idle frames in 3 s", "idle", new["idle"] <= base["idle"], "no more"),
            ("frame while scrolling, ms", "frame", new.get("frame", 0) < 16.7, "under 16.7"),
            ("refreshes missed, %", "missed", new.get("missed", 0) <= base.get("missed", 0) + 5, "at most 5 points more"),
            ("memory, MB", "mb", new["mb"] <= base["mb"] + 5, "at most 5 more"),
            ("memory after scrolling, MB", "scrolled", new["scrolled"] <= base["scrolled"] + 5, "at most 5 more")]
    print(f"{a.module:28}{'terminal':>10}{a.style:>10}   limit")
    for name, key, ok, limit in rows:
        if key in base and key in new:
            print(f"{name:28}{base[key]:10.1f}{new[key]:10.1f}   {'ok  ' if ok else 'OVER'} ({limit})")
    sys.exit(0 if all(r[2] for r in rows) else 1)


if __name__ == "__main__":
    main()
