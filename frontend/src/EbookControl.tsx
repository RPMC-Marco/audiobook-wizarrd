import { useState } from 'react'
import { createPortal } from 'react-dom'
import { BookOpen, BookX, ListFilter, Loader2 } from 'lucide-react'
import { api, type Book } from './api'
import { SearchDialog } from './SearchDialog'
import { useAdmin } from './session'
import { t } from './i18n'

export type EbookBook = Pick<Book, 'id' | 'title' | 'sequence' | 'state' | 'epub' | 'no_ebook' | 'ebook'>
const btn = 'inline-flex min-h-9 items-center gap-1.5 rounded-lg border border-line px-3 text-xs font-semibold hover:border-accent hover:text-accent disabled:opacity-60'

/** EPUB zum vorhandenen Hörbuch: Kennzeichen, laufender Download oder Knopf für die Suche auf Usenet. */
export function EbookControl({ b, onChange }: { b: EbookBook; onChange: () => void }) {
  const [busy, setBusy] = useState(false)
  const [pick, setPick] = useState(false)
  const [res, setRes] = useState<{ started: boolean; message: string } | null>(null)
  const chip = 'inline-flex items-center gap-1 rounded-full bg-surface-2 px-2.5 py-1 text-xs font-medium text-muted'
  const admin = useAdmin()
  if (b.epub) return <span className={chip} title={b.state === 'owned' ? t('Im Buchordner liegt ein E-Book (EPUB)') : t('Das E-Book (EPUB) liegt schon im künftigen Buchordner; das Hörbuch folgt, sobald es erschienen ist')}><BookOpen size={12} aria-hidden />{b.state === 'owned' ? 'EPUB' : t('EPUB vorab')}</span>
  if (b.state !== 'owned' || !admin) return null
  const mark = async (none: boolean) => {
    setBusy(true)
    try { await api('/ebooks/none', { method: 'POST', body: JSON.stringify({ ids: [b.id], none }) }); onChange() }
    catch (e) { setRes({ started: false, message: (e as Error).message }) }
    finally { setBusy(false) }
  }
  if (b.no_ebook) return (
    <>
      <span className={chip} title={t('Von Hand gesetzt: zählt nicht als fehlend, ABW sucht kein E-Book')}><BookX size={12} aria-hidden />{t('Kein E-Book vorhanden')}</span>
      <button type="button" onClick={() => mark(false)} disabled={busy} className={btn}>{t('Doch suchen')}</button>
    </>
  )
  if (b.ebook?.state === 'loading' || res?.started) return <span className={chip} title={res?.message ?? t('Das EPUB wird über Usenet geladen, geprüft und in den Buchordner gelegt')}><Loader2 size={12} aria-hidden className="animate-spin" />{t('EPUB lädt')}</span>
  const last = res?.message ?? b.ebook?.message
  const find = async () => {
    setBusy(true)
    try { setRes(await api<{ started: boolean; message: string }>(`/books/${b.id}/ebook`, { method: 'POST' })) }
    catch (e) { setRes({ started: false, message: (e as Error).message }) }
    finally { setBusy(false) }
  }
  return (
    <>
      <button type="button" onClick={find} disabled={busy} title={last ? t('Letzte Suche: {{v0}}', { v0: last }) : t('Sucht das EPUB zu diesem Hörbuch (Usenet, sonst EBookBay und Internet Archive) und legt es in den Buchordner')}
        className="inline-flex min-h-9 items-center gap-1.5 rounded-lg border border-line px-3 text-xs font-semibold hover:border-accent hover:text-accent disabled:opacity-60">
        {busy ? <Loader2 size={13} aria-hidden className="animate-spin" /> : <BookOpen size={13} aria-hidden />}{busy ? t('Sucht EPUB…') : t('EPUB suchen')}
      </button>
      <button type="button" onClick={() => setPick(true)} title={t('Zeigt alle EPUB-Treffer aller Quellen, auch die unsicheren, zum Auswählen von Hand')}
        className="inline-flex min-h-9 items-center gap-1.5 rounded-lg border border-line px-3 text-xs font-semibold hover:border-accent hover:text-accent">
        <ListFilter size={13} aria-hidden />{t('EPUB wählen')}
      </button>
      <button type="button" onClick={() => mark(true)} disabled={busy} className={`${btn} text-muted`}
        title={t('Zu diesem Hörbuch gibt es kein E-Book, z. B. Naturgeräusche oder ein Hörspiel. ABW sucht dann nicht mehr danach.')}>
        <BookX size={13} aria-hidden />{t('Gibt es nicht')}
      </button>
      {res && !res.started && <span role="status" className="basis-full text-xs text-muted">{res.message}</span>}
      {pick && createPortal(<SearchDialog kind="ebook" books={[b as Book]} initial={b.id} onClose={() => setPick(false)} onStarted={onChange} />, document.body)}
    </>
  )
}
