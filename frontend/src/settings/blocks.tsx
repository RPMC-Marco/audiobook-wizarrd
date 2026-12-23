import { useEffect, useRef, useState, type ReactNode } from 'react'
import { createPortal } from 'react-dom'
import { Link, useLocation } from 'react-router-dom'
import { ChevronDown, ChevronLeft, ChevronRight, Loader2, Save, Undo2 } from 'lucide-react'
import { t } from '../i18n'

/** Bausteine aller Einstellungsseiten: eine Zeile je Einstellung (Name und Wirkung links, Bedienelement rechts),
 *  Karten je Thema, Schalter speichern sofort, Textfelder über die Speichern-Leiste. */

export type Tone = 'ok' | 'warn' | 'bad' | 'load' | 'off'
const TONE: Record<Tone, string> = { ok: 'var(--ok)', warn: 'var(--warn)', bad: 'var(--bad)', load: 'var(--load)', off: 'var(--faint)' }

export function Pill({ tone = 'off', children }: { tone?: Tone; children: ReactNode }) {
  const c = TONE[tone]
  return <span className="inline-flex shrink-0 items-center whitespace-nowrap rounded-full px-2.5 text-xs font-semibold leading-6"
    style={{ color: tone === 'off' ? 'var(--muted)' : c, background: tone === 'off' ? 'var(--surface-2)' : `color-mix(in srgb, ${c} 13%, transparent)` }}>{children}</span>
}

export function Dot({ tone = 'off' }: { tone?: Tone }) {
  return <span className="h-2.5 w-2.5 shrink-0 rounded-full" style={{ background: TONE[tone] }} aria-hidden />
}

/** Woher ein Wert kommt: gespeichert, aus der Datei .env oder Standard. */
export function Origin({ source }: { source?: 'db' | 'env' | 'default' }) {
  if (!source) return null
  const text = source === 'env' ? t('aus .env') : source === 'db' ? t('geändert') : t('Standard')
  return <span className="ml-1.5 rounded-md border border-line px-1.5 align-[1px] text-[0.6875rem] font-semibold text-faint"
    title={source === 'env' ? t('Kommt aus der Datei .env. Speichern hier überschreibt ihn.') : undefined}>{text}</span>
}

/** Schalter; «paused» zeigt einen eingeschalteten Schalter gedämpft, solange die Automatik pausiert. */
export function Toggle({ on, onChange, label, disabled, paused }: { on: boolean; onChange: (v: boolean) => void; label: string; disabled?: boolean; paused?: boolean }) {
  return (
    <button type="button" role="switch" aria-checked={on} aria-label={label} disabled={disabled} onClick={() => onChange(!on)}
      className={`relative h-6 w-11 shrink-0 rounded-full transition-colors duration-150 disabled:opacity-45 ${on ? (paused ? 'bg-[color:var(--warn)]/60' : 'bg-accent-strong') : 'bg-surface-2 ring-1 ring-line'}`}>
      <span className={`absolute left-0.5 top-0.5 h-5 w-5 rounded-full bg-white shadow transition-transform duration-150 ${on ? 'translate-x-5' : ''}`} />
    </button>
  )
}

/** Karte eines Themas. Mit id als Sprungziel: /pfad#id scrollt hierher und hebt die Karte kurz hervor. */
export function Card({ id, title, hint, right, children }: { id?: string; title?: ReactNode; hint?: ReactNode; right?: ReactNode; children?: ReactNode }) {
  const flash = useFlash(id)
  return (
    <section id={id} className={`scroll-mt-20 overflow-hidden rounded-2xl border bg-surface transition-shadow duration-300 ${flash ? 'border-accent shadow-[0_0_0_2px_var(--accent)]' : 'border-line'}`}>
      {(title || right) && (
        <div className="flex items-start gap-3 px-4 pb-3 pt-4">
          <div className="min-w-0 flex-1">
            {title && <h2 className="text-base font-semibold">{title}</h2>}
            {hint && <div className="mt-0.5 text-sm text-muted">{hint}</div>}
          </div>
          {right}
        </div>
      )}
      {children}
    </section>
  )
}

/** Sprungziel aus der Adresse (#id): einmal hinscrollen und kurz hervorheben. */
function useFlash(id?: string) {
  const { hash } = useLocation()
  const [on, setOn] = useState(false)
  useEffect(() => {
    if (!id || hash !== `#${id}`) return
    const el = document.getElementById(id)
    el?.scrollIntoView({ behavior: 'smooth', block: 'start' })
    setOn(true)
    const tm = setTimeout(() => setOn(false), 1800)
    return () => clearTimeout(tm)
  }, [id, hash])
  return on
}

const rowBox = 'flex min-h-14 w-full items-center gap-3 border-t border-line px-4 py-2.5 text-left'

/** Eine Zeile: Name und kurze Wirkung links, rechts Wert oder Bedienelement. Mit onClick oder to als Ganzes antippbar. */
export function Row({ title, hint, children, onClick, to, chevron }: { title: ReactNode; hint?: ReactNode; children?: ReactNode; onClick?: () => void; to?: string; chevron?: boolean }) {
  const body = <>
    <span className="flex min-w-0 flex-1 flex-col">
      <span className="text-sm font-medium">{title}</span>
      {hint && <span className="text-xs text-muted">{hint}</span>}
    </span>
    {children}
    {(onClick || to || chevron) && <ChevronRight size={16} aria-hidden className="shrink-0 text-faint" />}
  </>
  if (to) return <Link to={to} className={`${rowBox} hover:bg-surface-2`}>{body}</Link>
  if (onClick) return <button type="button" onClick={onClick} className={`${rowBox} hover:bg-surface-2`}>{body}</button>
  return <div className={rowBox}>{body}</div>
}

export function SwitchRow({ label, hint, on, onChange, disabled, paused }: { label: string; hint?: ReactNode; on: boolean; onChange: (v: boolean) => void; disabled?: boolean; paused?: boolean }) {
  return <Row title={label} hint={hint}><Toggle on={on} onChange={onChange} label={label} disabled={disabled} paused={paused} /></Row>
}

/** Zeile mit Auswahl, Zahl oder Textfeld rechts. */
export function FieldRow({ label, hint, origin, htmlFor, children }: { label: string; hint?: ReactNode; origin?: 'db' | 'env' | 'default'; htmlFor?: string; children: ReactNode }) {
  return (
    <div className={`${rowBox} flex-wrap`}>
      <span className="flex min-w-0 flex-1 basis-48 flex-col">
        <label htmlFor={htmlFor} className="text-sm font-medium">{label}<Origin source={origin} /></label>
        {hint && <span className="text-xs text-muted">{hint}</span>}
      </span>
      {children}
    </div>
  )
}

export const selectClass = 'min-h-9 max-w-full rounded-lg border border-line bg-bg px-2 text-sm'

/** Verbindung zu einem Dienst: Statuspunkt, Name, Stand. Ein Tipp öffnet Zugang und Test. */
export function ServiceRow({ tone, title, hint, onClick }: { tone: Tone; title: string; hint: string; onClick: () => void }) {
  return (
    <button type="button" onClick={onClick} className={`${rowBox} hover:bg-surface-2`}>
      <Dot tone={tone} />
      <span className="flex min-w-0 flex-1 flex-col"><span className="text-sm font-medium">{title}</span><span className="text-xs text-muted">{hint}</span></span>
      <ChevronRight size={16} aria-hidden className="shrink-0 text-faint" />
    </button>
  )
}

/** Aufklappbarer Teil einer Karte, etwa eine Liste oder ein Werkzeug. */
export function More({ label, children, startOpen }: { label: ReactNode; children: ReactNode; startOpen?: boolean }) {
  const [open, setOpen] = useState(!!startOpen)
  return (
    <div className="border-t border-dashed border-line">
      <button type="button" onClick={() => setOpen(!open)} aria-expanded={open}
        className="flex min-h-11 w-full items-center gap-1.5 px-4 text-left text-sm font-semibold text-accent hover:bg-surface-2">
        {open ? <ChevronDown size={16} aria-hidden /> : <ChevronRight size={16} aria-hidden />}{label}
      </button>
      {open && <div className="px-4 pb-4">{children}</div>}
    </div>
  )
}

/** Hinweis auf eine fehlende Voraussetzung, mit Knopf oder Link zum Beheben. */
export function Need({ children, action }: { children: ReactNode; action?: ReactNode }) {
  return (
    <div className="flex flex-wrap items-center gap-2 border-t border-line px-4 py-2.5 text-sm" style={{ color: 'var(--warn)', background: 'color-mix(in srgb, var(--warn) 7%, transparent)' }}>
      <span className="min-w-0 flex-1">{children}</span>{action}
    </div>
  )
}

/** Feste Leiste unten, sobald ein Textfeld geändert ist. */
export function SaveBar({ dirty, busy, msg, onSave, onReset, label = t('Änderungen speichern'), disabled }: {
  dirty: boolean; busy?: boolean; msg?: { ok: boolean; text: string } | null; onSave: () => void; onReset?: () => void; label?: string; disabled?: boolean
}) {
  if (!dirty) return msg ? <p role="status" className={`mt-3 text-sm ${msg.ok ? 'text-muted' : 'text-bad'}`}>{msg.text}</p> : null
  return (
    <div className="sticky bottom-2 z-10 mt-4 flex flex-wrap items-center gap-2 rounded-xl border border-line bg-surface-2 px-3 py-2 shadow-[var(--shadow)]">
      <span role="status" className={`min-w-0 flex-1 text-sm font-semibold ${msg && !msg.ok ? 'text-bad' : 'text-warn'}`}>{msg && !msg.ok ? msg.text : t('Noch nicht gespeichert')}</span>
      {onReset && <button type="button" onClick={onReset} disabled={busy} className="inline-flex min-h-9 items-center gap-1.5 rounded-lg px-3 text-sm font-medium text-muted hover:text-text"><Undo2 size={15} aria-hidden />{t('Verwerfen')}</button>}
      <button type="button" onClick={onSave} disabled={busy || disabled}
        className="inline-flex min-h-9 items-center gap-1.5 rounded-lg bg-accent-strong px-3.5 text-sm font-semibold text-on-accent hover:brightness-110 disabled:opacity-45">
        {busy ? <Loader2 size={15} className="animate-spin" aria-hidden /> : <Save size={15} aria-hidden />}{label}
      </button>
    </div>
  )
}

// ---------- «Gespeichert» ----------
let showSaved: ((text: string) => void) | null = null

/** Kurzer Hinweis unten, etwa nach einem Schalter. */
export function saved(text = t('Gespeichert')) { showSaved?.(text) }

export function SavedHost() {
  const [text, setText] = useState<string | null>(null)
  const timer = useRef<ReturnType<typeof setTimeout>>(undefined)
  useEffect(() => {
    showSaved = tx => { setText(tx); clearTimeout(timer.current); timer.current = setTimeout(() => setText(null), 1600) }
    return () => { showSaved = null }
  }, [])
  if (!text) return null
  return createPortal(<div role="status" className="pointer-events-none fixed bottom-24 left-1/2 z-[85] -translate-x-1/2 rounded-full bg-text px-4 py-1.5 text-sm font-semibold text-bg shadow-[var(--shadow)] lg:bottom-8">{text}</div>, document.body)
}

/** Am Handy über jeder Seite der Verwaltung: zurück zur Startseite der Verwaltung (dort stehen die Themen). */
export function BackToAdmin() {
  return (
    <Link to="/verwaltung" className="-mt-2 mb-1 inline-flex min-h-10 items-center gap-1 text-sm text-accent hover:underline lg:hidden">
      <ChevronLeft size={16} aria-hidden />{t('Verwaltung')}
    </Link>
  )
}

/** Spalte der Karten einer Themenseite. */
export function Stack({ children }: { children: ReactNode }) {
  return <div className="mx-auto flex max-w-4xl flex-col gap-5">{children}</div>
}

/** Überschrift einer Gruppe von Karten. */
export function GroupLabel({ children }: { children: ReactNode }) {
  return <h2 className="-mb-2 mt-2 px-1 text-[0.6875rem] font-semibold uppercase tracking-[0.08em] text-faint">{children}</h2>
}
