import { useEffect, useState } from 'react'
import { Loader2, Mic, Square, Volume2 } from 'lucide-react'
import { api } from './api'
import { getState, toggle } from './player/store'
import { t } from './i18n'

/** Sprecher haben eine eigene Optik (Türkis, runde Gesichter, Pegel statt Sterne), damit niemand meint, das Buch zu bewerten. */
export interface VoiceQuestion { name: string; stars: number | null; asks: number; last: boolean; book_id: number; followed?: boolean; title?: string }
export interface VoiceReply { stars?: number; muted?: boolean; follow?: boolean }

export const levelWord = (n: number) => [t('Stört mich'), t('Geht so'), t('In Ordnung'), t('Höre ich gern'), t('Lieblingsstimme')][n - 1] ?? ''
const initials = (name: string) => { const p = name.split(/\s+/); return ((p[0]?.[0] ?? '') + (p.length > 1 ? p[p.length - 1][0] : '')).toUpperCase() }

export function VoiceFace({ name, big }: { name: string; big?: boolean }) {
  return (
    <span aria-hidden className={`grid shrink-0 place-items-center rounded-full bg-voice-bg font-semibold text-voice ${big ? 'h-32 w-32 border-4 border-voice font-[family-name:var(--font-display)] text-5xl' : 'h-11 w-11 text-sm'}`}>
      {initials(name)}
    </span>
  )
}

/** Pegel 1 bis 5 zum Antippen. */
export function VoiceLevels({ value, onPick, label, small }: { value: number | null; onPick: (n: number) => void; label: string; small?: boolean }) {
  return (
    <div role="radiogroup" aria-label={label} className={`flex items-end ${small ? 'gap-0.5' : 'gap-2'}`}>
      {[1, 2, 3, 4, 5].map(n => (
        <button key={n} type="button" role="radio" aria-checked={value === n} aria-label={levelWord(n)} title={levelWord(n)} onClick={() => onPick(n)}
          className={`flex items-end justify-center ${small ? 'h-11 w-7 pb-2' : 'h-24 w-12'}`}>
          <span className={`block border-2 transition-colors ${small ? 'w-2.5 rounded-[3px]' : 'w-full rounded-lg'} ${value && n <= value ? 'border-voice bg-voice' : 'border-faint'}`}
            style={{ height: small ? 7 + n * 4 : 16 + n * 16 }} />
        </button>
      ))}
    </div>
  )
}

/** Die Frage nach der Stimme: im Player als ganzer Bildschirm, unter «Bewerten» als Karte. */
export function VoiceAsk({ q, onAnswer, titleId }: { q: VoiceQuestion; onAnswer: (r: VoiceReply) => void; titleId?: string }) {
  const [stars, setStars] = useState<number | null>(q.stars)
  const [follow, setFollow] = useState(false)
  const again = q.asks > 0 && q.stars !== null
  return (
    <div className="flex w-full max-w-md flex-col items-center gap-5 text-center">
      <p className="inline-flex items-center gap-2 rounded-full bg-voice px-4 py-1.5 text-sm font-semibold text-on-voice"><Mic size={16} aria-hidden />{t('Stimme, nicht das Buch')}</p>
      <VoiceFace name={q.name} big />
      <div>
        <h2 id={titleId} className="font-[family-name:var(--font-display)] text-2xl font-bold">{q.name}</h2>
        <p className="mt-1 text-sm">{again ? t('Bist du dir noch sicher? Bisher: {{v0}}', { v0: levelWord(q.stars!) }) : t('Wie gern hörst du dieser Stimme zu?')}</p>
      </div>
      <VoiceLevels value={stars} onPick={setStars} label={t('Stimme von {{v0}} bewerten', { v0: q.name })} />
      <p aria-live="polite" className="min-h-7 font-[family-name:var(--font-display)] text-lg font-semibold text-voice">{stars ? levelWord(stars) : ''}</p>
      {stars === 5 && !q.followed && (
        <label className="flex min-h-11 items-center gap-3 text-left text-sm">
          <input type="checkbox" checked={follow} onChange={e => setFollow(e.target.checked)} className="h-5 w-5 accent-[var(--voice)]" />
          {t('Neue Hörbücher mit dieser Stimme melden')}
        </label>
      )}
      <button type="button" disabled={!stars} onClick={() => onAnswer({ stars: stars!, ...(follow && stars === 5 ? { follow: true } : {}) })}
        className="min-h-12 rounded-xl bg-voice px-7 font-semibold text-on-voice disabled:opacity-50">{again && stars === q.stars ? t('Ja, bleibt so') : t('Stimme speichern')}</button>
      <div className="flex flex-wrap justify-center gap-x-2">
        <button type="button" onClick={() => onAnswer({})} className="min-h-11 px-3 text-sm underline-offset-4 hover:underline">{t('Jetzt nicht')}</button>
        {!q.last && <button type="button" onClick={() => onAnswer({ muted: true, ...(stars && stars !== q.stars ? { stars } : {}) })} className="min-h-11 px-3 text-sm underline-offset-4 hover:underline">{t('Bei dieser Stimme nicht mehr fragen')}</button>}
      </div>
      {q.last && <p className="text-xs">{t('Das ist die letzte Frage zu dieser Stimme.')}</p>}
    </div>
  )
}

// ---------- Hörprobe ----------

let audio: HTMLAudioElement | null = null
let release: (() => void) | null = null
function stopSample() { audio?.pause(); audio = null; release?.(); release = null }

/** Hörprobe von Audible (asin) oder aus dem eigenen Bestand (src). Es spielt immer nur eine, ein laufendes Hörbuch wird
 *  dafür angehalten. Im Hörverlauf erscheint nichts. */
export function SampleButton({ asin, lang, src, title }: { asin?: string; lang?: string; src?: string; title: string }) {
  const [state, setState] = useState<'idle' | 'loading' | 'playing' | 'none'>('idle')
  useEffect(() => () => { if (state !== 'idle' && state !== 'none') stopSample() }, [state])
  const run = async () => {
    if (state === 'playing' || state === 'loading') { stopSample(); return }
    stopSample()
    // Sofort im Tipp anlegen, sonst sperren Handys das Abspielen
    const el = new Audio()
    audio = el
    release = () => setState('idle')
    setState('loading')
    try {
      const url = src ?? (await api<{ url: string }>(`/discover/sample?asin=${encodeURIComponent(asin ?? '')}&lang=${lang}`)).url
      if (audio !== el) return
      if (getState().playing) toggle()
      el.src = url
      el.onended = () => { if (audio === el) stopSample() }
      await el.play()
      if (audio === el) setState('playing')
    } catch {
      if (audio === el) { release = null; stopSample(); setState('none') }
    }
  }
  return (
    <button type="button" onClick={run} disabled={state === 'none'} aria-label={state === 'playing' ? t('Hörprobe von {{v0}} stoppen', { v0: title }) : t('Hörprobe von {{v0}} abspielen', { v0: title })}
      className="inline-flex min-h-11 items-center justify-center gap-1.5 rounded-lg border border-line px-3 text-sm text-voice hover:border-voice disabled:text-faint">
      {state === 'loading' ? <Loader2 size={15} aria-hidden className="animate-spin" /> : state === 'playing' ? <Square size={14} aria-hidden fill="currentColor" /> : <Volume2 size={15} aria-hidden />}
      {state === 'none' ? t('Keine Hörprobe') : state === 'playing' ? t('Stoppen') : t('Hörprobe')}
    </button>
  )
}
