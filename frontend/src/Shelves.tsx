import { useEffect, useState } from 'react'
import { Pencil, Plus, Trash2, X } from 'lucide-react'
import { api, langName, useData } from './api'
import { Cover, ErrorBox, ask } from './ui'
import { Sheet } from './player/ui'
import { useLangs } from './session'
import { t } from './i18n'
import { cue } from './player/store'
import { openPlayer } from './player/host'

type Field = 'runtime' | 'state' | 'lang' | 'narrator' | 'author' | 'series' | 'drama' | 'next' | 'heard_days' | 'added_days'
interface Rule { field: Field; op: string; value: string | number | boolean }
interface ShelfBook { id: number; title: string; series: string | null; sequence: string | null; author: string | null; cover: string; runtime_min: number | null; progress: number | null; finished: boolean }
interface Shelf { id: number; name: string; rules: Rule[]; match: 'all' | 'any'; sort: string; total: number; books: ShelfBook[] }

const FIELDS: { key: Field; label: string; kind: 'number' | 'enum' | 'text' | 'bool'; ops: [string, string][]; unit?: string }[] = [
  { key: 'runtime', label: t('Laufzeit'), kind: 'number', ops: [['lt', t('unter')], ['gt', t('über')]], unit: t('h') },
  { key: 'state', label: t('Hörstand'), kind: 'enum', ops: [['is', t('ist')], ['not', t('ist nicht')]] },
  { key: 'lang', label: t('Sprache'), kind: 'enum', ops: [['is', t('ist')], ['not', t('ist nicht')]] },
  { key: 'narrator', label: t('Sprecher'), kind: 'text', ops: [['has', t('enthält')], ['not_has', t('enthält nicht')]] },
  { key: 'author', label: t('Autor'), kind: 'text', ops: [['has', t('enthält')], ['not_has', t('enthält nicht')]] },
  { key: 'series', label: t('Serie'), kind: 'text', ops: [['has', t('enthält')], ['not_has', t('enthält nicht')]] },
  { key: 'drama', label: t('Hörspiel'), kind: 'bool', ops: [['is', t('ist')]] },
  { key: 'next', label: t('Nächster ungehörter Band'), kind: 'bool', ops: [['is', t('ist')]] },
  { key: 'heard_days', label: t('Zuletzt gehört vor'), kind: 'number', ops: [['gt', t('mehr als')], ['lt', t('weniger als')]], unit: t('Tagen') },
  { key: 'added_days', label: t('Hinzugefügt vor'), kind: 'number', ops: [['lt', t('weniger als')], ['gt', t('mehr als')]], unit: t('Tagen') },
]
const STATES: [string, string][] = [['unstarted', t('nicht angefangen')], ['started', t('angefangen')], ['finished', t('fertig gehört')]]
const SORTS: [string, string][] = [['added', t('Zuletzt hinzugefügt')], ['title', t('Titel')], ['short', t('Kürzeste zuerst')], ['long', t('Längste zuerst')], ['heard', t('Zuletzt gehört')], ['random', t('Zufall (täglich neu)')]]
const field = (k: Field) => FIELDS.find(f => f.key === k)!
const fresh = (k: Field, langs: string[]): Rule => {
  const f = field(k)
  return { field: k, op: f.ops[0][0], value: f.kind === 'number' ? (k === 'runtime' ? 6 : 30) : f.kind === 'bool' ? true : f.kind === 'enum' ? (k === 'state' ? 'unstarted' : langs[0] ?? 'de') : '' }
}

/** Eigene Regale auf «Hören»: eine Reihe je Regal, darunter «Regal anlegen». */
export function ShelvesSection() {
  const { data, error, reload } = useData<Shelf[]>('/shelves', 120000, true)
  const [edit, setEdit] = useState<Shelf | 'new' | null>(null)
  return (
    <section className="mb-8">
      {error && !data && <ErrorBox message={error} onRetry={reload} />}
      {data?.map(s => <ShelfRow key={s.id} s={s} onEdit={() => setEdit(s)} />)}
      <button type="button" onClick={() => setEdit('new')}
        className="inline-flex min-h-10 items-center gap-2 rounded-lg border border-dashed border-line px-4 text-sm text-muted hover:border-accent hover:text-text">
        <Plus size={15} aria-hidden />{t('Regal anlegen')}
      </button>
      {edit && <ShelfEditor shelf={edit === 'new' ? null : edit} onClose={() => setEdit(null)} onSaved={reload} />}
    </section>
  )
}

function ShelfRow({ s, onEdit }: { s: Shelf; onEdit: () => void }) {
  return (
    <div className="mb-6">
      <div className="mb-2 flex items-center gap-2">
        <h2 className="min-w-0 truncate text-lg font-semibold">{s.name}</h2>
        <span className="tabular text-sm text-faint">{s.total}</span>
        <button type="button" onClick={onEdit} aria-label={t('Regal «{{v0}}» bearbeiten', { v0: s.name })}
          className="ml-auto grid h-9 w-9 place-items-center rounded-lg text-faint hover:text-text"><Pencil size={15} aria-hidden /></button>
      </div>
      {s.books.length === 0 ? <p className="text-sm text-muted">{t('Gerade passt kein Buch.')}</p> : (
        <ul className="-mx-1 flex snap-x gap-3 overflow-x-auto px-1 pb-2">
          {s.books.map(b => (
            <li key={b.id} className="w-28 shrink-0 snap-start sm:w-32">
              <button type="button" onClick={() => { cue(b.id); openPlayer() }} className="block w-full text-left" aria-label={t('{{v0}} im Player öffnen', { v0: b.title })}>
                <Cover src={b.cover} alt={b.title} className="rounded-lg" />
                {(b.progress ?? 0) > 0 && !b.finished && <span className="mt-1 block h-1 overflow-hidden rounded-full bg-surface-2"><span className="block h-full bg-accent" style={{ width: `${Math.round((b.progress ?? 0) * 100)}%` }} /></span>}
                <span className="mt-1 line-clamp-2 text-xs font-medium">{b.series && b.sequence ? `${b.series} ${b.sequence}` : b.title}</span>
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}

function ShelfEditor({ shelf, onClose, onSaved }: { shelf: Shelf | null; onClose: () => void; onSaved: () => void }) {
  const langs = useLangs()
  const [name, setName] = useState(shelf?.name ?? '')
  const [rules, setRules] = useState<Rule[]>(shelf?.rules ?? [fresh('runtime', langs), fresh('state', langs)])
  const [match, setMatch] = useState<'all' | 'any'>(shelf?.match ?? 'all')
  const [sort, setSort] = useState(shelf?.sort ?? 'added')
  const [count, setCount] = useState<number | null>(null)
  const [err, setErr] = useState<string | null>(null)
  const body = () => JSON.stringify({ name, rules, match, sort })
  useEffect(() => {
    const tm = setTimeout(() => {
      api<{ total: number }>('/shelves/preview', { method: 'POST', body: JSON.stringify({ name: name || 'x', rules, match, sort }) })
        .then(r => setCount(r.total), () => setCount(null))
    }, 300)
    return () => clearTimeout(tm)
  }, [name, rules, match, sort])
  const set = (i: number, r: Partial<Rule>) => setRules(rules.map((x, j) => j === i ? { ...x, ...r } : x))
  const save = async () => {
    setErr(null)
    try {
      await api(shelf ? `/shelves/${shelf.id}` : '/shelves', { method: shelf ? 'PUT' : 'POST', body: body() })
      onSaved(); onClose()
    } catch (e) { setErr((e as Error).message) }
  }
  const remove = async () => {
    if (!shelf || !await ask(t('Regal «{{v0}}» löschen?', { v0: shelf.name }), t('Löschen'))) return
    await api(`/shelves/${shelf.id}`, { method: 'DELETE' }); onSaved(); onClose()
  }
  const input = 'h-10 rounded-lg border border-line bg-bg px-2 text-sm'
  return (
    <Sheet title={shelf ? t('Regal bearbeiten') : t('Regal anlegen')} onClose={onClose} wide>
      <label className="block text-sm">
        <span className="mb-1 block">{t('Name')}</span>
        <input value={name} onChange={e => setName(e.target.value)} placeholder={t('z. B. Kurz für unterwegs')} className={`${input} w-full`} />
      </label>
      <div className="mt-4 flex items-center gap-2 text-sm">
        <span>{t('Es muss')}</span>
        <select value={match} onChange={e => setMatch(e.target.value as 'all' | 'any')} className={input} aria-label={t('Welche Regeln passen müssen')}>
          <option value="all">{t('alles')}</option><option value="any">{t('eines')}</option>
        </select>
        <span>{t('passen:')}</span>
      </div>
      <ul className="mt-2 flex flex-col gap-2">
        {rules.map((r, i) => {
          const f = field(r.field)
          return (
            <li key={i} className="flex flex-wrap items-center gap-2">
              <select value={r.field} onChange={e => set(i, fresh(e.target.value as Field, langs))} className={input} aria-label={t('Feld')}>
                {FIELDS.map(x => <option key={x.key} value={x.key}>{x.label}</option>)}
              </select>
              {f.ops.length > 1 && (
                <select value={r.op} onChange={e => set(i, { op: e.target.value })} className={input} aria-label={t('Bedingung')}>
                  {f.ops.map(([k, l]) => <option key={k} value={k}>{l}</option>)}
                </select>
              )}
              {f.kind === 'number' && <><input type="number" min={0} step={f.key === 'runtime' ? 0.5 : 1} value={Number(r.value)} onChange={e => set(i, { value: Number(e.target.value) })} className={`${input} w-20`} aria-label={t('Wert')} /><span className="text-sm text-muted">{f.unit}</span></>}
              {f.kind === 'text' && <input value={String(r.value)} onChange={e => set(i, { value: e.target.value })} className={`${input} min-w-0 flex-1`} aria-label={t('Wert')} />}
              {f.kind === 'bool' && (
                <select value={r.value ? '1' : '0'} onChange={e => set(i, { value: e.target.value === '1' })} className={input} aria-label={t('Wert')}>
                  <option value="1">{t('ja')}</option><option value="0">{t('nein')}</option>
                </select>
              )}
              {f.kind === 'enum' && (
                <select value={String(r.value)} onChange={e => set(i, { value: e.target.value })} className={input} aria-label={t('Wert')}>
                  {(r.field === 'state' ? STATES : langs.map(l => [l, langName(l)] as [string, string])).map(([k, l]) => <option key={k} value={k}>{l}</option>)}
                </select>
              )}
              <button type="button" onClick={() => setRules(rules.filter((_, j) => j !== i))} disabled={rules.length < 2} aria-label={t('Regel entfernen')}
                className="grid h-10 w-10 place-items-center rounded-lg text-faint hover:text-text disabled:opacity-40"><X size={16} aria-hidden /></button>
            </li>
          )
        })}
      </ul>
      {rules.length < 8 && (
        <button type="button" onClick={() => setRules([...rules, fresh('narrator', langs)])} className="mt-2 inline-flex min-h-9 items-center gap-1.5 text-sm text-accent">
          <Plus size={14} aria-hidden />{t('Regel hinzufügen')}
        </button>
      )}
      <label className="mt-4 block text-sm">
        <span className="mb-1 block">{t('Sortierung')}</span>
        <select value={sort} onChange={e => setSort(e.target.value)} className={`${input} w-full`}>
          {SORTS.map(([k, l]) => <option key={k} value={k}>{l}</option>)}
        </select>
      </label>
      <p className="mt-3 text-sm text-muted" role="status">{count == null ? '' : t('{{v0}} Bücher passen', { v0: count })}</p>
      {err && <ErrorBox message={err} plain />}
      <div className="mt-4 flex gap-2">
        <button type="button" onClick={save} disabled={!name.trim()} className="inline-flex h-11 flex-1 items-center justify-center rounded-lg bg-accent-strong text-sm font-semibold text-on-accent disabled:opacity-50">{t('Speichern')}</button>
        {shelf && <button type="button" onClick={remove} className="inline-flex h-11 items-center gap-2 rounded-lg border border-line px-4 text-sm"><Trash2 size={15} aria-hidden />{t('Löschen')}</button>}
      </div>
    </Sheet>
  )
}
