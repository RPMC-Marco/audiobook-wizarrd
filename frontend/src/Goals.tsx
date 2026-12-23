import { createContext, useContext, useState, type ReactNode } from 'react'
import { createPortal } from 'react-dom'
import { Link } from 'react-router-dom'
import { CalendarCheck, Target, Trash2 } from 'lucide-react'
import { api, fmtDate, useData } from './api'
import { Cover, ErrorBox, roundBtn, rowBtn, type Look } from './ui'
import { Sheet } from './player/ui'
import { locale, t } from './i18n'

export interface Goal {
  kind: 'book' | 'series'; ref: number; title: string | null; target: string; days: number; done: boolean; overdue: boolean
  left_min: number; daily_min: number | null; today_min: number; books_left: number; cover: string | null; book_id: number | null
  pace_min: number | null; on_track: boolean
}
interface Goals { show: boolean; goals: Goal[] }

const hm = (min: number) => min >= 90 ? t('{{v0}} h', { v0: (Math.round(min / 6) / 10).toLocaleString(locale()) }) : t('{{v0}} min', { v0: min })

/** Nur wenn unter Einstellungen › Hören eingeschaltet (standardmässig aus). */
export function useGoals() {
  return useData<Goals>('/goals', 60000, true)
}

/** Karte auf «Hören»: je Ziel «heute 30 von 52 min» mit Balken, Rest und Zieldatum. */
export function GoalsCard() {
  const { data, reload } = useGoals()
  if (!data?.show || !data.goals.length) return null
  return (
    <section className="mb-8" aria-labelledby="goals-h">
      <h2 id="goals-h" className="mb-2 flex items-center gap-2 text-lg font-semibold"><Target size={18} aria-hidden className="text-accent" />{t('Tagespensum')}</h2>
      <ul className="overflow-hidden rounded-xl border border-line bg-surface">
        {data.goals.map(g => <GoalRow key={g.kind + g.ref} g={g} onChange={reload} />)}
      </ul>
    </section>
  )
}

function GoalRow({ g, onChange }: { g: Goal; onChange: () => void }) {
  const pct = g.daily_min ? Math.min(100, Math.round((g.today_min / g.daily_min) * 100)) : 100
  const reached = g.daily_min != null && g.today_min >= g.daily_min
  const link = g.kind === 'series' ? `/serie/${g.ref}` : null
  const remove = async () => { await api(`/goals/${g.kind}/${g.ref}`, { method: 'DELETE' }); onChange() }
  return (
    <li className="flex items-center gap-3 border-t border-line px-3 py-3 first:border-t-0">
      <Cover src={g.cover} alt={g.title ?? ''} className="w-[48px] shrink-0 rounded-md" />
      <div className="min-w-0 flex-1">
        <p className="truncate text-sm font-semibold">{link ? <Link to={link} className="hover:text-accent">{g.title}</Link> : g.title}</p>
        {g.done ? (
          <p className="text-xs" style={{ color: 'var(--ok)' }}>{t('Geschafft')}</p>
        ) : g.overdue ? (
          <p className="text-xs" style={{ color: 'var(--warn)' }}>{t('Ziel {{v0}} verpasst, noch {{v1}}', { v0: fmtDate(g.target), v1: hm(g.left_min) })}</p>
        ) : (
          <>
            <p className="tabular text-xs text-muted">
              {t('heute {{v0}} von {{v1}} min', { v0: g.today_min, v1: g.daily_min })}
              {' · '}{t('noch {{v0}} bis {{v1}}', { v0: hm(g.left_min), v1: fmtDate(g.target) })}
            </p>
            <span className="mt-1.5 block h-1.5 max-w-72 overflow-hidden rounded-full bg-surface-2">
              <span className="block h-full" style={{ width: `${pct}%`, background: reached ? 'var(--ok)' : 'var(--accent)' }} />
            </span>
            {g.pace_min != null && (
              <p className="mt-1 text-[0.6875rem] text-faint">{g.on_track ? t('Dein Tempo der letzten 30 Tage ({{v0}} min am Tag) reicht', { v0: g.pace_min })
                : t('Dein Tempo der letzten 30 Tage: {{v0}} min am Tag', { v0: g.pace_min })}</p>
            )}
          </>
        )}
      </div>
      <button type="button" onClick={remove} aria-label={t('Ziel für {{v0}} entfernen', { v0: g.title ?? '' })}
        className="grid h-10 w-10 shrink-0 place-items-center rounded-lg text-faint hover:text-text"><Trash2 size={16} aria-hidden /></button>
    </li>
  )
}

const GoalsCtx = createContext<{ data: Goals | null; reload: () => void }>({ data: null, reload: () => undefined })

/** Lädt die Ziele einmal für alle Knöpfe einer Seite (Serienseite mit vielen Bänden). */
export function GoalsProvider({ children }: { children: ReactNode }) {
  const { data, reload } = useData<Goals>('/goals')
  return <GoalsCtx.Provider value={{ data, reload }}>{children}</GoalsCtx.Provider>
}

/** Knopf «Zieldatum» für ein Buch oder eine Serie; nur sichtbar, wenn das Tagespensum eingeschaltet ist.
 *  Braucht einen GoalsProvider darüber. */
export function GoalButton({ kind, id, title, className = '', look = 'button' }: { kind: 'book' | 'series'; id: number; title: string; className?: string; look?: Look }) {
  const { data, reload } = useContext(GoalsCtx)
  const [open, setOpen] = useState(false)
  if (!data?.show) return null
  const mine = data.goals.find(g => g.kind === kind && g.ref === id)
  const text = mine ? t('Ziel: {{v0}}', { v0: fmtDate(mine.target) }) : t('Zieldatum')
  return (
    <>
      <button type="button" onClick={() => setOpen(true)} title={look === 'icon' ? text : undefined} aria-label={look === 'icon' ? text : undefined}
        className={look === 'icon' ? `${roundBtn} ${mine ? 'text-accent!' : ''}` : look === 'row' ? rowBtn : `inline-flex min-h-10 items-center gap-2 rounded-lg border border-line px-3 text-sm hover:border-accent ${className}`}>
        <CalendarCheck size={look === 'button' ? 15 : 20} aria-hidden className={look === 'row' && mine ? 'text-accent' : ''} />{look !== 'icon' && text}
      </button>
      {/* Ausserhalb eines Blatts, in dem der Knopf steht: sonst zöge ein Wisch beide mit */}
      {open && createPortal(<GoalSheet kind={kind} id={id} title={title} current={mine?.target} onClose={() => setOpen(false)} onSaved={reload} />, document.body)}
    </>
  )
}

export function GoalSheet({ kind, id, title, current, onClose, onSaved }: {
  kind: 'book' | 'series'; id: number; title: string; current?: string; onClose: () => void; onSaved: () => void
}) {
  const today = new Date()
  const iso = (d: Date) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`
  const [day, setDay] = useState(current ?? iso(new Date(today.getTime() + 14 * 86400000)))
  const [err, setErr] = useState<string | null>(null)
  const save = async () => {
    setErr(null)
    try { await api(`/goals/${kind}/${id}`, { method: 'PUT', body: JSON.stringify({ target: day }) }); onSaved(); onClose() } catch (e) { setErr((e as Error).message) }
  }
  const remove = async () => { await api(`/goals/${kind}/${id}`, { method: 'DELETE' }); onSaved(); onClose() }
  return (
    <Sheet title={t('Zieldatum')} onClose={onClose}>
      <p className="text-sm text-muted">{kind === 'series' ? t('Bis wann willst du die Serie «{{v0}}» fertig hören?', { v0: title }) : t('Bis wann willst du «{{v0}}» fertig hören?', { v0: title })}</p>
      <label className="mt-4 block text-sm">
        <span className="mb-1 block">{t('Fertig bis')}</span>
        <input type="date" value={day} min={iso(today)} onChange={e => setDay(e.target.value)} className="h-11 w-full rounded-lg border border-line bg-bg px-3 text-sm" />
      </label>
      <p className="mt-2 text-xs text-faint">{t('ABW rechnet aus, wie viele Minuten du dafür jeden Tag hören musst, und zeigt es auf «Hören».')}</p>
      {err && <ErrorBox message={err} plain />}
      <div className="mt-4 flex gap-2">
        <button type="button" onClick={save} disabled={!day} className="inline-flex h-11 flex-1 items-center justify-center rounded-lg bg-accent-strong text-sm font-semibold text-on-accent disabled:opacity-50">{t('Speichern')}</button>
        {current && <button type="button" onClick={remove} className="inline-flex h-11 items-center gap-2 rounded-lg border border-line px-4 text-sm"><Trash2 size={15} aria-hidden />{t('Entfernen')}</button>}
      </div>
    </Sheet>
  )
}
