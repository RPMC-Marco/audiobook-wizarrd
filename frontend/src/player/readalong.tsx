/** Mitlesen: der Text des E-Books, Wort für Wort im Takt des Hörbuchs hervorgehoben. Die Android-App erkennt das
 *  Gesprochene selbst (Spracherkennung im Gerät) und meldet je Sekunde die Wörter der nächsten Sekunden mit ihrer Zeit;
 *  dazwischen rechnet die Seite mit dem Tempo weiter. */
import { useEffect, useMemo, useRef, useState } from 'react'
import { AArrowDown, AArrowUp, Check, ChevronDown, Crosshair, Download, Languages, Loader2, NotebookPen, Palette, Play, Settings2, Trash } from 'lucide-react'
import { t, uiLang } from '../i18n'
import { Controls, Sheet } from './ui'
import { api } from '../api'
import { readAlongCommand, readAlongText, readAlongTime, type PlayerState, type ReadAlong } from './store'

interface Section { title: string; text: string }
const MODELS = [
  { name: 'tiny', label: 'Klein', hint: 'schnell, für ältere Geräte', mb: 32 },
  { name: 'base', label: 'Mittel', hint: 'empfohlen', mb: 60 },
  { name: 'small', label: 'Gross', hint: 'genauer, braucht ein schnelles Gerät', mb: 190 },
]
const SIZES = [16, 18, 20, 23, 26]

/** Farben der Hervorhebung: der Satz in der hellen Stufe, das gesprochene Wort in der kräftigen, dazwischen ein Verlauf.
 *  Im dunklen Design ist das Wort die hellere Stufe, damit es auf dem dunklen Grund hervortritt. */
const PALETTES = [
  { name: 'glow', label: 'Orange und Rot', light: ['#c2560c', '#c81e1e'], dark: ['#fdba74', '#ff6b5e'] },
  { name: 'sea', label: 'Hellblau und Dunkelblau', light: ['#2f86d0', '#0b3a8c'], dark: ['#8ab8f0', '#4f9cff'] },
  { name: 'forest', label: 'Hellgrün und Dunkelgrün', light: ['#3f9b50', '#14532d'], dark: ['#86d39a', '#3ddc84'] },
  { name: 'violet', label: 'Flieder und Violett', light: ['#8a72f0', '#4527c9'], dark: ['#c4b8ff', '#9a85ff'] },
] as const
type PaletteName = typeof PALETTES[number]['name']
/** Wie viele Wörter links und rechts vom gesprochenen noch in den Wortton übergehen. */
const WAVE = 2

function loadPalette(): PaletteName {
  try { const v = localStorage.getItem('abw-readalong-colors'); return PALETTES.find(p => p.name === v)?.name ?? 'glow' } catch { return 'glow' }
}
function rgb(hex: string) { const n = parseInt(hex.slice(1), 16); return [n >> 16, (n >> 8) & 255, n & 255] }
function mix(a: string, b: string, f: number) {
  const x = rgb(a), y = rgb(b)
  return `rgb(${x.map((v, i) => Math.round(v + (y[i] - v) * f)).join(',')})`
}
function alpha(hex: string, a: number) { return `rgba(${rgb(hex).join(',')},${a.toFixed(3)})` }
function colors(name: PaletteName) {
  const p = PALETTES.find(x => x.name === name) ?? PALETTES[0]
  const [sentence, word] = document.documentElement.dataset.theme === 'light' ? p.light : p.dark
  return { sentence, word }
}

/** Wörter eines Absatzes mit Zeichenbereich und die Sätze, in die sie gehören. */
function tokens(text: string) {
  const out: { start: number; end: number }[] = []
  for (const m of text.matchAll(/\S+/g)) out.push({ start: m.index, end: m.index + m[0].length })
  return out
}
function sentenceAround(text: string, at: number): [number, number] {
  const ends = /[.!?…]+[»«"”“’')\]]*(?=\s|$)/g
  let start = 0
  for (const m of text.matchAll(ends)) {
    const end = m.index + m[0].length
    if (end > at) return [start, end]
    start = end
  }
  return [start, text.length]
}

function loadSize() {
  try { const v = Number(localStorage.getItem('abw-readalong-size')); return SIZES.includes(v) ? v : 18 } catch { return 18 }
}

/** Aktuelles Wort: das letzte gemeldete, dessen Zeit erreicht ist (die Position läuft seit der letzten Meldung weiter). */
function useWord(st: PlayerState) {
  const [now, setNow] = useState(() => Date.now())
  useEffect(() => {
    if (!st.playing) return
    const id = setInterval(() => setNow(Date.now()), 60)
    return () => clearInterval(id)
  }, [st.playing])
  const pos = st.positionMs + (st.playing ? Math.max(0, Math.min(2000, now - st.positionAt)) * st.speed : 0)
  const words = st.readAlong?.words ?? []
  let cur: [number, number, number, number] | null = null, next: [number, number, number, number] | null = null
  for (const w of words) { if (w[0] <= pos + 80) cur = w; else { next = w; break } }
  // Weit hinter der Stelle (Lücke, nicht zugeordneter Text): kein Wort hervorheben, nur den Abschnitt
  const stale = cur ? pos - cur[0] > 6000 : true
  // Wie weit das aktuelle Wort gesprochen ist (0 bis 1), für die Welle
  const frac = cur && next && next[0] > cur[0] ? Math.max(0, Math.min(1, (pos + 80 - cur[0]) / (next[0] - cur[0]))) : 0.5
  return { cur, stale, frac }
}

export function ReadAlongView({ st, onClose }: { st: PlayerState; onClose: () => void }) {
  const ra = st.readAlong
  const bookId = st.bookId ?? 0
  const [sections, setSections] = useState<Record<number, Section>>({})
  const [shown, setShown] = useState<number | null>(null)
  const [size, setSize] = useState(loadSize)
  const [models, setModels] = useState(false)
  const [follow, setFollow] = useState(true)
  const [picked, setPicked] = useState<{ section: number; offset: number } | null>(null)
  const scroller = useRef<HTMLDivElement>(null)
  const mark = useRef<HTMLElement>(null)
  const userScroll = useRef(0)
  const { cur, stale, frac } = useWord(st)
  const [palette, setPalette] = useState(loadPalette)
  const [paletteOpen, setPaletteOpen] = useState(false)
  const [note, setNote] = useState<{ section: number; offset: number; quote: string } | null>(null)
  const [canTranslate, setCanTranslate] = useState(false)
  const [translating, setTranslating] = useState<string | null>(null)
  useEffect(() => {
    api<{ enabled: boolean }>('/player/translate').then(r => setCanTranslate(r.enabled)).catch(() => setCanTranslate(false))
  }, [])
  const choose = (name: PaletteName) => {
    setPalette(name)
    try { localStorage.setItem('abw-readalong-colors', name) } catch { /* nur für diese Sitzung */ }
  }
  const tone = colors(palette)
  // Nach einem Tipp in den Text: Auswahl nach ein paar Sekunden wieder weg
  useEffect(() => {
    if (!picked || note) return
    const id = setTimeout(() => setPicked(null), 6000)
    return () => clearTimeout(id)
  }, [picked, note])

  // Solange die Ansicht offen ist, bei der App angemeldet bleiben (auch nach Neuladen oder Rückkehr in die App)
  useEffect(() => {
    if (!bookId) return
    readAlongCommand({ action: 'readAlong', bookId, on: true })
    const id = setInterval(() => { if (!document.hidden) readAlongCommand({ action: 'readAlong', bookId, on: true }) }, 3000)
    return () => { clearInterval(id); readAlongCommand({ action: 'readAlong', bookId, on: false }) }
  }, [bookId])
  useEffect(() => { setSections({}); setShown(null) }, [bookId])

  const section = cur ? cur[1] : shown
  useEffect(() => { if (cur && cur[1] !== shown) setShown(cur[1]) }, [cur, shown])
  // Abschnitt (und den nächsten) aus der App holen
  const ready = ra?.open && ra.bookId === bookId && (ra.sections ?? 0) > 0
  useEffect(() => {
    if (!ready || section == null) return
    for (const i of [section, section + 1]) {
      if (i >= (ra?.sections ?? 0) || sections[i]) continue
      readAlongText(i).then(r => {
        if (r.bookId === bookId && r.text != null) setSections(s => ({ ...s, [i]: { title: r.title ?? '', text: r.text ?? '' } }))
      }).catch(() => { /* nächste Meldung versucht es wieder */ })
    }
  }, [ready, section, sections, ra?.sections, bookId])

  // Mitscrollen, ausser kurz nachdem selbst gescrollt wurde
  // Beim Öffnen und in einem neuen Abschnitt sofort an die Stelle, danach sanft
  const placed = useRef<number | null>(null)
  useEffect(() => {
    if (!follow || !mark.current || Date.now() - userScroll.current < 6000) return
    const jump = placed.current !== section
    placed.current = section
    mark.current.scrollIntoView({ block: 'center', behavior: jump ? 'auto' : 'smooth' })
  }, [cur, follow, section, sections])
  // Nur eigenes Wischen zählt; das automatische Mitscrollen löst ebenfalls Scroll-Ereignisse aus
  const touched = useRef(0)
  const onScroll = () => {
    if (!mark.current || !scroller.current || Date.now() - touched.current > 1500) return
    userScroll.current = Date.now()
    const r = mark.current.getBoundingClientRect(), box = scroller.current.getBoundingClientRect()
    if (r.bottom < box.top || r.top > box.bottom) setFollow(false)
  }
  const touch = () => { touched.current = Date.now() }

  const text = section != null ? sections[section] : undefined
  const paragraphs = useMemo(() => {
    if (!text) return []
    const out: { start: number; text: string }[] = []
    let k = 0
    for (const p of text.text.split('\n')) { out.push({ start: k, text: p }); k += p.length + 1 }
    return out
  }, [text])

  const pick = (e: React.MouseEvent) => {
    if (section == null) return
    const doc = document as Document & { caretRangeFromPoint?: (x: number, y: number) => Range | null }
    const range = doc.caretRangeFromPoint?.(e.clientX, e.clientY)
    const node = range?.startContainer
    const el = node?.parentElement?.closest('[data-at]') as HTMLElement | null
    if (!range || !el) return
    setPicked({ section, offset: Number(el.dataset.at) + range.startOffset })
  }
  const jump = () => {
    if (!picked) return
    readAlongCommand({ action: 'readAlongSeek', ...picked })
    setPicked(null)
    setFollow(true)
    userScroll.current = 0
  }
  /** Der Satz an der gewählten Stelle, als Zitat für die Notiz. */
  const quoteAt = (offset: number) => {
    const p = paragraphs.find(x => offset >= x.start && offset <= x.start + x.text.length)
    if (!p) return ''
    const [a, b] = sentenceAround(p.text, offset - p.start)
    return p.text.slice(a, b).trim()
  }
  const startNote = () => {
    if (!picked) return
    setNote({ ...picked, quote: quoteAt(picked.offset) })
  }
  const startTranslate = () => {
    if (picked) setTranslating(quoteAt(picked.offset))
  }
  const resize = (dir: number) => {
    const v = SIZES[Math.max(0, Math.min(SIZES.length - 1, SIZES.indexOf(size) + dir))]
    setSize(v)
    try { localStorage.setItem('abw-readalong-size', String(v)) } catch { /* nur für diese Sitzung */ }
  }

  const status = statusText(ra, st)
  const needModel = ra?.supported && ra.installed.length === 0
  return (
    <div className="fixed inset-0 z-[60] flex flex-col bg-bg anim-player" role="dialog" aria-modal="true" aria-label={t('Mitlesen')}
      style={{ paddingTop: 'env(safe-area-inset-top, 0px)', paddingBottom: 'env(safe-area-inset-bottom, 0px)' }}>
      <div className="mx-auto flex h-14 w-full max-w-2xl shrink-0 items-center gap-1 px-3">
        <button type="button" onClick={onClose} aria-label={t('Mitlesen schliessen')} className="grid h-11 w-11 place-items-center rounded-full text-muted hover:text-text"><ChevronDown size={24} aria-hidden /></button>
        <div className="min-w-0 flex-1 text-center">
          <p className="truncate text-sm font-medium">{text?.title || st.title}</p>
          <p className="truncate text-xs text-muted">{t('Mitlesen')}{ra?.ahead ? ` · ${t('{{n}} s voraus erkannt', { n: Math.round(ra.ahead / 1000) })}` : ''}</p>
        </div>
        <button type="button" onClick={() => resize(-1)} aria-label={t('Schrift kleiner')} className="grid h-11 w-10 place-items-center rounded-full text-muted hover:text-text"><AArrowDown size={20} aria-hidden /></button>
        <button type="button" onClick={() => resize(1)} aria-label={t('Schrift grösser')} className="grid h-11 w-10 place-items-center rounded-full text-muted hover:text-text"><AArrowUp size={20} aria-hidden /></button>
        <button type="button" onClick={() => setPaletteOpen(true)} aria-label={t('Farben')} className="grid h-11 w-10 place-items-center rounded-full text-muted hover:text-text"><Palette size={20} aria-hidden /></button>
        <button type="button" onClick={() => setModels(true)} aria-label={t('Spracherkennung')} className="grid h-11 w-10 place-items-center rounded-full text-muted hover:text-text"><Settings2 size={20} aria-hidden /></button>
      </div>

      <div ref={scroller} onScroll={onScroll} onTouchMove={touch} onWheel={touch} onPointerDown={touch} className="min-h-0 flex-1 overflow-y-auto">
        <div className="mx-auto max-w-2xl px-5 pb-10 pt-2" style={{ fontSize: size, lineHeight: 1.65 }} onClick={pick}>
          {needModel ? <ModelPicker ra={ra!} intro /> : !text ? (
            <p className="py-16 text-center text-base text-muted">{status ?? t('Text wird geladen …')}</p>
          ) : paragraphs.map((p, i) => {
            const here = cur && !stale && cur[1] === section && cur[2] >= p.start && cur[2] < p.start + p.text.length + 1
            if (!here) return <p key={i} data-at={p.start} className="mb-4 text-text/80">{p.text}</p>
            return <Spoken key={i} start={p.start} text={p.text} at={cur![2] - p.start} frac={frac} tone={tone} mark={mark} />
          })}
        </div>
      </div>

      <div className="mx-auto w-full max-w-2xl shrink-0 border-t border-line px-5 pb-3 pt-2">
        {status && text && <p className="mb-1 text-center text-xs text-muted" role="status">{status}</p>}
        <div className="flex h-10 items-center justify-center gap-2">
          {picked && (
            <button type="button" onClick={jump} className="anim-rise inline-flex h-9 items-center gap-2 rounded-full bg-accent px-4 text-sm font-medium text-on-accent">
              <Play size={15} aria-hidden />{t('Ab hier hören')}
            </button>
          )}
          {picked && (
            <button type="button" onClick={startNote} className="anim-rise inline-flex h-9 items-center gap-2 rounded-full bg-surface-2 px-4 text-sm">
              <NotebookPen size={15} aria-hidden />{t('Notiz')}
            </button>
          )}
          {picked && canTranslate && (
            <button type="button" onClick={startTranslate} className="anim-rise inline-flex h-9 items-center gap-2 rounded-full bg-surface-2 px-4 text-sm">
              <Languages size={15} aria-hidden />{t('Übersetzen')}
            </button>
          )}
          {!follow && !picked && (
            <button type="button" onClick={() => { userScroll.current = 0; setFollow(true); mark.current?.scrollIntoView({ block: 'center', behavior: 'smooth' }) }}
              className="anim-rise inline-flex h-9 items-center gap-2 rounded-full bg-surface-2 px-4 text-sm">
              <Crosshair size={15} aria-hidden />{t('Zur Stelle')}
            </button>
          )}
        </div>
        <Controls st={st} size="small" />
      </div>
      {translating !== null && <TranslateSheet quote={translating} onClose={() => { setTranslating(null); setPicked(null) }} />}
      {note && <NoteSheet bookId={bookId} note={note} fallbackMs={st.positionMs} onClose={() => { setNote(null); setPicked(null) }} />}
      {paletteOpen && (
        <Sheet title={t('Farben')} onClose={() => setPaletteOpen(false)}>
          <div className="flex flex-col gap-2 text-sm">
            {PALETTES.map(p => {
              const c = colors(p.name)
              return (
                <button key={p.name} type="button" onClick={() => choose(p.name)} aria-pressed={palette === p.name}
                  className={`flex items-center gap-3 rounded-xl border p-3 text-left ${palette === p.name ? 'border-accent' : 'border-line'}`}>
                  <span className="min-w-0 flex-1">
                    <span className="block font-medium">{t(p.label)}</span>
                    <span className="mt-1 block" style={{ color: c.sentence }}>
                      {t('Der Satz leuchtet,')}{' '}
                      <span style={{ color: mix(c.sentence, c.word, 0.5) }}>{t('das')}</span>{' '}
                      <span className="rounded" style={{ color: c.word, background: alpha(c.word, 0.16) }}>{t('Wort')}</span>{' '}
                      <span style={{ color: mix(c.sentence, c.word, 0.5) }}>{t('noch')}</span>{' '}{t('mehr.')}
                    </span>
                  </span>
                  {palette === p.name && <Check size={18} className="shrink-0 text-accent" aria-hidden />}
                </button>
              )
            })}
          </div>
        </Sheet>
      )}
      {models && ra && <Sheet title={t('Spracherkennung')} onClose={() => setModels(false)}><ModelPicker ra={ra} /></Sheet>}
    </div>
  )
}

/** Absatz mit dem gesprochenen Wort: der Satz in der hellen Farbstufe, die Wörter um das gesprochene herum gehen
 *  in einer Welle in die kräftige Stufe über. Die Welle wandert mit dem Fortschritt durch das Wort weiter. */
function Spoken({ start, text, at, frac, tone, mark }: {
  start: number; text: string; at: number; frac: number; tone: { sentence: string; word: string }
  mark: React.RefObject<HTMLElement | null>
}) {
  const words = useMemo(() => tokens(text), [text])
  const [from, to] = useMemo(() => sentenceAround(text, at), [text, at])
  let index = words.findIndex(w => w.end > at)
  if (index < 0) index = words.length - 1
  const center = index - 0.5 + frac
  const pieces: React.ReactNode[] = []
  let k = from
  const plain = (a: number, b: number) => { if (b > a) pieces.push(<span key={`g${a}`} data-at={start + a}>{text.slice(a, b)}</span>) }
  words.forEach((w, j) => {
    if (w.end <= from || w.start >= to) return
    plain(k, w.start)
    const d = Math.abs(j - center)
    const f = d < WAVE ? (1 + Math.cos(Math.PI * d / WAVE)) / 2 : 0
    pieces.push(
      <span key={w.start} ref={j === index ? mark : undefined} data-at={start + w.start} className="rounded-[0.2em]"
        style={{ color: f > 0 ? mix(tone.sentence, tone.word, f) : undefined, background: f > 0.05 ? alpha(tone.word, 0.26 * f * f) : undefined,
          transition: 'color 90ms linear, background-color 90ms linear' }}>
        {text.slice(w.start, w.end)}
      </span>)
    k = w.end
  })
  plain(k, to)
  return (
    <p className="mb-4">
      <span data-at={start} className="text-text/80">{text.slice(0, from)}</span>
      <span className="rounded-[0.25em] [box-decoration-break:clone] [-webkit-box-decoration-break:clone]"
        style={{ color: tone.sentence, background: alpha(tone.sentence, 0.08) }}>{pieces}</span>
      <span data-at={start + to} className="text-text/80">{text.slice(to)}</span>
    </p>
  )
}

/** Notiz zu einem Satz: Zitat, eigener Text, Hörposition der Stelle (sonst die aktuelle). */
function NoteSheet({ bookId, note, fallbackMs, onClose }: {
  bookId: number; note: { section: number; offset: number; quote: string }; fallbackMs: number; onClose: () => void
}) {
  const [text, setText] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const save = async () => {
    setBusy(true)
    setError(null)
    try {
      const at = await readAlongTime(note.section, note.offset)
      const ms = at >= 0 ? at : fallbackMs
      await api(`/player/book/${bookId}/notes`, { method: 'POST', body: JSON.stringify({ time: ms / 1000, quote: note.quote, text }) })
      onClose()
    } catch (e) {
      setError(e instanceof Error ? e.message : t('Speichern fehlgeschlagen'))
      setBusy(false)
    }
  }
  return (
    <Sheet title={t('Notiz')} onClose={onClose}>
      <div className="flex flex-col gap-3 text-sm">
        {note.quote && <blockquote className="border-l-2 border-accent pl-3 text-muted">{note.quote}</blockquote>}
        <textarea value={text} onChange={e => setText(e.target.value)} rows={4} maxLength={2000} autoFocus
          placeholder={t('Deine Notiz (freiwillig)')} className="w-full rounded-lg border border-line bg-surface px-3 py-2 text-base" />
        {error && <p className="text-xs text-bad" role="alert">{error}</p>}
        <p className="text-xs text-faint">{t('Erscheint unter «Lesezeichen & Notizen» und als Lesezeichen in Audiobookshelf.')}</p>
        <button type="button" onClick={save} disabled={busy} className="min-h-11 rounded-lg bg-accent px-4 font-medium text-on-accent disabled:opacity-60">
          {t('Notiz speichern')}
        </button>
      </div>
    </Sheet>
  )
}

/** Übersetzung eines Satzes in die Sprache der Oberfläche; Ton und Text des Buches bleiben, wie sie sind. */
function TranslateSheet({ quote, onClose }: { quote: string; onClose: () => void }) {
  const [out, setOut] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  useEffect(() => {
    let live = true
    api<{ translation: string }>('/player/translate', { method: 'POST', body: JSON.stringify({ text: quote, target: uiLang() }) })
      .then(r => { if (live) setOut(r.translation) })
      .catch(e => { if (live) setError(e instanceof Error ? e.message : t('Übersetzen fehlgeschlagen')) })
    return () => { live = false }
  }, [quote])
  return (
    <Sheet title={t('Übersetzung')} onClose={onClose}>
      <div className="flex flex-col gap-3 text-sm">
        <blockquote className="border-l-2 border-line pl-3 text-muted">{quote}</blockquote>
        {error ? <p className="text-bad" role="alert">{error}</p>
          : out === null ? <p className="inline-flex items-center gap-2 text-muted" role="status"><Loader2 size={15} className="animate-spin" aria-hidden />{t('Wird übersetzt …')}</p>
          : <p className="border-l-2 border-accent pl-3 text-base" lang={uiLang()}>{out}</p>}
      </div>
    </Sheet>
  )
}

function statusText(ra: ReadAlong | null, st: PlayerState): string | null {
  if (!ra) return t('Diese App-Version kann noch nicht mitlesen. Bitte die App aktualisieren.')
  if (!ra.supported) return t('Dieses Gerät kann die Spracherkennung nicht ausführen (der Prozessor ist zu alt).')
  switch (ra.status) {
    case 'text': return t('E-Book wird geladen …')
    case 'model': return t('Zuerst ein Sprachmodell laden (Zahnrad oben rechts).')
    case 'notPlaying': return st.loading ? t('Buch wird geladen …') : t('Wiedergabe starten, um mitzulesen.')
    case 'waiting': case 'working': return t('Diese Stelle wird gerade erkannt …')
    case 'missing': return t('Diese Stelle steht nicht im E-Book (z. B. Ansage, Vorwort oder Nachwort).')
    case 'error': return ra.message || t('Mitlesen fehlgeschlagen')
    default: return null
  }
}

function ModelPicker({ ra, intro }: { ra: ReadAlong; intro?: boolean }) {
  return (
    <div className="flex flex-col gap-3 text-sm" onClick={e => e.stopPropagation()}>
      {intro && <h2 className="font-[family-name:var(--font-display)] text-lg font-bold">{t('Mitlesen einrichten')}</h2>}
      <p className="text-muted">{t('Die App erkennt das Gesprochene selbst und sucht es im E-Book. Das geschieht nur auf diesem Gerät, ohne Server und ohne Internet. Dafür braucht sie einmal ein Sprachmodell.')}</p>
      {MODELS.map(m => {
        const have = ra.installed.includes(m.name)
        const active = have && ra.model === m.name
        const loading = ra.downloading === m.name
        return (
          <div key={m.name} className={`flex items-center gap-3 rounded-xl border p-3 ${active ? 'border-accent' : 'border-line'}`}>
            <button type="button" disabled={!have} onClick={() => readAlongCommand({ action: 'readAlongModel', model: m.name, op: 'use' })} className="min-w-0 flex-1 text-left disabled:cursor-default">
              <p className="font-medium">{t(m.label)} · {m.mb} MB{active ? ` · ${t('aktiv')}` : ''}</p>
              <p className="text-xs text-muted">{t(m.hint)}</p>
            </button>
            {loading ? <span className="tabular text-xs text-muted">{ra.downloadPercent} %</span>
              : have ? (
                <button type="button" onClick={() => readAlongCommand({ action: 'readAlongModel', model: m.name, op: 'delete' })} aria-label={t('Modell löschen')}
                  className="grid h-10 w-10 place-items-center rounded-full text-muted hover:text-bad"><Trash size={17} aria-hidden /></button>
              ) : (
                <button type="button" disabled={!!ra.downloading} onClick={() => readAlongCommand({ action: 'readAlongModel', model: m.name, op: 'download' })}
                  className="inline-flex h-9 items-center gap-1.5 rounded-full bg-surface-2 px-3 text-sm disabled:opacity-50"><Download size={15} aria-hidden />{t('Laden')}</button>
              )}
          </div>
        )
      })}
      {ra.message && !ra.downloading && <p className="text-xs text-bad">{ra.message}</p>}
      <p className="text-xs text-muted">{t('Das Modell wird von Hugging Face geladen und geprüft. Mitlesen klappt bei Hörbüchern, die genau dem E-Book folgen.')}</p>
    </div>
  )
}
