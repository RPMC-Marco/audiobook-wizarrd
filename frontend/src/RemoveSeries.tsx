import { useState } from 'react'
import { Loader2 } from 'lucide-react'
import { api, fmtNum, langName, useData, type Lang } from './api'
import { t, volWord } from './i18n'
import { Sheet } from './player/ui'
import { ErrorBox } from './ui'

type Plan = {
  name: string
  problems: string[]
  languages: { lang: Lang; books: number; owned: number; bytes: number }[]
  books: { id: number; lang: Lang; title: string; sequence: string | null; size: number | null; keep_reason: string | null }[]
}
type Result = { moved: number; abs_failed: number; kept: { title: string; reason: string }[] }

const size = (bytes: number) => bytes >= 1e9 ? `${fmtNum(Math.round(bytes / 1e8) / 10)} GB` : `${fmtNum(Math.round(bytes / 1e6))} MB`

/** Serie entfernen: je Sprache wählbar, vorhandene Bücher kommen in den Papierkorb der Bibliothek. */
export function RemoveSeries({ sid, name, onClose, onDone }: { sid: number; name: string; onClose: () => void; onDone: (gone: boolean) => void }) {
  const [off, setOff] = useState<Lang[]>([])
  const [busy, setBusy] = useState(false)
  const [msg, setMsg] = useState('')
  const [result, setResult] = useState<Result | null>(null)
  const [all, setAll] = useState<Lang[] | null>(null)
  const { data: full, error } = useData<Plan>(`/series/${sid}/remove-plan`)
  if (full && !all) setAll(full.languages.map(x => x.lang))
  const chosen = (all ?? []).filter(x => !off.includes(x))
  const books = (full?.books ?? []).filter(b => chosen.includes(b.lang))
  const gone = chosen.length === (all ?? []).length
  const remove = async () => {
    setBusy(true); setMsg('')
    try {
      const r = await api<Result>(`/series/${sid}/remove`, { method: 'POST', body: JSON.stringify({ langs: chosen, files: true }) })
      if (r.kept.length || r.abs_failed) setResult(r)
      else onDone(gone)
    } catch (x) { setMsg((x as Error).message) }
    setBusy(false)
  }
  if (result) return (
    <Sheet title={t('Serie entfernen')} onClose={() => onDone(gone && !result.kept.length)}>
      <p className="text-sm">{t('Ordner in den Papierkorb verschoben: {{v0}}', { v0: result.moved })}</p>
      {result.abs_failed > 0 && <p className="mt-2 text-sm">{t('In Audiobookshelf nicht ausgetragen: {{v0}}. Dort bleiben sie als fehlend stehen.', { v0: result.abs_failed })}</p>}
      {result.kept.length > 0 && <>
        <p className="mt-3 text-sm font-semibold">{t('Liegen geblieben')}</p>
        <ul className="mt-1 space-y-1 text-sm">{result.kept.map((k, i) => <li key={i}>{k.title}<span className="block text-[0.8125rem] text-muted">{k.reason}</span></li>)}</ul>
      </>}
    </Sheet>
  )
  return (
    <Sheet title={t('Serie entfernen')} onClose={onClose}>
      {error && <ErrorBox message={error} />}
      {!full && !error && <Loader2 size={24} aria-label={t('Lädt')} className="mx-auto animate-spin" />}
      {full && <>
        <p className="text-sm">{t('Alle gewählten Bände von «{{v0}}» verschwinden aus ABW und werden nicht mehr geladen. Vorhandene Bücher kommen samt E-Books in den Papierkorb der Bibliothek und werden in Audiobookshelf ausgetragen. Der Hörstand geht dabei verloren.', { v0: name })}</p>
        {full.languages.length > 1 && <fieldset className="mt-3">{full.languages.map(x => (
          <label key={x.lang} className="flex min-h-11 items-center gap-3 text-sm">
            <input type="checkbox" className="h-5 w-5 accent-[var(--accent)]" checked={chosen.includes(x.lang)} onChange={e => setOff(o => e.target.checked ? o.filter(l => l !== x.lang) : [...o, x.lang])} />
            <span>{langName(x.lang)}<span className="block text-[0.8125rem] text-muted">{t('{{v0}} Bände, davon {{v1}} vorhanden', { v0: x.books, v1: x.owned })}{x.bytes > 0 && `, ${size(x.bytes)}`}</span></span>
          </label>
        ))}</fieldset>}
        {books.length > 0 && <ul className="mt-3 max-h-64 overflow-y-auto rounded-xl bg-surface-2 px-3 py-2 text-sm">{books.map(b => (
          <li key={b.id} className="py-1">
            {b.sequence && <span className="text-muted">{volWord(1)} {b.sequence} · </span>}{b.title}{b.size ? <span className="text-faint"> · {size(b.size)}</span> : null}
            {b.keep_reason && <span className="block text-[0.8125rem] text-muted">{t('Bleibt liegen')}: {b.keep_reason}</span>}
          </li>
        ))}</ul>}
        {[...full.problems, msg].filter(Boolean).map(p => <p key={p} role="status" className="mt-3 rounded-xl bg-surface-2 p-3 text-sm">{p}</p>)}
        <button type="button" disabled={busy || !chosen.length || full.problems.length > 0} onClick={remove}
          className="mt-4 flex min-h-12 w-full items-center justify-center gap-2 rounded-2xl bg-surface-2 font-semibold disabled:opacity-50" style={{ color: 'var(--bad)' }}>
          {busy && <Loader2 size={18} aria-hidden className="animate-spin" />}{books.length ? t('Serie und {{v0}} Bücher entfernen', { v0: books.length }) : t('Serie entfernen')}
        </button>
      </>}
    </Sheet>
  )
}
