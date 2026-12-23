import { createContext, useCallback, useContext, useMemo, useState, type ReactNode } from 'react'
import { Check, ListPlus, Minus, Plus, RefreshCw, Trash2 } from 'lucide-react'
import { api, useData } from './api'
import { useFeature } from './session'
import { ask, ErrorBox, rowBtn } from './ui'
import { Toggle } from './settings/blocks'
import { Sheet } from './player/ui'
import { t } from './i18n'

export interface PlayList {
  id: number; name: string; std: boolean; keep: boolean; timed: boolean; t_from: number; t_to: number; mirror: boolean; current: boolean; keys: string[]
}
interface State { lists: PlayList[]; changed_outside: boolean; mirror_on: boolean; can_mirror: boolean }
/** Gewählte Liste; ohne Nummer die Standardliste. remove: von dieser Liste nehmen. */
export interface Choice { list?: number; name?: string; remove?: boolean }
interface Ctx {
  state: State | null; error: string | null; lists: PlayList[]; reload: () => void; put: (s: State) => void
  choose: (title: string, key?: string) => Promise<Choice | null>
}

const Lists = createContext<Ctx>({ state: null, error: null, lists: [], reload: () => {}, put: () => {}, choose: async () => ({}) })
export const useLists = () => useContext(Lists)
export const listName = (x: PlayList) => x.name || t('Meine Wiedergabeliste')
const seriesText = (n: number) => n === 1 ? t('1 Eintrag') : t('{{n}} Einträge', { n })

/** Hält die Listen für die ganze Oberfläche und stellt die Frage «Auf welche Liste?», sobald es mehr als eine gibt. */
export function ListsProvider({ children }: { children: ReactNode }) {
  const on = useFeature('listen')
  const { data, error, reload } = useData<State>(on ? '/lists' : null, 120000, true)
  const [own, setOwn] = useState<{ from: State | null; now: State } | null>(null)  // Antwort auf eine eigene Änderung, bis neu geladen ist
  const state = own && own.from === data ? own.now : data
  const [q, setQ] = useState<{ title: string; key?: string; done: (c: Choice | null) => void } | null>(null)
  const put = useCallback((s: State) => setOwn({ from: data, now: s }), [data])
  const n = state?.lists.length ?? 1
  const choose = useCallback((title: string, key?: string) => n < 2 ? Promise.resolve<Choice | null>({})
    : new Promise<Choice | null>(done => setQ({ title, key, done })), [n])
  const value = useMemo(() => ({ state, error, lists: state?.lists ?? [], reload, put, choose }), [state, error, reload, put, choose])
  const answer = (c: Choice | null) => { q?.done(c); setQ(null) }
  return (
    <Lists.Provider value={value}>
      {children}
      {q && <ChooseSheet title={q.title} itemKey={q.key} onDone={answer} />}
    </Lists.Provider>
  )
}

function ChooseSheet({ title, itemKey, onDone }: { title: string; itemKey?: string; onDone: (c: Choice | null) => void }) {
  const { lists, put } = useLists()
  const [fresh, setFresh] = useState<string | null>(null)
  const [err, setErr] = useState<string | null>(null)
  const create = async () => {
    setErr(null)
    try {
      const r = await api<State & { id: number }>('/lists', { method: 'POST', body: JSON.stringify({ name: fresh }) })
      put(r); onDone({ list: r.id, name: fresh ?? '' })
    } catch (e) { setErr((e as Error).message) }
  }
  return (
    <Sheet title={t('Auf welche Liste?')} onClose={() => onDone(null)}>
      <p className="-mt-1 mb-3 truncate text-sm text-muted">{title}</p>
      <ul className="flex flex-col gap-2">
        {lists.map(x => {
          const has = !!itemKey && x.keys.includes(itemKey)
          return (
            <li key={x.id}>
              <button type="button" onClick={() => onDone({ list: x.id, name: listName(x), remove: has })} aria-pressed={itemKey ? has : undefined}
                className={`flex w-full items-center gap-3 rounded-2xl px-4 text-left transition active:scale-[.98] ${x.std ? 'min-h-[4.75rem] bg-accent-strong text-on-accent hover:brightness-110' : 'min-h-16 bg-surface-2 hover:text-accent'}`}>
                <span className="min-w-0 flex-1">
                  <span className="block truncate font-semibold">{listName(x)}</span>
                  <span className={`block text-[0.8125rem] ${x.std ? '' : 'text-muted'}`}>{has ? t('Steht drauf, antippen zum Entfernen') : x.std ? t('Standardliste, {{v0}}', { v0: seriesText(x.keys.length) }) : seriesText(x.keys.length)}</span>
                </span>
                {has ? <Check size={20} aria-hidden /> : <Plus size={20} aria-hidden />}
              </button>
            </li>
          )
        })}
      </ul>
      {fresh === null ? (
        <button type="button" onClick={() => setFresh('')} className={`${rowBtn} mt-1 px-4`}><ListPlus size={20} aria-hidden />{t('Neue Liste anlegen')}</button>
      ) : (
        <form className="mt-3 flex gap-2" onSubmit={e => { e.preventDefault(); void create() }}>
          <NameField value={fresh} onChange={setFresh} />
          <button type="submit" disabled={!fresh.trim()} className="min-h-12 shrink-0 rounded-xl bg-accent-strong px-4 text-sm font-semibold text-on-accent disabled:opacity-50">{t('Anlegen')}</button>
        </form>
      )}
      {err && <ErrorBox message={err} plain />}
    </Sheet>
  )
}

function NameField({ value, onChange, onBlur, placeholder }: { value: string; onChange: (v: string) => void; onBlur?: () => void; placeholder?: string }) {
  return (
    <input value={value} onChange={e => onChange(e.target.value)} onBlur={onBlur} maxLength={60} aria-label={t('Name der Liste')} placeholder={placeholder ?? t('Name der Liste')}
      className="min-h-12 w-full min-w-0 rounded-xl border border-line bg-bg px-3.5 text-base font-semibold placeholder:font-normal placeholder:text-faint" />
  )
}

function Line({ label, hint, on, onChange }: { label: string; hint: string; on: boolean; onChange: (v: boolean) => void }) {
  return (
    <div className="flex items-center gap-4 border-b border-line py-3">
      <span className="min-w-0 flex-1"><span className="block text-[0.9375rem] font-medium">{label}</span><span className="block text-[0.8125rem] text-muted">{hint}</span></span>
      <Toggle on={on} onChange={onChange} label={label} />
    </div>
  )
}

/** Ob fertig Gehörtes auf der Liste bleibt. Der Satz darunter sagt, was bei der gewählten Stellung passiert. */
function KeepLine({ on, onChange }: { on: boolean; onChange: (v: boolean) => void }) {
  return <Line label={t('Fertig Gehörtes bleibt auf der Liste')} on={on} onChange={onChange}
    hint={on ? t('Nichts verschwindet. Ist eine Serie zu Ende, beginnt sie wieder beim ersten Band.') : t('Hast du einen Band fertig gehört, verschwindet er von der Liste. In der Bibliothek bleibt er.')} />
}

/** Neue Liste: Name mit Vorschlägen und ob Gehörtes bleibt. */
export function NewListSheet({ onClose, onCreated }: { onClose: () => void; onCreated: (id: number) => void }) {
  const { put } = useLists()
  const [name, setName] = useState('')
  const [keep, setKeep] = useState(true)
  const [err, setErr] = useState<string | null>(null)
  const create = async () => {
    setErr(null)
    try {
      const r = await api<State & { id: number }>('/lists', { method: 'POST', body: JSON.stringify({ name, keep }) })
      put(r); onCreated(r.id); onClose()
    } catch (e) { setErr((e as Error).message) }
  }
  return (
    <Sheet title={t('Neue Liste')} onClose={onClose}>
      <form onSubmit={e => { e.preventDefault(); void create() }}>
        <NameField value={name} onChange={setName} placeholder={t('Zum Beispiel: Für unterwegs')} />
        <div className="mt-2.5 flex flex-wrap gap-2">
          {[t('Zum Einschlafen'), t('Mit Partner'), t('Für unterwegs')].map(n => (
            <button key={n} type="button" onClick={() => setName(n)} className="min-h-11 rounded-full bg-surface-2 px-4 text-sm hover:text-accent">{n}</button>
          ))}
        </div>
        <KeepLine on={keep} onChange={setKeep} />
        {err && <ErrorBox message={err} plain />}
        <button type="submit" disabled={!name.trim()} className="mt-4 min-h-13 w-full rounded-full bg-accent-strong font-semibold text-on-accent disabled:opacity-50">{t('Liste anlegen')}</button>
      </form>
    </Sheet>
  )
}

const hour = (h: number) => `${String(h).padStart(2, '0')}:00`

function Hour({ label, value, onChange }: { label: string; value: number; onChange: (v: number) => void }) {
  const btn = 'grid h-11 w-11 place-items-center rounded-full hover:text-accent'
  return (
    <div className="flex-1 rounded-2xl bg-surface-2 px-1 py-2 text-center">
      <p className="text-[0.8125rem] text-muted">{label}</p>
      <div className="flex items-center justify-between">
        <button type="button" className={btn} aria-label={t('{{v0}} eine Stunde früher', { v0: label })} onClick={() => onChange((value + 23) % 24)}><Minus size={18} aria-hidden /></button>
        <span className="tabular font-semibold" aria-live="polite">{hour(value)}</span>
        <button type="button" className={btn} aria-label={t('{{v0}} eine Stunde später', { v0: label })} onClick={() => onChange((value + 1) % 24)}><Plus size={18} aria-hidden /></button>
      </div>
    </div>
  )
}

/** Einstellungen einer Liste. Jede Änderung speichert sofort. */
export function ListSettingsSheet({ list: x, onClose, onDeleted }: { list: PlayList; onClose: () => void; onDeleted: () => void }) {
  const { put, state } = useLists()
  const [name, setName] = useState(listName(x))
  const [err, setErr] = useState<string | null>(null)
  const set = async (b: Partial<PlayList>) => {
    setErr(null)
    try { put(await api<State>(`/lists/${x.id}`, { method: 'PATCH', body: JSON.stringify(b) })) } catch (e) { setErr((e as Error).message) }
  }
  const saveName = () => { if (name.trim() !== listName(x)) void set({ name }) }
  const remove = async () => {
    if (!await ask(t('Liste «{{v0}}» löschen? Die Bücher bleiben in der Bibliothek.', { v0: listName(x) }), t('Löschen'))) return
    try { put(await api<State>(`/lists/${x.id}`, { method: 'DELETE' })); onDeleted(); onClose() } catch (e) { setErr((e as Error).message) }
  }
  return (
    <Sheet title={t('Liste einstellen')} onClose={() => { saveName(); onClose() }}>
      <NameField value={name} onChange={setName} onBlur={saveName} />
      {err && <ErrorBox message={err} plain />}
      <div className="mt-1">
        <Line label={t('Standardliste')} hint={x.std ? t('Steht beim Hinzufügen zuoberst. Serien, die du weiterhörst, kommen von selbst hierher. Zum Wechseln eine andere Liste zur Standardliste machen.') : t('Steht beim Hinzufügen zuoberst. Serien, die du weiterhörst, kommen von selbst hierher.')}
          on={x.std} onChange={v => { if (v) void set({ std: true }) }} />
        <KeepLine on={x.keep} onChange={keep => void set({ keep })} />
        {!x.std && <Line label={t('Nur zu bestimmten Zeiten')} hint={t('Ausserhalb davon ist wieder die Standardliste an der Reihe.')} on={x.timed} onChange={timed => void set({ timed })} />}
        {!x.std && x.timed && (
          <div className="flex gap-2.5 border-b border-line py-3">
            <Hour label={t('Von')} value={x.t_from} onChange={t_from => void set({ t_from })} />
            <Hour label={t('Bis')} value={x.t_to} onChange={t_to => void set({ t_to })} />
          </div>
        )}
        {state?.mirror_on && <Line label={t('Auch in Audiobookshelf')} hint={t('Dort stehen die einzelnen Bände in derselben Reihenfolge, je Bibliothek eine Playlist. Änderungen dort überschreibt ABW.')} on={x.mirror} onChange={mirror => void set({ mirror })} />}
        {state?.mirror_on && x.mirror && !state.can_mirror && (
          <p className="flex gap-2.5 py-3 text-[0.8125rem]" style={{ color: 'var(--warn)' }}><RefreshCw size={16} aria-hidden className="mt-0.5 shrink-0" />{t('Melde dich einmal ab und mit deinem Audiobookshelf-Passwort wieder an, dann kann ABW die Liste übertragen.')}</p>
        )}
        {!x.std && <button type="button" onClick={remove} className={rowBtn} style={{ color: 'var(--bad)' }}><Trash2 size={20} aria-hidden />{t('Liste löschen')}</button>}
      </div>
    </Sheet>
  )
}
