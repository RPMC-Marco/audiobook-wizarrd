import { useState } from 'react'
import { Link } from 'react-router-dom'
import { fmtDate, useData } from '../api'
import { Chip, Cover, Empty, ErrorBox, LangTag, Page } from '../ui'
import { t } from '../i18n'
import { textDate } from '../dates'
import { CalendarFeed } from '../CalendarFeed'
import { PAST, pastLabel } from '../calendarPast'

interface Entry { state: string; series_id: number; series: string; lang: string; monitored: boolean; title: string; sequence: string | null; release_date: string | null; cover: string | null; author: string }

const PAST_KEY = 'abw-calendar-past'
const STATE: Record<string, [string, string]> = {
  owned: ['Im Bestand', 'var(--ok)'], missing: ['Fehlt', 'var(--warn)'], downloading: ['Lädt herunter', 'var(--load)'], review: ['Prüfen', 'var(--review)'],
  searching: ['Sucht', 'var(--search)'], failed: ['Fehlgeschlagen', 'var(--bad)'],
}

function storedPast(): number {
  try { const v = Number(localStorage.getItem(PAST_KEY)); return (PAST as readonly number[]).includes(v) && localStorage.getItem(PAST_KEY) !== null ? v : 30 } catch { return 30 }
}

export default function CalendarPage() {
  const [past, setPastState] = useState(storedPast)
  const setPast = (d: number) => {
    setPastState(d)
    try { localStorage.setItem(PAST_KEY, String(d)) } catch { /* privat: nur für diese Sitzung */ }
  }
  const { data, error, loading, reload } = useData<Entry[]>(`/calendar?past=${past}`)
  const [all, setAll] = useState(false)
  const shown = (data ?? []).filter(e => all || e.monitored)
  const list = shown.filter(e => e.state === 'upcoming')
  const released = shown.filter(e => e.state !== 'upcoming').reverse()  // neueste zuerst
  const groups = new Map<string, Entry[]>()
  for (const e of list) {
    const key = e.release_date ? textDate(e.release_date, { month: 'long', year: 'numeric' }) : t('Angekündigt, Termin offen')
    groups.set(key, [...(groups.get(key) ?? []), e])
  }
  if (released.length) groups.set(t('Erschienen'), released)
  const days = (d: string) => Math.ceil((new Date(d).getTime() - Date.now()) / 86400000)
  const when = (d: string) => {
    const n = days(d)
    return n === 1 ? t('morgen') : n > 1 ? t('in {{n}} Tagen', { n }) : n === 0 ? t('heute') : n === -1 ? t('gestern') : t('vor {{n}} Tagen', { n: -n })
  }
  return (
    <Page title={t('Kalender')} subtitle={data ? t('{{v0}} angekündigte Bände', { v0: list.length }) : t('Termine werden geladen')}>
      <div className="mb-4"><CalendarFeed /></div>
      <div className="mb-5 flex gap-2">
        <Chip active={!all} onClick={() => setAll(false)}>{t('Überwachte Fassungen')}</Chip>
        <Chip active={all} onClick={() => setAll(true)}>{t('Alle Sprachen')}</Chip>
      </div>
      <div className="-mt-3 mb-5 flex flex-wrap items-center gap-2">
        <span className="text-sm text-muted">{t('Erschienene Bände zeigen')}</span>
        {PAST.map(d => <Chip key={d} active={past === d} onClick={() => setPast(d)}>{pastLabel(d)}</Chip>)}
      </div>
      {error && !data ? <ErrorBox message={error} onRetry={reload} /> : loading && !data ? <div className="skeleton h-64 rounded-2xl" />
        : list.length + released.length === 0 ? <Empty title={t('Keine angekündigten Bände')} text={t('Sobald Audible einen neuen Band einer überwachten Serie ankündigt, steht er hier. Die Serien werden alle sechs Stunden geprüft.')} />
        : [...groups.entries()].map(([month, items]) => (
          <section key={month} className="mb-8">
            <h2 className="sticky top-0 z-10 lg:top-[60px] -mx-1 mb-3 bg-bg/95 px-1 py-2 text-lg font-semibold capitalize backdrop-blur">{month} <span className="tabular text-sm font-normal text-muted">{items.length}</span></h2>
            <ul className="grid grid-cols-1 gap-3 md:grid-cols-2 2xl:grid-cols-3">
              {items.map(e => (
                <li key={e.series_id + e.lang + e.title}>
                  <Link to={`/serie/${e.series_id}`} className="flex gap-3 rounded-xl border border-line bg-surface p-3 transition hover:border-faint">
                    <Cover src={e.cover} alt={e.title} className="h-20 w-20 shrink-0 rounded-lg" />
                    <div className="min-w-0 flex-1">
                      <p className="flex items-center gap-2 text-xs text-muted"><LangTag lang={e.lang} /><span className="truncate">{e.series}{e.sequence ? t(', Band {{v0}}', { v0: e.sequence }) : ''}</span></p>
                      <p className="mt-1 line-clamp-2 text-[0.9375rem] font-semibold leading-snug">{e.title}</p>
                      <p className="mt-1 text-xs text-muted">{e.author === 'Unbekannt' ? t('Unbekannt') : e.author}</p>
                    </div>
                    {e.release_date && (
                      <div className="shrink-0 text-right">
                        <p className="tabular text-sm font-semibold" style={{ color: e.state === 'upcoming' ? 'var(--info)' : 'var(--muted)' }}>{fmtDate(e.release_date)}</p>
                        <p className="tabular text-xs text-muted">{when(e.release_date)}</p>
                        {STATE[e.state] && <p className="mt-1 text-xs font-semibold" style={{ color: STATE[e.state][1] }}>{t(STATE[e.state][0])}</p>}
                      </div>
                    )}
                  </Link>
                </li>
              ))}
            </ul>
          </section>
        ))}
    </Page>
  )
}
