import { arrange } from './layout.js'
import { forgetText, paint } from './paint.js'

/** Lays the diagram out and paints pieces of it, away from the page's thread, so neither ever holds up a frame. */
let scene = null
// Painted by the processor on this thread: on the graphics card it would share the page's.
const canvas = new OffscreenCanvas(1, 1), ctx = canvas.getContext('2d', { alpha: false, willReadFrequently: true })

self.onmessage = async ({ data: ask }) => {
  if (ask.type === 'scene') { if (scene?.model !== ask.scene.model) forgetText(); scene = ask.scene; return }
  try {
    if (ask.type === 'arrange') return self.postMessage({ id: ask.id, places: arrange(ask.model) })
    if (!scene) return self.postMessage({ id: ask.id })
    if (ask.type === 'png') {
      const all = new OffscreenCanvas(ask.w, ask.h)
      paint(all.getContext('2d', { alpha: false }), scene, ask.x, ask.y, ask.s, ask.w, ask.h)
      return self.postMessage({ id: ask.id, blob: await all.convertToBlob({ type: 'image/png' }) })
    }
    if (canvas.width !== ask.w) canvas.width = ask.w
    if (canvas.height !== ask.h) canvas.height = ask.h
    paint(ctx, scene, ask.x, ask.y, ask.s, ask.w, ask.h, ask.detail)
    const image = canvas.transferToImageBitmap()
    self.postMessage({ id: ask.id, image }, [image])
  } catch (e) { self.postMessage({ id: ask.id, error: e.message }) }
}
