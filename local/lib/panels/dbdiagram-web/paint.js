import { HEAD, ROW, WIDTH } from './model.js'

/** How the diagram looks, for any part of it at any size. Runs in the worker (worker.js), off the page's own thread. */

/**
 * A table looks the same at every zoom: its name on top, its columns under it. Between these two sizes (pixels to one of
 * the diagram's) the columns' text gives way, step by step, to lines as long as the text and where it stood.
 */
const TEXT = 0.6, LINES = 0.2
/** Under this there is no text at all, and the tables are drawn all at once. */
export const BLOCK = 0.1
/** How far along from `a` to `b` a size is, 0 to 1. Sizes go by ratio, as zooming does. */
const along = (v, a, b) => clamp(Math.log(v / a) / Math.log(b / a), 0, 1)
/** Over this the page has its dots. */
export const DOTS = 0.5
/** Under this a line has no ends. */
export const PLAIN = 0.29
const KEY = new Path2D('M2.6 17.4A2 2 0 0 0 2 18.8V21a1 1 0 0 0 1 1h3a1 1 0 0 0 1-1v-1a1 1 0 0 1 1-1h1a1 1 0 0 0 1-1v-1a1 1 0 0 1 1-1h.2a2 2 0 0 0 1.4-.6l.8-.8a6.5 6.5 0 1 0-4-4z')
const LINK = new Path2D('M10 13a5 5 0 0 0 7.5.5l3-3a5 5 0 0 0-7-7l-1.7 1.7M14 11a5 5 0 0 0-7.5-.5l-3 3a5 5 0 0 0 7 7l1.7-1.7')

const clamp = (v, a, b) => Math.min(b, Math.max(a, v))

/**
 * Draws what is in `w`×`h` pixels from the diagram's point x, y, at `s` pixels to one of its own. `detail` is the size
 * that says how much of a table is drawn: a picture between two zooms shows what the tiles around it show.
 */
export function paint(ctx, scene, x, y, s, w, h, detail = s) {
  const { model: { cards, ties, near: around }, xs, ys, colors: c, held, active } = scene
  ctx.setTransform(1, 0, 0, 1, 0, 0)
  ctx.globalAlpha = 1
  ctx.fillStyle = c.page
  ctx.fillRect(0, 0, w, h)
  ctx.setTransform(s, 0, 0, s, -x * s, -y * s)
  const x1 = x + w / s, y1 = y + h / s, step = 24, dot = 1 / s
  if (detail > DOTS) {
    ctx.fillStyle = c.dot
    ctx.globalAlpha = along(detail, 0.4, 1)
    ctx.beginPath()
    for (let i = Math.floor(x / step) * step; i < x1; i += step) for (let j = Math.floor(y / step) * step; j < y1; j += step) ctx.rect(i, j, dot, dot)
    ctx.fill()
    ctx.globalAlpha = 1
  }
  const gone = i => i === held
  const near = new Set(active >= 0 ? [active, ...around[active]] : [])
  const mine = t => t.from === active || t.to === active

  // Lines go under the tables: the quiet ones as one path , then the picked table's.
  const plain = detail < PLAIN, thin = Math.max(1.25, 1 / s), own = []
  const lines = (list, quiet) => {
    for (const tie of list) {
      if (gone(tie.from) || gone(tie.to)) continue
      if (quiet && mine(tie)) { own.push(tie); continue }
      const g = curve(cards, xs, ys, tie)
      if (Math.max(g[0], g[2], g[4], g[6]) < x || Math.min(g[0], g[2], g[4], g[6]) > x1 || Math.max(g[1], g[7]) + 8 < y || Math.min(g[1], g[7]) - 8 > y1) continue
      trace(ctx, g, tie.many, plain)
    }
  }
  ctx.strokeStyle = c.line
  // Hundreds of lines seen from afar would be a grey field with the tables lost in it.
  ctx.globalAlpha = (active >= 0 ? 0.35 : 1) * (1 - along(detail, 0.8, 0.1) * (1 - clamp(120 / ties.length, 0.22, 1)))
  ctx.beginPath()
  lines(ties, true)
  ctx.lineWidth = thin
  ctx.stroke()
  ctx.globalAlpha = 1
  if (own.length) {
    ctx.beginPath()
    lines(own, false)
    ctx.lineWidth = thin * 1.6
    ctx.strokeStyle = c.accent
    ctx.stroke()
  }

  const seen = []
  for (let i = 0; i < cards.length; i++) if (!gone(i) && xs[i] <= x1 && ys[i] <= y1 && xs[i] + cards[i].w >= x && ys[i] + cards[i].h >= y) seen.push(i)
  if (detail < BLOCK) {
    // Too small for words: each table in miniature, all of them in a few strokes.
    for (const dim of active < 0 ? [false] : [true, false]) {
      const some = seen.filter(i => active < 0 || near.has(i) !== dim)
      const fill = (color, alpha, add) => { ctx.beginPath(); some.forEach(add); ctx.fillStyle = color; ctx.globalAlpha = dim ? alpha * 0.4 : alpha; ctx.fill() }
      if (dim) fill(c.page, 2.5, i => ctx.rect(xs[i], ys[i], cards[i].w, cards[i].h))
      fill(c.card, 1, i => ctx.rect(xs[i], ys[i], cards[i].w, cards[i].h))
      fill(c.head, 1, i => ctx.rect(xs[i], ys[i], cards[i].w, Math.min(cards[i].h, HEAD)))
      fill(c.title, 0.7, i => ctx.rect(xs[i] + 14, ys[i] + 12, Math.min(cards[i].w - 28, cards[i].title.length * 16), 16))
      bars(ctx, some, cards, xs, ys, c, s, dim ? 0.4 : 1)
      ctx.beginPath()
      for (const i of some) ctx.rect(xs[i], ys[i], cards[i].w, cards[i].h)
      ctx.globalAlpha = dim ? 0.4 : 1
      ctx.lineWidth = 1 / s
      ctx.strokeStyle = active >= 0 && !dim ? c.accent : c.line
      ctx.stroke()
    }
    ctx.globalAlpha = 1
    return
  }
  const words = 1 - along(detail, TEXT, LINES)
  for (const i of seen) {
    const dim = active >= 0 && !near.has(i)
    ctx.globalAlpha = 1
    ctx.translate(xs[i], ys[i])
    // On the page's colour first: a faded table still hides the lines under it.
    if (dim) { ctx.fillStyle = c.page; ctx.beginPath(); ctx.rect(0, 0, cards[i].w, cards[i].h); ctx.fill(); ctx.globalAlpha = 0.35 }
    drawCard(ctx, cards[i], words, detail, c, s, dim ? 0.35 : 1)
    ctx.translate(-xs[i], -ys[i])
  }
  ctx.globalAlpha = 1
  // Lines over the tables' own: together they are as strong as the text was.
  if (words < 1) for (const dim of active < 0 ? [false] : [true, false]) bars(ctx, seen.filter(i => active < 0 || near.has(i) !== dim), cards, xs, ys, c, s, (dim ? 0.35 : 1) * (1 - words))
  if (active < 0) return
  // The rows it is tied by, each once.
  ctx.fillStyle = c.soft
  const done = new Set()
  for (const [i, name] of own.flatMap(t => [[t.from, t.target], [t.to, t.column]])) {
    const n = cards[i].shown.findIndex(f => f.name === name)
    if (n < 0 || done.has(`${i}.${n}`)) continue
    done.add(`${i}.${n}`)
    ctx.fillRect(xs[i] + 1, ys[i] + HEAD + n * ROW + 1, WIDTH - 2, ROW)
  }
  ctx.strokeStyle = c.accent
  for (const i of seen) if (near.has(i)) {
    ctx.globalAlpha = i === active ? 1 : 0.45
    ctx.lineWidth = Math.max(i === active ? 2 : 1.25, (i === active ? 2 : 1) / s)
    ctx.beginPath()
    ctx.rect(xs[i], ys[i], cards[i].w, cards[i].h)
    ctx.stroke()
  }
  ctx.globalAlpha = 1
}

/* ── Lines ── */

/** How far a line runs straight out of a table before it bends: its end's mark sits on that part, not beside a curve. */
const STUB = 16
/** Where a tie runs: start, two bends, end (x, y each), then which way it leaves each end. */
export function curve(cards, xs, ys, { from, to, target, column }) {
  const a = cards[from], b = cards[to], ax = xs[from], bx = xs[to]
  const ay = ys[from] + rowAt(a, target), by = ys[to] + rowAt(b, column)
  // Tables above one another are tied on their right side; else on the sides that face each other.
  const [s1, s2] = ax + a.w < bx ? [1, -1] : bx + b.w < ax ? [-1, 1] : [1, 1]
  const x1 = s1 > 0 ? ax + a.w : ax, x2 = s2 > 0 ? bx + b.w : bx
  const bend = clamp(Math.abs(x2 - x1) * 0.5, 48, 220)
  return [x1, ay, x1 + s1 * (STUB + bend), ay, x2 + s2 * (STUB + bend), by, x2, by, s1, s2]
}
/** One, a bar across the line; many, a crow's foot. */
export function trace(ctx, g, many, plain) {
  const [x1, y1, bx1, by1, bx2, by2, x2, y2, s1, s2] = g
  ctx.moveTo(x1, y1)
  ctx.lineTo(x1 + s1 * STUB, y1)
  ctx.bezierCurveTo(bx1, by1, bx2, by2, x2 + s2 * STUB, y2)
  ctx.lineTo(x2, y2)
  if (plain) return
  ctx.moveTo(x1 + s1 * 8, y1 - 5); ctx.lineTo(x1 + s1 * 8, y1 + 5)
  if (many) { ctx.moveTo(x2, y2 - 6); ctx.lineTo(x2 + s2 * 11, y2); ctx.lineTo(x2, y2 + 6) } else { ctx.moveTo(x2 + s2 * 8, y2 - 5); ctx.lineTo(x2 + s2 * 8, y2 + 5) }
}

/* ── Tables ── */

/** What its name has room for. */
const roomOf = (card) => card.w - 28
/** The name grows a little as the table shrinks, so it can be read for longer, but never out of its bar. */
const titleSize = (card, detail) => clamp(Math.min(14 * (TEXT / detail) ** 0.7, roomOf(card) / (card.title.length * 0.58)), 14, 32)

/** The columns as lines: as long as their names and types, where those are. Fewer when they would run into each other. */
function bars(ctx, list, cards, xs, ys, c, s, alpha) {
  const each = Math.max(1, Math.ceil(2.6 / (ROW * s))), high = Math.max(6, 1 / s)
  const draw = (color, strength, add) => {
    ctx.globalAlpha = alpha * strength
    ctx.fillStyle = color
    // One by one: as a single path of thousands they take many times as long.
    for (const i of list) for (let n = 0; n < cards[i].shown.length; n += each) add(cards[i], cards[i].shown[n], xs[i], ys[i] + HEAD + n * ROW + ROW / 2 + 1)
  }
  const type = (f) => Math.min(104, f.type.length * 6.6), quiet = (f) => f.nullable && !f.foreign
  const name = (card, f, x, y) => ctx.fillRect(x + 34, y - high / 2, Math.min(card.w - 58 - type(f), f.name.length * 6.6), high)
  draw(c.text, 0.42, (card, f, x, y) => { if (!quiet(f)) name(card, f, x, y) })
  draw(c.muted, 0.42, (card, f, x, y) => { if (quiet(f)) name(card, f, x, y) })
  draw(c.faint, 0.3, (card, f, x, y) => ctx.fillRect(x + card.w - 14 - type(f), y - high / 2, type(f), high))
  draw(c.key, 0.6, (_, f, x, y) => { if (f.primary) ctx.fillRect(x + 14, y - 4, 9, 8) })
  draw(c.accent, 0.6, (_, f, x, y) => { if (f.foreign && !f.primary) ctx.fillRect(x + 14, y - 4, 9, 8) })
  ctx.globalAlpha = 1
}

/** `words`: how strong the columns' text is, 0 to 1. bars() makes up for the rest. */
function drawCard(ctx, card, words, detail, c, s, alpha) {
  ctx.beginPath()
  ctx.rect(0, 0, card.w, card.h)
  ctx.fillStyle = c.card
  ctx.fill()
  ctx.fillStyle = c.head
  ctx.beginPath()
  ctx.rect(0, 0, card.w, card.shown.length ? HEAD : card.h)
  ctx.fill()
  ctx.textAlign = 'left'
  ctx.textBaseline = 'middle'
  ctx.fillStyle = c.title
  const size = Math.round(titleSize(card, detail))
  ctx.font = `700 ${size}px ${c.font}`
  ctx.fillText(fitText(ctx, card.title, roomOf(card), size), 14, HEAD / 2 + 1)
  if (words > 0) {
    ctx.globalAlpha = alpha * words
    // A font at a time: switching is the slow part.
    const at = (i) => HEAD + i * ROW + ROW / 2 + 1, wide = []
    ctx.font = `400 11px ${c.font}`
    ctx.fillStyle = c.faint
    ctx.textAlign = 'right'
    card.shown.forEach((f, i) => { const type = fitText(ctx, f.type, 104); wide.push(widthOf(ctx, type)); ctx.fillText(type, card.w - 14, at(i)) })
    ctx.textAlign = 'left'
    card.shown.forEach((f, i) => {
      const y = at(i)
      if (f.primary || f.foreign) {
        ctx.save()
        ctx.translate(13, y - 6.5)
        ctx.scale(13 / 24, 13 / 24)
        ctx.lineWidth = 2.4
        ctx.lineCap = ctx.lineJoin = 'round'
        ctx.strokeStyle = f.primary ? c.key : c.accent
        ctx.stroke(f.primary ? KEY : LINK)
        ctx.restore()
      } else {
        // Filled: it always has a value. Hollow: it may be NULL.
        ctx.beginPath()
        ctx.moveTo(19.5, y - 3.5); ctx.lineTo(23, y); ctx.lineTo(19.5, y + 3.5); ctx.lineTo(16, y); ctx.closePath()
        ctx.lineWidth = 1
        ctx.strokeStyle = ctx.fillStyle = c.faint
        if (f.nullable) ctx.stroke(); else ctx.fill()
      }
    })
    for (const bold of [false, true]) {
      if (!card.shown.some(f => f.primary === bold)) continue
      ctx.font = `${bold ? 700 : 400} 13px ${c.font}`
      card.shown.forEach((f, i) => {
        if (f.primary !== bold) return
        ctx.fillStyle = f.nullable && !f.foreign ? c.muted : c.text
        ctx.fillText(fitText(ctx, f.name, card.w - 34 - 14 - 10 - wide[i]), 34, at(i))
      })
    }
    ctx.globalAlpha = alpha
  }
  // Never thinner than a pixel, or tables above one another run together.
  ctx.lineWidth = Math.max(1, 1 / s)
  ctx.strokeStyle = detail < 0.3 ? c.line : c.border
  ctx.beginPath()
  ctx.rect(0.5, 0.5, card.w - 1, card.h - 1)
  if (card.shown.length) { ctx.moveTo(0, HEAD); ctx.lineTo(card.w, HEAD) }
  ctx.stroke()
}

/** Text cut to a width, remembered: measuring is the slow part. */
const fitted = new Map()
export const forgetText = () => { fitted.clear(); widths.clear() }
const widths = new Map()
/** Only for the types, in their one font. */
function widthOf(ctx, text) {
  let w = widths.get(text)
  if (w === undefined) widths.set(text, w = ctx.measureText(text).width)
  return w
}
function fitText(ctx, text, width, size = 0) {
  const id = `${size}${ctx.font[0]}${Math.round(width)}|${text}`, known = fitted.get(id)
  if (known !== undefined) return known
  let out = text
  if (ctx.measureText(text).width > width) {
    let lo = 0, hi = text.length
    while (lo < hi) { const mid = (lo + hi + 1) >> 1; if (ctx.measureText(`${text.slice(0, mid)}…`).width <= width) lo = mid; else hi = mid - 1 }
    out = `${text.slice(0, lo)}…`
  }
  fitted.set(id, out)
  return out
}

const rowAt = (card, name) => { const n = card.shown.findIndex(f => f.name === name); return n < 0 ? Math.min(HEAD, card.h) / 2 : HEAD + n * ROW + ROW / 2 + 1 }
