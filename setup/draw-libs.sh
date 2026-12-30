#!/usr/bin/env bash
# draw-libs.sh — what the agentmux app draws diagrams and web UI with (local/lib/panels/agentdraw.py, drawgui.py): the libraries'
# browser builds, from npm at pinned versions, checked against draw-libs.sha256, in ~/.local/share/agentmux-draw (~20 MB).
# Only these files: npm install would bring 170 packages. Nothing in them is run here. Run by setup-dev.sh; safe to run again.
#   draw-libs.sh --sums    after changing a version: write draw-libs.sha256 anew
set -euo pipefail
here="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
dir="${DRAW_LIBS:-$HOME/.local/share/agentmux-draw}"
sums="$here/draw-libs.sha256"
# package@version   file in it → our name (a folder "x/" where a library looks for its own files beside it)
libs="
pele@1.8.0                     dist/pele.global.js              pele.js
mermaid@13.0.0                 dist/mermaid.min.js              mermaid.js
@viz-js/viz@3.32.0             dist/viz-global.js               viz.js
@d2lang/d2@0.5.1           dist/browser/index.js            d2.js
@plantuml/core@1.2026.10       plantuml.js                      plantuml/plantuml.js
@plantuml/core@1.2026.10       viz-global.js                    plantuml/viz-global.js
@plantuml/core@1.2026.10       themes.js                        plantuml/themes.js
@plantuml/core@1.2026.10       emoji.js                         plantuml/emoji.js
@plantuml/core@1.2026.10       openiconic.js                    plantuml/openiconic.js
vega@6.4.6                     build/vega.min.js                vega.js
vega-lite@6.5.0                build/vega-lite.min.js           vega-lite.js
vega-embed@8.0.2               build/vega-embed.min.js          vega-embed.js
react@18.3.1                   umd/react.production.min.js      react.js
react-dom@18.3.1               umd/react-dom.production.min.js  react-dom.js
@babel/standalone@8.1.9        babel.min.js                     babel.js
@tailwindcss/browser@4.3.5     dist/index.global.js             tailwind.js
"
if [[ "${1:-}" != --sums ]] && (cd "$dir" 2>/dev/null && sha256sum --quiet -c "$sums" >/dev/null 2>&1); then
  echo "ok       drawing libraries"; exit
fi
tmp="$(mktemp -d)"; trap 'rm -rf "$tmp"' EXIT
mkdir -p "$tmp/new"
while read -r pkg file name; do
  [[ -n "$pkg" ]] || continue
  at="$tmp/$(tr '/@' '__' <<<"$pkg")"
  if [[ ! -d "$at" ]]; then
    mkdir -p "$at"
    tar xzf "$tmp/$(cd "$tmp" && npm pack --silent --ignore-scripts "$pkg")" -C "$at" --strip-components=1
  fi
  mkdir -p "$(dirname "$tmp/new/$name")"
  cp "$at/$file" "$tmp/new/$name"
done <<<"$libs"
if [[ "${1:-}" == --sums ]]; then
  (cd "$tmp/new" && find . -type f | sort | xargs sha256sum) >"$sums"
fi
(cd "$tmp/new" && sha256sum --quiet -c "$sums") || { echo "FAILED   drawing libraries: not the files expected"; exit 1; }
mkdir -p "$dir"
cp -r "$tmp/new/." "$dir/"
echo "installed drawing libraries"
