#!/usr/bin/env python3
# lucide.py — add icons to the Modern style: lucide.py <name>… (names: https://lucide.dev/icons)
# Each goes to config/themes/styles/modern/icons/<name>-symbolic.svg from the npm package below, marked for GTK:
# a symbolic icon's shapes are filled unless they say "foreground-stroke transparent-fill" (a gear was a blob).
# Then say which Nerd Font glyph it stands for in icons.json: panels keep naming icons by their glyph.
import io, os, re, sys, tarfile, urllib.request

VERSION = "1.96.0"
URL = f"https://registry.npmjs.org/lucide-static/-/lucide-static-{VERSION}.tgz"
OUT = os.path.join(os.path.dirname(os.path.realpath(__file__)), "..", "..", "..", "config/themes/styles/modern/icons")


def main(names):
    if not names:
        sys.exit("usage: lucide.py <name>…")
    with urllib.request.urlopen(URL, timeout=60) as r:
        tar = tarfile.open(fileobj=io.BytesIO(r.read()))
    os.makedirs(OUT, exist_ok=True)

    def read(path):
        return tar.extractfile(f"package/{path}").read().decode()
    with open(os.path.join(OUT, "LICENSE"), "w") as f:
        f.write(read("LICENSE"))
    for name in names:
        try:
            svg = read(f"icons/{name}.svg")
        except KeyError:
            print(f"lucide.py: no icon '{name}'", file=sys.stderr)
            continue
        shapes = re.sub(r"<(path|circle|rect|line|polyline|polygon|ellipse)\b", r'<\1 class="foreground-stroke transparent-fill"', svg)
        with open(os.path.join(OUT, f"{name}-symbolic.svg"), "w") as f:
            f.write(shapes)


if __name__ == "__main__":
    main(sys.argv[1:])
