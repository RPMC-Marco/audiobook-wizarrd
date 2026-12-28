import { useEffect, useState } from 'react'
import { ArrowDown, ArrowUp, CheckCircle2, CircleAlert, Plus, Save, X } from 'lucide-react'
import { api, langName, useData, type Lang } from './api'
import { Button } from './ui'
import { SaveBar, saved as savedHint } from './settings/blocks'
import { t } from './i18n'

type Field = 'genre' | 'tag' | 'author' | 'narrator' | 'text'
type Mode = 'any' | 'all' | 'none'
interface Cond { field: Field; mode: Mode; values: string[] }
interface Lib { id: string; name: string; lang: Lang; main: boolean }
/** names: Anzeige der Werte in der Sprache der Oberfläche; gespeichert und verglichen wird der Wert selbst. */
interface View { libs: Lib[]; rules: Record<string, Cond[]>; values: { genre: string[]; tag: string[] }; names: Record<string, string> }

const FIELDS: { value: Field; label: string }[] = [
  { value: 'genre', label: t('Genre') }, { value: 'tag', label: t('Tag') }, { value: 'author', label: t('Autor') },
  { value: 'narrator', label: t('Sprecher') }, { value: 'text', label: t('Text in Titel oder Beschreibung') },
]
const MODES: { value: Mode; label: string }[] = [
  { value: 'any', label: t('eines davon') }, { value: 'all', label: t('alle davon') }, { value: 'none', label: t('keines davon') },
]
const input = 'h-10 w-full rounded-lg border border-line bg-bg px-3 text-sm'

/** Ablageregeln: je Bibliothek Bedingungen, dazu die Rangfolge für automatisch Hinzugefügtes. */
export function PlacementRules({ bar, bare }: { bar?: boolean; bare?: boolean }) {
  const view = useData<View>('/placement')
  return view.data ? <RulesForm view={view.data} bar={bar} bare={bare} /> : null
}

function RulesForm({ view, bar, bare }: { view: View; bar?: boolean; bare?: boolean }) {
  const [libs, setLibs] = useState<Lib[]>(view.libs)
  const [rules, setRules] = useState<Record<string, Cond[]>>(view.rules)
  const [base, setBase] = useState({ libs: view.libs, rules: view.rules })
  const dirty = JSON.stringify([libs.map(l => l.id), rules]) !== JSON.stringify([base.libs.map(l => l.id), base.rules])
  const [busy, setBusy] = useState(false)
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null)
  const langs = [...new Set(libs.map(l => l.lang))]
  const move = (id: string, by: number) => {
    const i = libs.findIndex(l => l.id === id), j = i + by
    if (j < 0 || j >= libs.length || libs[j].lang !== libs[i].lang) return
    const next = [...libs]; [next[i], next[j]] = [next[j], next[i]]; setLibs(next)
  }
  const save = async () => {
    setBusy(true); setMsg(null)
    try {
      await api('/placement', { method: 'PUT', body: JSON.stringify({ order: libs.map(l => l.id), rules }) })
      setBase({ libs, rules })
      setMsg(bar ? null : { ok: true, text: t('Gespeichert') })
      if (bar) savedHint()
    } catch (e) { setMsg({ ok: false, text: (e as Error).message }) } finally { setBusy(false) }
  }
  return (
    <div className={bare ? '' : 'rounded-xl border border-line bg-surface p-4'}>
      <p className="mb-2 text-sm text-muted">{t('Bestimmt, in welche Bibliothek eine neu hinzugefügte Serie kommt. Eine Bibliothek passt, wenn alle ihre Bedingungen zutreffen; ohne Bedingungen passt sie nie von selbst. Geprüft werden die ersten drei Bände.')}</p>
      <p className="mb-4 text-sm text-muted">{t('Passt genau eine Bibliothek, kommt die Serie dorthin. Passen mehrere, gilt die Rangfolge; passt keine, die Hauptbibliothek der Sprache. In beiden Fällen bekommen die Administratoren die Meldung «Bibliothek prüfen» und können die Bibliothek auf der Serienseite ändern, solange noch kein Band geladen ist. Fügt ein Administrator selbst hinzu, wird er gleich gefragt. Serien mit Bänden im Bestand bleiben, wo sie sind.')}</p>
      {langs.map(lang => {
        const mine = libs.filter(l => l.lang === lang)
        return (
          <div key={lang} className="mb-4">
            {langs.length > 1 && <p className="mb-2 text-sm font-semibold">{langName(lang)}</p>}
            {mine.length < 2
              ? <p className="text-sm text-muted">{t('Nur eine Bibliothek in dieser Sprache, Regeln braucht es dafür nicht.')}</p>
              : <ol className="space-y-3">{mine.map((l, i) => (
                <LibRules key={l.id} lib={l} rank={i + 1} first={i === 0} last={i === mine.length - 1} values={view.values} names={view.names}
                  conds={rules[l.id] ?? []} onChange={c => setRules({ ...rules, [l.id]: c })} onMove={by => move(l.id, by)} />
              ))}</ol>}
          </div>
        )
      })}
      {bar && <SaveBar dirty={dirty} busy={busy} msg={msg} onSave={save} onReset={() => { setLibs(base.libs); setRules(base.rules) }} />}
      {!bar && <div className="flex flex-wrap items-center gap-3">
        <Button variant="primary" onClick={save} disabled={busy}><Save size={15} aria-hidden />{t('Speichern')}</Button>
        {msg && <span role="status" className={`inline-flex items-center gap-1.5 text-sm ${msg.ok ? 'text-good' : 'text-bad'}`}>
          {msg.ok ? <CheckCircle2 size={15} aria-hidden /> : <CircleAlert size={15} aria-hidden />}{msg.text}</span>}
      </div>}
    </div>
  )
}

function LibRules({ lib, rank, first, last, conds, values, names, onChange, onMove }: {
  lib: Lib; rank: number; first: boolean; last: boolean; conds: Cond[]; values: View['values']; names: View['names']; onChange: (c: Cond[]) => void; onMove: (by: number) => void
}) {
  const [count, setCount] = useState<number | null>(null)
  const filled = conds.filter(c => c.values.length)
  const key = JSON.stringify(filled)
  useEffect(() => {
    if (!filled.length) return
    const id = setTimeout(() => {
      api<{ count: number }>('/placement/preview', { method: 'POST', body: JSON.stringify({ lang: lib.lang, conds: JSON.parse(key) }) })
        .then(r => setCount(r.count)).catch(() => setCount(null))
    }, 400)
    return () => clearTimeout(id)
  }, [key, lib.lang]) // eslint-disable-line react-hooks/exhaustive-deps
  const edit = (i: number, patch: Partial<Cond>) => onChange(conds.map((c, j) => j === i ? { ...c, ...patch } : c))
  return (
    <li className="rounded-lg border border-line p-3">
      <div className="mb-2 flex flex-wrap items-center gap-2">
        <span className="tabular text-xs text-faint">{rank}.</span>
        <span className="text-sm font-semibold">{lib.name}</span>
        {lib.main && <span className="rounded-full bg-surface-2 px-2 py-0.5 text-xs text-muted">{t('Hauptbibliothek')}</span>}
        <span className="text-xs text-muted">{filled.length ? (count === null ? '' : t('trifft {{v0}} Serien im Bestand', { v0: count })) : t('ohne Bedingungen: nur bei Auswahl')}</span>
        <div className="ml-auto flex gap-1">
          <button type="button" disabled={first} onClick={() => onMove(-1)} aria-label={t('Nach oben')} className="inline-flex h-9 w-9 items-center justify-center rounded-lg text-muted hover:text-text disabled:opacity-30"><ArrowUp size={15} aria-hidden /></button>
          <button type="button" disabled={last} onClick={() => onMove(1)} aria-label={t('Nach unten')} className="inline-flex h-9 w-9 items-center justify-center rounded-lg text-muted hover:text-text disabled:opacity-30"><ArrowDown size={15} aria-hidden /></button>
        </div>
      </div>
      <div className="space-y-2">
        {conds.map((c, i) => <CondRow key={i} c={c} values={values} names={names} onChange={p => edit(i, p)} onRemove={() => onChange(conds.filter((_, j) => j !== i))} />)}
      </div>
      <button type="button" onClick={() => onChange([...conds, { field: 'genre', mode: 'any', values: [] }])}
        className="mt-2 inline-flex min-h-9 items-center gap-1.5 rounded-lg border border-line px-3 text-xs font-semibold hover:border-accent hover:text-accent">
        <Plus size={14} aria-hidden />{t('Bedingung hinzufügen')}
      </button>
    </li>
  )
}

function CondRow({ c, values, names, onChange, onRemove }: { c: Cond; values: View['values']; names: View['names']; onChange: (p: Partial<Cond>) => void; onRemove: () => void }) {
  const [text, setText] = useState('')
  const suggest = c.field === 'genre' ? values.genre : c.field === 'tag' ? values.tag : []
  const list = `abw-values-${c.field}`
  const shown = (v: string) => names[v] ?? v
  const known = (v: string) => suggest.find(x => x === v) ?? suggest.find(x => shown(x) === v)
  const add = (v: string) => { const x = known(v.trim()) ?? v.trim(); if (x && !c.values.includes(x)) onChange({ values: [...c.values, x] }); setText('') }
  return (
    <div className="rounded-lg bg-surface-2 p-2">
      <div className="grid grid-cols-[1fr_1fr_auto] gap-2">
        <select aria-label={t('Feld')} className={input} value={c.field} onChange={e => onChange({ field: e.target.value as Field, values: [] })}>
          {FIELDS.map(f => <option key={f.value} value={f.value}>{f.label}</option>)}
        </select>
        <select aria-label={t('Art')} className={input} value={c.mode} onChange={e => onChange({ mode: e.target.value as Mode })}>
          {MODES.map(m => <option key={m.value} value={m.value}>{m.label}</option>)}
        </select>
        <button type="button" onClick={onRemove} aria-label={t('Bedingung entfernen')} className="inline-flex h-10 w-10 items-center justify-center rounded-lg text-muted hover:text-bad"><X size={16} aria-hidden /></button>
      </div>
      <div className="mt-2 flex flex-wrap items-center gap-1.5">
        {c.values.map(v => (
          <span key={v} className="inline-flex items-center gap-1 rounded-full border border-line bg-surface px-2.5 py-1 text-xs">
            {shown(v)}<button type="button" onClick={() => onChange({ values: c.values.filter(x => x !== v) })} aria-label={t('«{{v0}}» entfernen', { v0: shown(v) })} className="text-muted hover:text-bad"><X size={12} aria-hidden /></button>
          </span>
        ))}
        <input aria-label={t('Wert hinzufügen')} list={suggest.length ? list : undefined} value={text} placeholder={suggest.length ? t('Wert wählen oder eingeben') : t('Wert eingeben')}
          onChange={e => { const v = e.target.value; if (known(v)) add(v); else setText(v) }}
          onKeyDown={e => { if (e.key === 'Enter') { e.preventDefault(); add(text) } }}
          onBlur={() => add(text)} className="h-9 min-w-[12rem] flex-1 rounded-lg border border-line bg-bg px-3 text-sm" />
        {suggest.length > 0 && <datalist id={list}>{suggest.filter(v => !c.values.includes(v)).map(v => <option key={v} value={shown(v)} />)}</datalist>}
      </div>
    </div>
  )
}
