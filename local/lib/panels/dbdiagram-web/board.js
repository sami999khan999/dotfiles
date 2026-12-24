import { HEAD, ROW } from './model.js'
import { BLOCK, curve, DOTS, PLAIN, trace } from './paint.js'

/**
 * From DevFlow's databases diagram (src/features/databases/diagram/board.ts), without its editing.
 *
 * The diagram on one canvas, the way a map works, so it keeps 60 frames a second however big the schema is. Nothing is
 * painted on the page's thread: a worker paints square tiles of the diagram, each frame only puts the ones in view in
 * place, and once it is still the worker paints exactly what is on screen, sharp.
 *
 * Nothing may flicker: what is on screen stays until all of what replaces it is there. The tiles of another zoom, which
 * may show more or less of each table, come in together and fade in; a change is seen when its sharp picture is painted.
 */


/** The tiles of one zoom that are in view, there or not, and how large each is on screen. */

const MIN = 0.02, MAX = 2.5, TILE = 512
/** Tiles kept, 1 MB each, and asked for at once: few, so what is asked is what is on screen now. */
const KEEP = 110, ASKED = 3, FADE = 220
/** Tiles come in zooms a factor √2 apart: never enlarged, and never much too big. */
const scaleOf = (level) => 2 ** (level / 2)
/** The zoom whose tiles are shown at `s` pixels to one of the diagram's. */
const levelOf = (s) => Math.ceil(Math.log2(s) * 2 - 0.01)
/** Zooms at which a table is drawn alike need no fade between them; in between, each shows a little more or less than the next. */
const lookOf = (level) => { const s = scaleOf(level); return s < BLOCK ? -99 : s > 1 ? 99 : level }
const clamp = (v, a, b) => Math.min(b, Math.max(a, v))

export class Board {
  view = { x: 0, y: 0, k: 1 }
  ctx
  worker = new Worker(new URL('./worker.js', import.meta.url), { type: 'module' })
  model = { cards: [], ties: [], index: new Map(), near: [] }
  xs = new Float64Array(0)
  ys = new Float64Array(0)
  active = -1
  hover = -1
  /** The table being dragged. It is drawn over the tiles, which are painted without it. */
  held = -1
  heldImage = null
  /** The one just let go of, until the tiles have it. */
  landing = null
  colors
  w = 0
  h = 0
  dpr = 1
  raf = 0
  resting = 0
  /** Goes up when what the tiles show changes. An older tile is still shown until its new one is there. */
  version = 0
  /** The version the worker has. */
  told = 0
  tiles = new Map()
  asked = new Set()
  whole = null
  still = null
  /** The picture last asked for, so the same isn't painted twice. */
  stillAsked = ''
  /** Tiles from before this version show another diagram. */
  since = 0
  /** Another diagram was given: the last picture stays on the canvas until this one's is painted. */
  waiting = false
  /** The zoom whose tiles are shown, and the one they fade in over. */
  shown = null
  fading = null
  calls = new Map()
  count = 0
  flight = null
  box = { x: 0, y: 0, w: 1, h: 1 }
  mapImage = null

  constructor(canvas, map, hooks) {
    this.canvas = canvas; this.map = map; this.hooks = hooks
    this.ctx = canvas.getContext('2d', { alpha: false })
    this.worker.onmessage = ({ data }) => { const done = this.calls.get(data.id); this.calls.delete(data.id); done?.(data) }
    this.theme()
    const size = new ResizeObserver(() => this.resize())
    size.observe(canvas)
    this.listen()
    this.resize()
  }
  ask(ask) {
    return new Promise ((done, fail) => { const id = ++this.count; this.calls.set(id, a => (a.error ? fail(new Error(a.error)) : done(a))); this.worker.postMessage({ ...ask, id }) })
  }
  arrange(model) { return this.ask({ type: 'arrange', model }).then(a => a.places) }

  /* ── What it shows ── */

  show(model, places) {
    const active = this.model.cards[this.active]?.id
    this.model = model
    this.xs = Float64Array.from(model.cards, c => places[c.id]?.[0] ?? 0)
    this.ys = Float64Array.from(model.cards, c => places[c.id]?.[1] ?? 0)
    this.active = active === undefined ? -1 : model.index.get(active) ?? -1
    this.hover = this.held = -1
    this.landing = null
    this.waiting = true
    this.shown = this.fading = null
    for (const t of this.tiles.values()) t.image.close()
    this.tiles.clear()
    this.whole?.image.close()
    this.whole = null
    this.since = this.version + 1
    this.bounds()
    this.changed()
  }
  activate(id) { const i = id === null ? -1 : this.model.index.get(id) ?? -1; if (i !== this.active) { this.active = i; this.changed() } }
  /** What is drawn is no longer right. The worker hears of it once, however much changes together. */
  changed() {
    if (this.version++ === this.told) queueMicrotask(() => this.tell())
  }
  tell() {
    this.told = this.version
    this.worker.postMessage({ type: 'scene', scene: { model: this.model, xs: this.xs, ys: this.ys, colors: this.colors, active: this.active, held: this.held } })
    if (!this.model.cards.length) {
      // Nothing to paint, and nothing of what was there may stay.
      this.waiting = false
      this.still?.image.close()
      this.whole?.image.close()
      this.still = this.whole = null
      this.since = this.version
      this.stillAsked = ''
      this.hooks.ready()
    }
    // Another diagram is not flown to. What is on screen is painted first, then the small picture of all of it.
    if (this.waiting && this.flight) { this.view = this.flight.to; this.flight = null }
    void this.sharpen()
    const { box: b, version } = this, s = Math.min(1, 1600 / Math.max(b.w, b.h))
    if (this.model.cards.length) void this.ask({ type: 'piece', x: b.x - 20 / s, y: b.y - 20 / s, s, w: Math.ceil(b.w * s) + 40, h: Math.ceil(b.h * s) + 40 }).then(({ image }) => {
      if (!image) return
      if (version !== this.version) return image.close()
      this.whole?.image.close()
      this.whole = { image, s, x: b.x - 20 / s, y: b.y - 20 / s }
      this.next()
    }, () => {})
    this.stir()
  }

  bounds() {
    let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity
    this.model.cards.forEach((c, i) => {
      x0 = Math.min(x0, this.xs[i]); y0 = Math.min(y0, this.ys[i]); x1 = Math.max(x1, this.xs[i] + c.w); y1 = Math.max(y1, this.ys[i] + c.h)
    })
    this.box = x0 === Infinity ? { x: 0, y: 0, w: 1, h: 1 } : { x: x0, y: y0, w: x1 - x0, h: y1 - y0 }
    this.mapImage = null
  }

  /* ── Moving about ── */

  fit(still = false) { this.go(this.toFit(this.box, 1.1), still); this.fitted = true }
  /** How much of the right side something lies over: what is shown goes in the rest. */
  covered = 0
  cover(px) { if (px === this.covered) return; this.covered = px; if (this.fitted) this.fit() }
  /** Everything is shown because that was asked for, and nobody moved the view since. */
  fitted = false
  showsAll(v) { const b = this.box; return b.x * v.k + v.x >= 0 && b.y * v.k + v.y >= 0 && (b.x + b.w) * v.k + v.x <= this.w - this.covered && (b.y + b.h) * v.k + v.y <= this.h }
  /** A table in the middle, large enough to read, with the ones it is tied to around it. */
  focus(id) {
    const i = this.model.index.get(id)
    if (i === undefined) return
    const c = this.model.cards[i], k = clamp(Math.max(this.view.k, 0.75), 0.75, 1.25)
    this.go({ k, x: (this.w - this.covered) / 2 - (this.xs[i] + c.w / 2) * k, y: Math.max(64, this.h / 2 - (c.h / 2) * k) - this.ys[i] * k })
  }
  zoomBy(by, x = this.w / 2, y = this.h / 2, still = false) {
    const from = this.flight?.to ?? this.view, k = clamp(from.k * by, MIN, MAX), r = k / from.k
    this.go({ k, x: x - (x - from.x) * r, y: y - (y - from.y) * r }, still)
  }
  pan(dx, dy) { this.go({ ...this.view, x: this.view.x + dx, y: this.view.y + dy }, true) }
  toFit(b, most) {
    const w = this.w - this.covered, pad = Math.min(56, w * 0.06), k = clamp(Math.min((w - pad * 2) / b.w, (this.h - pad * 2) / b.h), MIN, most)
    return { k, x: w / 2 - (b.x + b.w / 2) * k, y: this.h / 2 - (b.y + b.h / 2) * k }
  }
  go(to, still = false) {
    this.fitted = false
    if (still || matchMedia('(prefers-reduced-motion: reduce)').matches) { this.flight = null; this.view = to } else this.flight = { from: { ...this.view }, to, start: performance.now(), ms: 280 }
    this.stir()
    this.hooks.zoom(to.k)
  }

  /* ── Frames ── */

  /** Something moved or changed: draw, and once it has been still for a moment have it painted sharp. */
  stir() {
    clearTimeout(this.resting)
    this.resting = window.setTimeout(() => { void this.sharpen() }, 120)
    this.next()
  }
  next() { if (!this.raf) this.raf = requestAnimationFrame(now => { this.raf = 0; this.frame(now) }) }

  frame(now) {
    if (this.flight) {
      const { from, to, start, ms } = this.flight, t = clamp((now - start) / ms, 0, 1), e = 1 - (1 - t) ** 3
      // Zoom goes by ratio, and the point that stays put between the two views stays put on the way.
      const k = from.k * (to.k / from.k) ** e, p = Math.abs(to.k - from.k) < 1e-6 ? e : (k - from.k) / (to.k - from.k)
      this.view = { k, x: from.x + (to.x - from.x) * p, y: from.y + (to.y - from.y) * p }
      if (t >= 1) { this.view = to; this.flight = null }
      this.stir()
    }
    if (this.w && this.h) { this.draw(); this.drawMap() }
  }

  draw() {
    if (this.waiting) return
    const { ctx, dpr, still } = this, { x, y, k } = this.view, s = k * dpr
    ctx.setTransform(1, 0, 0, 1, 0, 0)
    ctx.globalAlpha = 1
    // One from before a change does until the new one is there.
    if (still && still.view.x === x && still.view.y === y && still.view.k === k && still.image.width === this.canvas.width && still.image.height === this.canvas.height) {
      ctx.drawImage(still.image, 0, 0)
      if (this.landing && still.version >= this.landing.version) this.landing = null
      // The tiles meanwhile, so they are there when it moves.
      if (still.version === this.version) { const level = levelOf(s), now = this.inView(level, s); this.want(now, level); if (now.list.every(t => t.tile)) { this.shown = level; this.fading = null } }
    } else this.lay(s)
    ctx.setTransform(s, 0, 0, s, x * dpr, y * dpr)
    if (this.landing) this.light(this.landing.card)
    else if (this.held >= 0 || (this.active < 0 && this.hover >= 0)) this.light(this.held >= 0 ? this.held : this.hover)
  }

  inView(level, s) {
    const { box: b, dpr } = this, ox = this.view.x * dpr, oy = this.view.y * dpr, W = this.canvas.width, H = this.canvas.height
    const scale = scaleOf(level), span = TILE / scale, size = span * s, pad = 260, list = []
    for (let ty = Math.floor(-oy / size); ty * size + oy < H; ty++) for (let tx = Math.floor(-ox / size); tx * size + ox < W; tx++) {
      // Nothing is drawn out there but the dots.
      if (scale <= DOTS && ((tx + 1) * span < b.x - pad || tx * span > b.x + b.w + pad || (ty + 1) * span < b.y - pad || ty * span > b.y + b.h + pad)) continue
      const key = `${level}/${tx}/${ty}`
      list.push({ tx, ty, key, tile: this.tiles.get(key) })
    }
    return { size, list }
  }

  /** Puts the tiles in place, and asks for the ones that are missing or old. */
  lay(s) {
    const { ctx, dpr, whole } = this, ox = this.view.x * dpr, oy = this.view.y * dpr, W = this.canvas.width, H = this.canvas.height
    ctx.fillStyle = this.colors.page
    ctx.fillRect(0, 0, W, H)
    const level = levelOf(s), now = this.inView(level, s), complete = now.list.every(t => t.tile)
    // All of this zoom's tiles are there: they fade in over the ones shown until now.
    if (complete && this.shown !== level) { this.fading = this.shown === null || lookOf(this.shown) === lookOf(level) ? null : { from: this.shown, start: performance.now() }; this.shown = level }
    const fade = this.fading ? clamp((performance.now() - this.fading.start) / FADE, 0, 1) : 1
    if (fade >= 1) this.fading = null
    const base = this.fading?.from ?? this.shown
    const under = base === null || base === level ? now : this.inView(base, s)
    if (under.list.some(t => !t.tile)) {
      if (whole) {
        // Only the part in view: all of it at this size can be many screens wide.
        const z = s / whole.s, x = whole.x * s + ox, y = whole.y * s + oy
        const l = Math.max(0, Math.floor(-x / z)), t = Math.max(0, Math.floor(-y / z)), r = Math.min(whole.image.width, Math.ceil((W - x) / z)), b = Math.min(whole.image.height, Math.ceil((H - y) / z))
        if (r > l && b > t) ctx.drawImage(whole.image, l, t, r - l, b - t, x + l * z, y + t * z, (r - l) * z, (b - t) * z)
      }
      // Where the shown ones end, whatever zoom there is.
      if (level !== base) this.put(now, ox, oy)
    }
    // Far from the zoom they are for they are a blur: then the right ones show as they come.
    if (base !== null && Math.abs(base - level) > 4) { this.put(under, ox, oy); this.put(now, ox, oy) } else {
      this.put(under, ox, oy)
      if (this.fading && this.shown !== null) { ctx.globalAlpha = fade; this.put(this.shown === level ? now : this.inView(this.shown, s), ox, oy); ctx.globalAlpha = 1; this.next() }
    }
    if (this.landing && complete && now.list.every(t => t.tile .version >= this.landing .version)) this.landing = null
    this.want(now, level)
  }
  want({ size, list }, level) {
    const { dpr } = this
    // The middle of the view first.
    const cx = (this.canvas.width / 2 - this.view.x * dpr) / size - 0.5, cy = (this.canvas.height / 2 - this.view.y * dpr) / size - 0.5
    const wanted = list.filter(t => t.tile?.version !== this.version && !this.asked.has(t.key)).sort((a, b) => Math.hypot(a.tx - cx, a.ty - cy) - Math.hypot(b.tx - cx, b.ty - cy))
    for (const t of wanted.slice(0, Math.max(0, ASKED - this.asked.size))) this.fetch(level, t.tx, t.ty, t.key)
  }
  put({ size, list }, ox, oy) {
    for (const { tx, ty, key, tile } of list) {
      if (!tile) continue
      this.tiles.delete(key)
      this.tiles.set(key, tile) // the newest used are last
      // Edges on whole pixels, or a seam shows between two.
      const x = Math.round(tx * size + ox), y = Math.round(ty * size + oy)
      this.ctx.drawImage(tile.image, x, y, Math.round((tx + 1) * size + ox) - x, Math.round((ty + 1) * size + oy) - y)
    }
  }
  fetch(level, tx, ty, key) {
    const { version } = this, s = scaleOf(level)
    this.asked.add(key)
    this.ask({ type: 'piece', x: (tx * TILE) / s, y: (ty * TILE) / s, s, w: TILE, h: TILE }).then(({ image }) => {
      this.asked.delete(key)
      if (image && version < this.since) image.close()
      else if (image) {
        this.tiles.get(key)?.image.close()
        this.tiles.delete(key)
        this.tiles.set(key, { image, level, tx, ty, version })
        for (const [old, t] of this.tiles) { if (this.tiles.size <= KEEP) break; t.image.close(); this.tiles.delete(old) }
      }
      this.next()
    }, () => this.asked.delete(key))
  }
  /** Exactly what is on screen, for as long as it stays so. */
  async sharpen() {
    const { view, version, dpr } = this, s = view.k * dpr, w = this.canvas.width, h = this.canvas.height
    if (!this.w || !this.model.cards.length || this.flight) return
    const id = [version, view.x, view.y, view.k, w, h].join()
    if (id === this.stillAsked) return
    this.stillAsked = id
    const { image } = await this.ask({ type: 'piece', x: -view.x / view.k, y: -view.y / view.k, s, w, h, detail: scaleOf(levelOf(s)) }).catch(() => ({ image: undefined }))
    if (version < this.since) return image?.close()
    if (image) {
      this.still?.image.close()
      this.still = { image, view, version }
    } else if (this.stillAsked === id) this.stillAsked = ''
    if (this.waiting) { this.waiting = false; this.hooks.ready() }
    this.next()
  }

  /** The table under the pointer or being dragged, with its lines, over the rest. */
  light(i) {
    const { ctx, colors: c, xs, ys, model: { cards, ties, near } } = this, thin = Math.max(1.25, 1 / this.view.k)
    if (!cards[i]) return
    ctx.beginPath()
    for (const t of ties) if (t.from === i || t.to === i) trace(ctx, curve(cards, xs, ys, t), t.many, scaleOf(levelOf(this.view.k * this.dpr)) < PLAIN)
    for (const n of near[i]) ctx.rect(xs[n], ys[n], cards[n].w, cards[n].h)
    ctx.lineWidth = thin * 1.4
    ctx.strokeStyle = c.accent
    ctx.stroke()
    if ((this.held === i || this.landing?.card === i) && this.heldImage) ctx.drawImage(this.heldImage, xs[i], ys[i], cards[i].w, cards[i].h)
    ctx.beginPath()
    ctx.rect(xs[i], ys[i], cards[i].w, cards[i].h)
    ctx.lineWidth = Math.max(2, 2 / this.view.k)
    ctx.stroke()
    if (this.view.k < 0.3) this.name(i)
  }

  /** The name of a table too small to read, over it, as large as the page's own text. */
  name(i) {
    const { ctx, dpr, colors: c, view: { x, y, k } } = this, card = this.model.cards[i]
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0)
    ctx.font = `600 13px ${c.font}`
    ctx.textBaseline = 'middle'
    ctx.textAlign = 'left'
    const w = Math.min(ctx.measureText(card.title).width + 20, this.w - 16), top = this.ys[i] * k + y
    const left = clamp((this.xs[i] + card.w / 2) * k + x - w / 2, 8, Math.max(8, this.w - w - 8)), over = top > 40 ? top - 34 : top + card.h * k + 8
    ctx.beginPath()
    ctx.rect(left, over, w, 26)
    ctx.fillStyle = c.card
    ctx.fill()
    ctx.lineWidth = 1
    ctx.strokeStyle = c.line
    ctx.stroke()
    ctx.fillStyle = c.text
    ctx.fillText(card.title, left + 10, over + 14, w - 20)
  }

  async hold(i) {
    // Its picture first, while the worker still draws it; then the tiles without it.
    const c = this.model.cards[i], s = clamp(this.view.k * this.dpr, 0.12, 2)
    this.held = i
    this.landing = null
    this.heldImage?.close()
    this.heldImage = null
    const picture = this.ask({ type: 'piece', x: this.xs[i], y: this.ys[i], s, w: Math.max(1, Math.round(c.w * s)), h: Math.max(1, Math.round(c.h * s)) }).catch(() => ({ image: undefined }))
    this.changed()
    const { image } = await picture
    this.heldImage = image ?? null
    this.next()
  }

  /* ── The small map ── */

  mapView() { const pad = 6, w = this.map.clientWidth, h = this.map.clientHeight, b = this.box, k = Math.min((w - pad * 2) / b.w, (h - pad * 2) / b.h); return { w, h, k, x: (w - b.w * k) / 2 - b.x * k, y: (h - b.h * k) / 2 - b.y * k } }
  drawMap() {
    // Beside a panel room is short: the small map only shows while there is more than what is on screen.
    this.map.classList.toggle('spare', this.covered > 0 && this.showsAll(this.view))
    const { map, dpr, colors: c, model: { cards } } = this, m = this.mapView()
    if (!m.w) return
    if (map.width !== Math.round(m.w * dpr)) { map.width = Math.round(m.w * dpr); map.height = Math.round(m.h * dpr); this.mapImage = null }
    const ctx = map.getContext('2d')
    if (!this.mapImage) {
      this.mapImage = document.createElement('canvas')
      this.mapImage.width = map.width
      this.mapImage.height = map.height
      const to = this.mapImage.getContext('2d')
      to.setTransform(dpr, 0, 0, dpr, 0, 0)
      to.fillStyle = c.faint
      cards.forEach((card, i) => to.fillRect(m.x + this.xs[i] * m.k, m.y + this.ys[i] * m.k, Math.max(1.5, card.w * m.k), Math.max(1, card.h * m.k)))
    }
    ctx.setTransform(1, 0, 0, 1, 0, 0)
    ctx.clearRect(0, 0, map.width, map.height)
    ctx.globalAlpha = 0.6
    ctx.drawImage(this.mapImage, 0, 0)
    ctx.globalAlpha = 1
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0)
    const { x, y, k } = this.view, left = clamp(m.x + (-x / k) * m.k, 1, m.w - 1), top = clamp(m.y + (-y / k) * m.k, 1, m.h - 1)
    const right = clamp(m.x + ((this.w - x) / k) * m.k, 1, m.w - 1), bottom = clamp(m.y + ((this.h - y) / k) * m.k, 1, m.h - 1)
    ctx.fillStyle = c.soft
    ctx.strokeStyle = c.accent
    ctx.lineWidth = 1.5
    ctx.beginPath()
    ctx.rect(left, top, Math.max(4, right - left), Math.max(4, bottom - top))
    ctx.fill()
    ctx.stroke()
  }

  /* ── Hands ── */

  at(px, py) {
    const x = (px - this.view.x) / this.view.k, y = (py - this.view.y) / this.view.k, { cards } = this.model
    for (let i = cards.length - 1; i >= 0; i--) if (x >= this.xs[i] && x <= this.xs[i] + cards[i].w && y >= this.ys[i] && y <= this.ys[i] + cards[i].h) return i
    return -1
  }

  listen() {
    const { canvas, map } = this
    const on = (el, type, f) => el.addEventListener(type, f, { passive: false })
    const spot = (e, el = canvas) => { const r = el.getBoundingClientRect(); return [e.clientX - r.left, e.clientY - r.top] }
    const fingers = new Map()
    let grip = null, apart = 0

    on(canvas, 'pointerdown', e => {
      if (e.button > 1) return
      const p = spot(e)
      canvas.setPointerCapture(e.pointerId)
      fingers.set(e.pointerId, p)
      this.flight = null
      if (fingers.size === 2) { const [a, b] = [...fingers.values()]; apart = Math.hypot(a[0] - b[0], a[1] - b[1]); grip = null; return }
      const card = e.button === 1 ? -1 : this.at(...p)
      grip = { card, x: p[0], y: p[1], ox: card < 0 ? this.view.x : this.xs[card], oy: card < 0 ? this.view.y : this.ys[card], moved: false }
    })
    on(canvas, 'pointermove', e => {
      const p = spot(e)
      if (fingers.size === 2 && fingers.has(e.pointerId)) {
        const before = [...fingers.values()]
        fingers.set(e.pointerId, p)
        const [a, b] = [...fingers.values()], now = Math.hypot(a[0] - b[0], a[1] - b[1])
        this.pan((a[0] + b[0] - before[0][0] - before[1][0]) / 2, (a[1] + b[1] - before[0][1] - before[1][1]) / 2)
        if (apart) this.zoomBy(now / apart, (a[0] + b[0]) / 2, (a[1] + b[1]) / 2, true)
        apart = now
        return
      }
      if (!grip) {
        const over = this.at(...p)
        if (over !== this.hover) { this.hover = over; canvas.style.cursor = over < 0 ? '' : 'pointer'; this.next() }
        return
      }
      const dx = p[0] - grip.x, dy = p[1] - grip.y
      if (!grip.moved && Math.hypot(dx, dy) < 4) return
      if (!grip.moved && grip.card >= 0) void this.hold(grip.card)
      grip.moved = true
      canvas.style.cursor = 'grabbing'
      if (grip.card < 0) this.fitted = false
      if (grip.card < 0) this.view = { ...this.view, x: grip.ox + dx, y: grip.oy + dy }
      else { this.xs[grip.card] = grip.ox + dx / this.view.k; this.ys[grip.card] = grip.oy + dy / this.view.k }
      this.stir()
    })
    const release = (e) => {
      fingers.delete(e.pointerId)
      apart = 0
      if (!grip) return
      if (grip.moved && grip.card >= 0) { this.held = -1; this.bounds(); this.landing = { card: grip.card, version: this.version + 1 }; this.changed() }
      else if (!grip.moved && e.type === 'pointerup') this.hooks.select(this.model.cards[grip.card]?.id ?? null)
      grip = null
      canvas.style.cursor = this.hover < 0 ? '' : 'pointer'
    }
    on(canvas, 'pointerup', release)
    on(canvas, 'pointercancel', release)
    on(canvas, 'pointerleave', () => { if (!grip && this.hover >= 0) { this.hover = -1; this.next() } })
    on(canvas, 'wheel', e => {
      e.preventDefault()
      const unit = e.deltaMode === 1 ? 16 : 1
      // A pinch on a touchpad comes as a wheel with Ctrl.
      if (e.ctrlKey || e.metaKey) this.zoomBy(Math.exp(-clamp(e.deltaY * unit, -120, 120) * (Math.abs(e.deltaY) < 40 ? 0.01 : 0.0025)), ...spot(e), true)
      else this.pan(-(e.shiftKey && !e.deltaX ? e.deltaY : e.deltaX) * unit, e.shiftKey && !e.deltaX ? 0 : -e.deltaY * unit)
    })
    on(canvas, 'keydown', e => {
      const step = ({ ArrowLeft: [80, 0], ArrowRight: [-80, 0], ArrowUp: [0, 80], ArrowDown: [0, -80] })[e.key]
      if (e.ctrlKey || e.metaKey || e.altKey) return
      if (step) this.pan(...step)
      else if (e.key === '+' || e.key === '=') this.zoomBy(1.3)
      else if (e.key === '-') this.zoomBy(1 / 1.3)
      else if (e.key === '0') this.fit()
      else if (e.key === 'Escape' && this.active >= 0) this.hooks.select(null)
      else return
      e.preventDefault()
    })
    const jump = (e) => { if (!(e.buttons & 1)) return; const [mx, my] = spot(e, map), m = this.mapView(), { k } = this.view; this.go({ k, x: this.w / 2 - ((mx - m.x) / m.k) * k, y: this.h / 2 - ((my - m.y) / m.k) * k }, true) }
    on(map, 'pointerdown', e => { map.setPointerCapture(e.pointerId); jump(e) })
    on(map, 'pointermove', jump)
  }

  resize() {
    const { canvas } = this, w = canvas.clientWidth, h = canvas.clientHeight, dpr = Math.min(3, window.devicePixelRatio || 1)
    if (!w || !h || (w === this.w && h === this.h && dpr === this.dpr)) return
    const all = this.w > 0 && this.model.cards.length > 0 && (this.fitted || this.showsAll(this.flight?.to ?? this.view))
    // What was in the middle stays there.
    if (this.w) this.view = { ...this.view, x: this.view.x + (w - this.w) / 2, y: this.view.y + (h - this.h) / 2 }
    this.w = w
    this.h = h
    this.dpr = dpr
    // All that was in view stays in view.
    if (all && (this.fitted || !this.showsAll(this.view))) this.fit(true)
    canvas.width = Math.round(w * dpr)
    canvas.height = Math.round(h * dpr)
    // Setting its size emptied the canvas.
    this.ctx.fillStyle = this.colors.page
    this.ctx.fillRect(0, 0, canvas.width, canvas.height)
    this.draw()
    this.stir()
    if (this.waiting) void this.sharpen()
  }

  theme() {
    const style = getComputedStyle(this.canvas), read = name => style.getPropertyValue(`--${name}`).trim()
    this.colors = Object.fromEntries(['page', 'card', 'head', 'title', 'border', 'line', 'text', 'muted', 'faint', 'accent', 'soft', 'key', 'dot', 'font'].map(n => [n, read(n)]))
  }

  /** All of it as a picture, as large as a canvas may be without the browser refusing. */
  png() {
    const b = this.box, pad = 40, w = b.w + pad * 2, h = b.h + pad * 2, s = Math.min(2, 16_000 / w, 16_000 / h, Math.sqrt(120_000_000 / (w * h)))
    return this.ask({ type: 'png', x: b.x - pad, y: b.y - pad, s, w: Math.round(w * s), h: Math.round(h * s) }).then(a => a.blob)
  }
}
