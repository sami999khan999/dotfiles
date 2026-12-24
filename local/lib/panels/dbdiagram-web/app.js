import { Board } from './board.js'
import { keysOf, modelOf } from './model.js'

/** The page around the board: what is shown of each table, zoom, export, and the picked table's details. */
const $ = id => document.getElementById(id), side = $('side')
let schema = { tables: {} }, mode = 'all', turn = 0

const board = new Board($('board'), $('map'), { select, zoom: k => { $('zoom').textContent = `${Math.round(k * 100)}%` }, ready() {} })

/** Lays the schema out and shows it: all of it, or the table `focus` in the middle with its details. */
async function draw(focus) {
  const mine = ++turn, model = modelOf(schema, mode), places = await board.arrange(model)
  if (mine !== turn) return
  board.show(model, places)
  select(focus || null)
  if (focus) board.focus(focus); else board.fit(true)
}
/** Called by dbdiagram.py when what it serves as schema.json is another. */
let asked = 0
window.refresh = async focus => {
  const mine = ++asked, got = await (await fetch('schema.json')).json()
  if (mine !== asked) return
  schema = got
  await draw(schema.tables[focus] ? focus : '')
}

/* ── A table's details ── */

/** An element with text or further ones in it. Names come from the database: never as HTML. */
function el(tag, props, ...inside) { const e = Object.assign(document.createElement(tag), props); e.append(...inside.filter(x => x || x === 0)); return e }
const row = (left, right, ...notes) => el('div', { className: 'row' }, el('div', {}, left, right && el('span', { className: 'type', textContent: right })), ...notes.filter(Boolean).map(n => el('small', { textContent: n })))
const jump = (name, text = name) => el('button', { textContent: text, onclick: () => { select(name); board.focus(name) } })
const actions = k => [['on update', k.updateConstraint], ['on delete', k.deleteConstraint]].filter(a => a[1] !== 'NO_ACTION').map(a => `${a[0]} ${a[1].replace('_', ' ').toLowerCase()}`).join(', ')

function select(id) {
  const t = id === null ? undefined : schema.tables[id]
  board.activate(t ? id : null)
  side.hidden = !t
  document.body.classList.toggle('aside', !!t)
  board.cover(t ? side.offsetWidth : 0)
  if (!t) return
  const primary = new Set(keysOf(t, 'PRIMARY KEY').flatMap(k => k.columnNames)), foreign = new Set(keysOf(t, 'FOREIGN KEY').flatMap(k => k.columnNames))
  const part = (title, rows) => (rows.length ? [el('h3', { textContent: title }), ...rows] : [])
  const incoming = Object.values(schema.tables).flatMap(o => keysOf(o, 'FOREIGN KEY').filter(k => k.targetTableName === id).map(k => row(jump(o.name, `${o.name}.${k.columnNames.join(', ')}`))))
  side.replaceChildren(
    el('header', {}, el('h2', { textContent: id }), el('button', { textContent: '✕', title: 'close', onclick: () => select(null) })),
    ...(t.comment ? [el('p', { textContent: t.comment })] : []),
    ...part('columns', Object.values(t.columns).map(c => row(el('span', { className: primary.has(c.name) ? 'primary' : foreign.has(c.name) ? 'foreign' : '', textContent: c.name }), c.type + (c.notNull ? '' : ' · null'), c.default !== null && `default ${c.default}`, c.comment))),
    ...part('points to', keysOf(t, 'FOREIGN KEY').map(k => row(jump(k.targetTableName, `${k.columnNames.join(', ')} → ${k.targetTableName}.${k.targetColumnNames.join(', ')}`), '', k.name, actions(k)))),
    ...part('pointed at by', incoming),
    ...part('constraints', Object.values(t.constraints).filter(k => k.type !== 'FOREIGN KEY').map(k => row(k.name, k.type.toLowerCase(), k.detail ?? k.columnNames.join(', ')))),
    ...part('indexes', Object.values(t.indexes).map(i => row(i.name, `${i.unique ? 'unique ' : ''}${i.type}`, i.columns.join(', ')))))
  side.scrollTop = 0
}

/* ── The tools ── */

for (const b of document.querySelectorAll('[data-mode]')) {
  b.classList.toggle('on', b.dataset.mode === mode)
  b.onclick = () => {
    if (mode === b.dataset.mode) return
    mode = b.dataset.mode
    for (const o of document.querySelectorAll('[data-mode]')) o.classList.toggle('on', o === b)
    draw('')
  }
}
$('out').onclick = () => board.zoomBy(1 / 1.3)
$('in').onclick = () => board.zoomBy(1.3)
$('zoom').onclick = () => board.fit()
$('export').onclick = async () => {
  const reader = new FileReader()
  reader.onload = () => window.webkit.messageHandlers.save.postMessage(reader.result.split(',')[1])
  reader.readAsDataURL(await board.png())
}

refresh(new URLSearchParams(location.search).get('active') ?? '')
$('board').focus()
