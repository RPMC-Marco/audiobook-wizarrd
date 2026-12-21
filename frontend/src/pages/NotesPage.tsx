import { useMemo, useState } from 'react'
import { Bookmark, Download, NotebookPen, Play, Search, Trash } from 'lucide-react'
import { api, fmtDate, useData } from '../api'
import { Cover, Empty, ErrorBox, Page, SkeletonGrid } from '../ui'
import { t } from '../i18n'
import { playAt } from '../player/store'
import { clock } from '../player/ui'

type Entry = { kind: 'note'; id: number; time: number; quote: string; text: string; created: string }
  | { kind: 'bookmark'; time: number; title: string; created: string }
interface NBook {
  book_id: number; title: string; author: string | null; series: string | null; sequence: string | null; cover: string | null; entries: Entry[]
}
interface Overview { books: NBook[]; notes: number; bookmarks: number; bookmarks_ok: boolean }

const words = (s: string) => s.toLocaleLowerCase().normalize('NFKD').replace(/[̀-ͯ]/g, '')

/** Alle Lesezeichen (Audiobookshelf) und Notizen (ABW) über alle Bücher: suchen, nach Buch oder Serie filtern,
 *  antippen spielt ab der Stelle, Export als Markdown. */
export default function NotesPage() {
  const { data, error, loading, reload } = useData<Overview>('/notes')
  const [q, setQ] = useState('')
  const [scope, setScope] = useState('')
  const [kind, setKind] = useState<'' | 'note' | 'bookmark'>('')
  const scopes = useMemo(() => {
    const series = new Set<string>(), books: { id: number; title: string }[] = []
    for (const b of data?.books ?? []) { if (b.series) series.add(b.series); books.push({ id: b.book_id, title: b.title }) }
    return { series: [...series].sort((a, b) => a.localeCompare(b)), books: books.sort((a, b) => a.title.localeCompare(b.title)) }
  }, [data])
  const shown = useMemo(() => {
    const needle = words(q.trim())
    return (data?.books ?? []).filter(b => !scope || (scope.startsWith('s:') ? b.series === scope.slice(2) : String(b.book_id) === scope.slice(2)))
      .map(b => ({
        ...b, entries: b.entries.filter(e => (!kind || e.kind === kind) && (!needle || words(
          [b.title, b.series ?? '', b.author ?? '', e.kind === 'note' ? `${e.quote} ${e.text}` : e.title].join(' ')).includes(needle)),
        ),
      }))
      .filter(b => b.entries.length)
  }, [data, q, scope, kind])
  const remove = async (id: number) => {
    if (!window.confirm(t('Notiz löschen? Das zugehörige Lesezeichen in Audiobookshelf geht ebenfalls weg.'))) return
    await api(`/notes/${id}`, { method: 'DELETE' })
    reload()
  }
  const sub = data ? t('{{v0}} Notizen · {{v1}} Lesezeichen', { v0: data.notes, v1: data.bookmarks }) : undefined
  const exportUrl = `/api/notes/export${scope.startsWith('b:') ? `?book=${scope.slice(2)}` : ''}`
  return (
    <Page title={t('Lesezeichen & Notizen')} subtitle={sub}
      actions={data && (data.notes + data.bookmarks) > 0 && <a href={exportUrl} download className="inline-flex min-h-10 items-center gap-2 rounded-lg border border-line px-4 text-sm"><Download size={15} aria-hidden />{t('Als Markdown')}</a>}>
      {error && !data && <ErrorBox message={error} onRetry={reload} />}
      {loading && !data && <SkeletonGrid />}
      {data && !data.bookmarks_ok && <p className="mb-3 text-sm text-muted" role="status">{t('Audiobookshelf ist gerade nicht erreichbar, es fehlen die Lesezeichen.')}</p>}
      {data && (data.notes + data.bookmarks) === 0 && (
        <Empty title={t('Noch keine Lesezeichen oder Notizen')} text={t('Im Player legst du Lesezeichen an. Im Mitlesen tippst du auf einen Satz und wählst «Notiz».')} />
      )}
      {data && (data.notes + data.bookmarks) > 0 && <>
        <div className="mb-4 flex flex-wrap gap-2">
          <label className="relative min-w-48 flex-1">
            <span className="sr-only">{t('Suchen')}</span>
            <Search size={15} className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-muted" aria-hidden />
            <input type="search" value={q} onChange={e => setQ(e.target.value)} placeholder={t('In Notizen und Lesezeichen suchen')}
              className="min-h-10 w-full rounded-lg border border-line bg-surface pl-9 pr-3 text-sm" />
          </label>
          <select value={scope} onChange={e => setScope(e.target.value)} aria-label={t('Buch oder Serie')} className="min-h-10 max-w-full rounded-lg border border-line bg-surface px-3 text-sm">
            <option value="">{t('Alle Bücher')}</option>
            {scopes.series.length > 0 && <optgroup label={t('Serie')}>{scopes.series.map(s => <option key={s} value={`s:${s}`}>{s}</option>)}</optgroup>}
            <optgroup label={t('Buch')}>{scopes.books.map(b => <option key={b.id} value={`b:${b.id}`}>{b.title}</option>)}</optgroup>
          </select>
          <select value={kind} onChange={e => setKind(e.target.value as typeof kind)} aria-label={t('Art')} className="min-h-10 rounded-lg border border-line bg-surface px-3 text-sm">
            <option value="">{t('Notizen und Lesezeichen')}</option>
            <option value="note">{t('Nur Notizen')}</option>
            <option value="bookmark">{t('Nur Lesezeichen')}</option>
          </select>
        </div>
        {!shown.length && <p className="text-sm text-muted">{t('Nichts gefunden.')}</p>}
        <div className="flex flex-col gap-6">
          {shown.map(b => (
            <section key={b.book_id} aria-label={b.title}>
              <div className="mb-2 flex items-center gap-3">
                <Cover src={b.cover} alt="" className="h-12 w-12 shrink-0 rounded-md" />
                <div className="min-w-0">
                  <h2 className="truncate font-semibold">{b.title}</h2>
                  <p className="truncate text-xs text-muted">{[b.series && b.sequence ? `${b.series} ${b.sequence}` : b.series, b.author].filter(Boolean).join(' · ')}</p>
                </div>
              </div>
              <ul className="flex flex-col divide-y divide-line rounded-xl border border-line bg-surface">
                {b.entries.map(e => (
                  <li key={e.kind === 'note' ? `n${e.id}` : `b${e.time}`} className="flex items-start gap-2 p-2">
                    <button type="button" onClick={() => playAt(b.book_id, e.time * 1000)} aria-label={t('Ab {{v0}} hören', { v0: clock(e.time * 1000) })}
                      className="flex min-h-11 min-w-0 flex-1 items-start gap-3 rounded-lg p-1 text-left hover:bg-surface-2">
                      <span className="mt-0.5 text-accent">{e.kind === 'note' ? <NotebookPen size={16} aria-hidden /> : <Bookmark size={16} aria-hidden />}</span>
                      <span className="min-w-0 flex-1">
                        <span className="tabular flex items-center gap-1 text-xs text-muted"><Play size={11} aria-hidden />{clock(e.time * 1000)}{e.created && ` · ${fmtDate(e.created)}`}</span>
                        {e.kind === 'note' ? <>
                          {e.text && <span className="block text-sm">{e.text}</span>}
                          {e.quote && <span className="mt-1 block border-l-2 border-line pl-2 text-sm italic text-muted">{e.quote}</span>}
                        </> : <span className="block text-sm">{e.title}</span>}
                      </span>
                    </button>
                    {e.kind === 'note' && (
                      <button type="button" onClick={() => remove(e.id)} aria-label={t('Notiz löschen')} className="grid h-11 w-11 shrink-0 place-items-center rounded-lg text-muted hover:text-bad"><Trash size={16} aria-hidden /></button>
                    )}
                  </li>
                ))}
              </ul>
            </section>
          ))}
        </div>
      </>}
    </Page>
  )
}
