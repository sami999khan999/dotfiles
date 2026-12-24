/*
 * The diagram's model: the tables, what ties them together, and how much of each is shown. The three amounts of detail and
 * the notation follow Liam ERD (https://github.com/liam-hq/liam, © ROUTE06, Inc., Apache-2.0), and so does the schema it
 * is made from (dblib.py's diagram()).
 */
export const WIDTH = 300, HEAD = 40, ROW = 26, FOOT = 6
const heightOf = rows => HEAD + (rows ? rows * ROW + FOOT : 0)
export const keysOf = (table, type) => Object.values(table.constraints).filter(k => k.type === type)

/** mode: all (every column), keys, names. A tie's `from` is the table pointed at, `to` the one with the foreign key. */
export function modelOf(schema, mode) {
  const tables = Object.values(schema.tables), index = new Map(tables.map((t, i) => [t.name, i]))
  const cards = tables.map(t => {
    const primary = new Set(keysOf(t, 'PRIMARY KEY').flatMap(k => k.columnNames)), foreign = new Set(keysOf(t, 'FOREIGN KEY').flatMap(k => k.columnNames))
    const fields = Object.values(t.columns).map(c => ({ name: c.name, type: c.type, nullable: !c.notNull, primary: primary.has(c.name), foreign: foreign.has(c.name) }))
    const shown = mode === 'names' ? [] : mode === 'keys' ? fields.filter(f => f.primary || f.foreign) : fields
    return { id: t.name, title: t.name, name: t.name, shown, w: WIDTH, h: heightOf(shown.length) }
  })
  const ties = [], near = tables.map(() => [])
  const same = (a, b) => a.length === b.length && a.every(x => b.includes(x))
  tables.forEach((t, to) => {
    // The columns no two rows share: a key made of them is tied to one row, not to many.
    const unique = [...keysOf(t, 'PRIMARY KEY'), ...keysOf(t, 'UNIQUE')].map(k => k.columnNames).concat(Object.values(t.indexes).filter(i => i.unique).map(i => i.columns))
    for (const k of keysOf(t, 'FOREIGN KEY')) {
      const from = index.get(k.targetTableName)
      if (from === undefined) continue
      ties.push({ from, to, target: k.targetColumnNames[0], column: k.columnNames[0], many: !unique.some(u => same(u, k.columnNames)) })
      if (from !== to) { near[from].push(to); near[to].push(from) }
    }
  })
  return { cards, ties, index, near }
}
