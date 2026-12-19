import { api } from './api'

/** Cover-Collage zum Rückblick als PNG: Titel, Kennzahlen und ein Raster aus Covern, gezeichnet im Browser. */
export interface CollageInput { title: string; stats: string; items: string[]; format: 'square' | 'story' }

const SIZE = { square: [1080, 1080], story: [1080, 1920] } as const

function load(src: string): Promise<HTMLImageElement | null> {
  return new Promise(resolve => {
    const img = new Image()
    img.onload = () => resolve(img)
    img.onerror = () => resolve(null)
    img.src = src
  })
}

/** Spalten so wählen, dass die quadratischen Cover die freie Fläche möglichst gut füllen. */
function grid(n: number, w: number, h: number): { cols: number; cell: number } {
  let best = { cols: 1, cell: 0 }
  for (let cols = 1; cols <= n; cols++) {
    const rows = Math.ceil(n / cols)
    const cell = Math.floor(Math.min(w / cols, h / rows))
    if (cell > best.cell) best = { cols, cell }
  }
  return best
}

export async function drawCollage({ title, stats, items, format }: CollageInput): Promise<Blob> {
  const [W, H] = SIZE[format]
  const canvas = document.createElement('canvas')
  canvas.width = W
  canvas.height = H
  const g = canvas.getContext('2d')!
  const bg = g.createRadialGradient(W * 0.1, 0, 0, W * 0.1, 0, H * 1.1)
  bg.addColorStop(0, '#7c3aed')
  bg.addColorStop(0.75, '#111827')
  g.fillStyle = bg
  g.fillRect(0, 0, W, H)

  const font = getComputedStyle(document.documentElement).getPropertyValue('--font-display').trim() || 'sans-serif'
  const pad = 64
  g.fillStyle = '#ffffff'
  g.textBaseline = 'top'
  g.font = `800 ${format === 'story' ? 76 : 64}px ${font}`
  g.fillText(title, pad, pad, W - 2 * pad)
  g.fillStyle = 'rgba(255,255,255,0.8)'
  g.font = `500 ${format === 'story' ? 38 : 32}px ${font}`
  const statsY = pad + (format === 'story' ? 100 : 84)
  g.fillText(stats, pad, statsY, W - 2 * pad)

  const top = statsY + 72
  const foot = 72
  const area = { w: W - 2 * pad, h: H - top - foot - pad / 2 }
  const imgs = (await Promise.all(items.map(load))).filter((x): x is HTMLImageElement => !!x)
  if (imgs.length) {
    const gap = imgs.length > 30 ? 6 : 10
    const { cols, cell } = grid(imgs.length, area.w + gap, area.h + gap)
    const rows = Math.ceil(imgs.length / cols)
    const x0 = pad + (area.w - (cols * cell - gap)) / 2
    const y0 = top + (area.h - (rows * cell - gap)) / 2
    imgs.forEach((img, i) => {
      const x = x0 + (i % cols) * cell
      const y = y0 + Math.floor(i / cols) * cell
      const s = cell - gap
      // Cover mittig quadratisch zuschneiden
      const side = Math.min(img.naturalWidth, img.naturalHeight)
      g.save()
      g.beginPath()
      g.roundRect(x, y, s, s, Math.max(4, s * 0.06))
      g.clip()
      g.drawImage(img, (img.naturalWidth - side) / 2, (img.naturalHeight - side) / 2, side, side, x, y, s, s)
      g.restore()
    })
  }
  g.fillStyle = 'rgba(255,255,255,0.55)'
  g.font = `600 26px ${font}`
  g.textBaseline = 'bottom'
  g.fillText('AudioBook Wizarrd', pad, H - pad / 2)
  return new Promise((resolve, reject) => canvas.toBlob(b => (b ? resolve(b) : reject(new Error('PNG'))), 'image/png'))
}

/** Teilen, wo der Browser Dateien teilen kann; sonst über eine Adresse des Servers herunterladen (geht auch in der App). */
export async function shareOrSave(blob: Blob, name: string, share: boolean): Promise<void> {
  const file = new File([blob], name, { type: 'image/png' })
  if (share && typeof navigator.canShare === 'function' && navigator.canShare({ files: [file] })) {
    await navigator.share({ files: [file] }).catch(() => undefined)
    return
  }
  const { url } = await api<{ url: string }>('/wrapped/image', { method: 'POST', body: blob, headers: { 'Content-Type': 'image/png' } })
  window.location.href = url
}
