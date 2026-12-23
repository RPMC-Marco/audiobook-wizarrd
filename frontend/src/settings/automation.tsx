import { useState, type ReactNode } from 'react'
import { Loader2, Play } from 'lucide-react'
import { api, fmtDateTime, useData } from '../api'
import { t } from '../i18n'
import { Card, Pill, Toggle, saved } from './blocks'

export interface Run { id: number; key: string; name: string; started: string; finished: string | null; status: string; message: string | null }
export interface Task { key: string; name: string; description: string; interval_min: number; running: boolean; queued: boolean; progress: string; last: Run | null; next: string | null }
export interface Tasks { tasks: Task[]; runs: Run[] }
export interface Gap { file: string; index: number; of: number; from: number | null; to: number | null; chapter?: string | null }
export interface Damaged {
  book_id: number; title: string; series: string | null; series_id: number | null; detail: string; download_state: string | null
  gaps?: Gap[]; files_only?: boolean
}
export interface UpdateStatus { available: boolean; current: string; latest: string | null; url: string | null; skipped: { version: string; at: string; url: string }[] }
export interface Auto {
  paused: boolean; min_free_gb: number; space: { name: string; free_gb: number; total_gb: number }[]
  auto_search: boolean; auto_import: boolean; auto_cleanup: boolean; auto_convert: boolean; auto_chapters: boolean; auto_embed: boolean
  auto_integrity: boolean; auto_upgrade: boolean; auto_asin: boolean; auto_libsplit: boolean; auto_abs_match: boolean; auto_abs_lists: boolean; auto_sab_history: boolean; auto_manual_import: boolean; auto_remove_originals: boolean; import_writable: boolean; update_check: boolean; update: UpdateStatus; asin: { checked: number; total: number; set: number; report: number }
  auto_ebook: boolean; auto_ebook_upcoming: boolean; auto_ebook_listening: boolean
  notify_ebook: boolean; auto_author_series: boolean; notify: boolean; notify_configured: boolean; import_enabled: boolean
  embed: { ok: number; failed: number; busy: number; open: number }; integrity: { total: number; checked: number; damaged: Damaged[] }
  batch: number; open: number; due: number; never: number; unsure: unknown[]
}
export type SwitchKey = 'auto_search' | 'auto_import' | 'auto_cleanup' | 'auto_convert' | 'auto_chapters' | 'auto_embed' | 'auto_integrity' | 'auto_upgrade' | 'auto_asin' | 'auto_libsplit' | 'auto_abs_match' | 'auto_abs_lists'
  | 'auto_ebook' | 'auto_ebook_upcoming' | 'auto_ebook_listening' | 'notify_ebook' | 'auto_author_series' | 'notify' | 'update_check' | 'auto_sab_history' | 'auto_manual_import' | 'auto_remove_originals'
type Change = Partial<Record<SwitchKey | 'paused', boolean>> | { min_free_gb: number } | { batch: number }

/** Schalter, die die Pause anhält (Meldungen und die Update-Prüfung laufen weiter). */
export const PAUSABLE = new Set<SwitchKey>(['auto_search', 'auto_import', 'auto_cleanup', 'auto_convert', 'auto_chapters', 'auto_embed', 'auto_integrity', 'auto_upgrade', 'auto_asin', 'auto_libsplit', 'auto_abs_match', 'auto_abs_lists', 'auto_ebook', 'auto_ebook_upcoming', 'auto_ebook_listening', 'auto_author_series', 'auto_sab_history', 'auto_manual_import', 'auto_remove_originals'])

export interface Automation { tasks: Tasks; auto: Auto; byKey: Map<string, Task>; set: (b: Change) => Promise<void>; run: (key: string) => Promise<void>; reload: () => void; err: string | null }

/** Aufgaben und Schalter der Automatik; null, solange noch nichts geladen ist. */
export function useAutomation(): { a: Automation | null; error: string | null; retry: () => void } {
  const tasks = useData<Tasks>('/tasks', 4000)
  const auto = useData<Auto>('/automation', 10000)
  const [err, setErr] = useState<string | null>(null)
  const set = async (body: Change) => {
    setErr(null)
    try { await api('/automation', { method: 'POST', body: JSON.stringify(body) }); auto.reload(); saved() } catch (e) { setErr((e as Error).message) }
  }
  const run = async (key: string) => {
    setErr(null)
    try { await api(`/tasks/${key}/run`, { method: 'POST' }); tasks.reload() } catch (e) { setErr((e as Error).message) }
  }
  const error = tasks.error && !tasks.data ? tasks.error : auto.error && !auto.data ? auto.error : null
  const retry = () => { tasks.reload(); auto.reload() }
  if (!tasks.data || !auto.data) return { a: null, error, retry }
  return { a: { tasks: tasks.data, auto: auto.data, byKey: new Map(tasks.data.tasks.map(x => [x.key, x])), set, run, reload: auto.reload, err }, error, retry }
}

export const every = (min: number) => min === 1 ? t('jede Minute') : min < 60 ? t('alle {{v0}} Minuten', { v0: min }) : min === 60 ? t('stündlich') : min < 1440 ? t('alle {{v0}} Stunden', { v0: min / 60 }) : t('täglich')
export const taskFailed = (task: Task | undefined) => !!task?.last && task.last.status === 'error' && !task.running

/** Letzter Lauf und Takt einer Aufgabe. */
export function RunLine({ task }: { task?: Task }) {
  if (!task) return null
  const color = task.running ? 'var(--load)' : !task.last ? 'var(--faint)' : task.last.status === 'ok' ? 'var(--ok)' : 'var(--bad)'
  const text = task.running ? t('Läuft') : task.queued ? t('Eingereiht') : !task.last ? t('Noch nie gelaufen')
    : `${task.last.status === 'ok' ? t('Erfolgreich') : t('Fehler')}, ${fmtDateTime(task.last.started)}`
  return (
    <div className="min-w-0 text-xs text-muted">
      <p className="truncate"><span style={{ color }} aria-hidden>● </span>{text}</p>
      <p className="truncate text-faint">{every(task.interval_min)}{task.next && !task.running ? ` · ${t('nächster')} ${fmtDateTime(task.next)}` : ''}</p>
    </div>
  )
}

export function RunButton({ task, run, compact }: { task?: Task; run: (k: string) => void; compact?: boolean }) {
  const busy = !task || task.running || task.queued
  const label = task?.running ? t('Läuft') : task?.queued ? t('Eingereiht') : t('Jetzt starten')
  return (
    <button type="button" onClick={() => task && run(task.key)} disabled={busy} aria-label={compact && task ? t('{{v0}} jetzt starten', { v0: task.name }) : undefined}
      className={`inline-flex shrink-0 items-center justify-center gap-1.5 rounded-lg border border-line text-sm font-semibold text-text hover:border-faint disabled:opacity-50 ${compact ? 'h-10 w-10 text-accent' : 'min-h-9 px-3'}`}>
      {task?.running ? <Loader2 size={14} aria-hidden className="animate-spin" /> : <Play size={14} aria-hidden />}{!compact && label}
    </button>
  )
}

/** Zustand einer Aufgabe in Worten. Ohne Schalter läuft sie immer. */
export function TaskState({ task, on, paused, always }: { task?: Task; on: boolean; paused: boolean; always?: boolean }) {
  if (task?.running) return <Pill tone="load">{t('Läuft gerade')}</Pill>
  if (taskFailed(task)) return <Pill tone="bad">{t('Fehler')}</Pill>
  if (paused) return <Pill tone="warn">{t('Pausiert')}</Pill>
  if (on) return <Pill tone="ok">{always ? t('Läuft immer') : t('Läuft selbständig')}</Pill>
  return <Pill>{t('Aus, nur von Hand')}</Pill>
}

/** Themenkarte einer Aufgabe: Schalter und Zustand oben, kurzer Satz zur Wirkung, Unteroptionen, Lauf und «Jetzt starten». */
export function TaskCard({ id, a, task, title, hint, sw, on, info, children, pausable = true }: {
  id?: string; a: Automation; task: string; title: string; hint?: ReactNode; sw?: SwitchKey; on?: boolean; info?: ReactNode; children?: ReactNode; pausable?: boolean
}) {
  const tk = a.byKey.get(task)
  const isOn = sw ? a.auto[sw] : on ?? true
  const paused = a.auto.paused && isOn && pausable && (!sw || PAUSABLE.has(sw))
  return (
    <Card id={id} title={title}
      hint={<span className="mt-0.5 flex flex-wrap items-center gap-x-2 gap-y-1"><TaskState task={tk} on={isOn} paused={paused} always={!sw && on === undefined} />{info && <span>{info}</span>}</span>}
      right={sw && <Toggle on={a.auto[sw]} paused={paused} label={t('{{v0}} automatisch', { v0: title })} onChange={v => a.set({ [sw]: v })} />}>
      {hint && <p className="px-4 pb-3 text-sm text-muted">{hint}</p>}
      {tk?.running && tk.progress && <p className="mx-4 mb-3 rounded-lg bg-surface-2 px-3 py-2 text-sm" aria-live="polite">{tk.progress}</p>}
      {taskFailed(tk) && tk?.last?.message && <p className="mx-4 mb-3 rounded-lg bg-surface-2 px-3 py-2 text-sm" style={{ color: 'var(--bad)' }}>{tk.last.message}</p>}
      {children}
      <div className="flex items-center justify-between gap-3 border-t border-line px-4 py-3">
        <RunLine task={tk} />
        <RunButton task={tk} run={a.run} />
      </div>
    </Card>
  )
}
