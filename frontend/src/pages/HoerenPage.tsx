import { Link } from 'react-router-dom'
import { ChevronRight, Headphones, Pause, Play, Send, Star, WifiOff } from 'lucide-react'
import { useEffect, useState } from 'react'
import { useData } from '../api'
import { useFeature } from '../session'
import { Cover, Empty, Page, SkeletonGrid } from '../ui'
import { t } from '../i18n'
import { chapterIndex, cue, play, toggle, usePlayer } from '../player/store'
import { openPlayer } from '../player/host'
import { clock, endsAt, hoursLeft } from '../player/ui'
import { ToReadList, type Overview as ToRead } from './ToReadPage'
import { OfflineMark } from '../player/offline'
import { GoalsCard } from '../Goals'
import { ShelvesSection } from '../Shelves'

interface Entry {
  key: string; series: string | null; series_id?: number | null; author: string | null; cover: string | null; from?: string[]; pinned?: boolean; next_series?: boolean
  stats?: { done: number; total: number; min_left: number }
  book: { id: number; title: string; sequence: string | null; runtime_min: number | null; state: string; abs_item_id: string | null; progress: number | null }
}

/** Startseite «Hören»: laufendes Buch, «Als Nächstes», darunter die ganze Liste «To Read» und die Knöpfe Bewerten und Weiterempfehlen.
 *  Beide Listen kommen zuerst aus dem Zwischenspeicher des Geräts und werden danach still aktualisiert. */
export default function HoerenPage() {
  const { state: st } = usePlayer()
  const toread = useData<ToRead>('/toread', 60000, true)
  const { data, loading } = toread
  const ready = ((data?.next ?? []) as unknown as Entry[]).filter(x => x.book.state === 'owned' && x.book.abs_item_id)
  // Steht nichts im Bestand auf der Liste, liefert der Server das zuletzt angefangene Buch
  const last = data?.resume as unknown as Entry | null | undefined
  const resume = !st.bookId ? ready[0] ?? (last?.book.state === 'owned' && last.book.abs_item_id ? last : null) : null
  // Nach dem laufenden oder zuletzt gehörten Band: die weiteren Bände seiner Serie, dann die nächste Serie
  const cur = st.bookId ?? resume?.book.id ?? null
  const after = useData<{ next: Entry[] }>(cur ? `/player/book/${cur}/queue` : null, 60000, true)
  const queue = after.data?.next ?? []
  const start = (id: number) => { play(id); openPlayer() }
  const online = useOnline()
  return (
    <Page title={t('Hören')} subtitle={t('Weiterhören, was als Nächstes kommt, deine Liste To Read und Empfehlungen.')}>
      {!online && (
        <p className="mb-4 flex items-center gap-2 rounded-xl border border-line bg-surface px-4 py-3 text-sm text-muted">
          <WifiOff size={16} aria-hidden className="shrink-0" />{st.offline ? t('Kein Netz: Es spielen nur offline geladene Bücher. Gehörtes wird später übertragen.') : t('Kein Netz: Die Übersicht zeigt den letzten Stand.')}
        </p>
      )}
      <section className="mb-8">
        {st.bookId ? <Current /> : resume ? (
          <div className="flex items-center gap-4 rounded-2xl border border-line bg-surface p-4">
            {/* Ein Tipp auf die Kachel öffnet den Player mit dem Buch, ohne abzuspielen */}
            <button type="button" onClick={() => { cue(resume.book.id); openPlayer() }} className="flex min-w-0 flex-1 items-center gap-4 text-left" aria-label={t('Player öffnen')}>
              <Cover src={resume.cover ?? `/api/cover/${resume.book.abs_item_id}`} alt={resume.book.title} className="w-[80px] shrink-0 rounded-xl sm:w-[96px]" />
              <span className="min-w-0 flex-1">
                <span className="block text-xs font-semibold uppercase tracking-wider text-accent">{(resume.book.progress ?? 0) > 0 ? t('Weiterhören') : t('Als Nächstes')}</span>
                <span className="mt-1 flex items-center gap-2 text-lg font-semibold"><span className="truncate">{resume.series && resume.book.sequence ? `${resume.series} ${resume.book.sequence}` : resume.book.title}</span><OfflineMark bookId={resume.book.id} /></span>
                <span className="block truncate text-sm text-muted">{[resume.series && resume.book.title, resume.author].filter(Boolean).join(' · ')}</span>
                {(resume.book.progress ?? 0) > 0 && <span className="mt-2 block h-1.5 max-w-64 overflow-hidden rounded-full bg-surface-2"><span className="block h-full bg-accent" style={{ width: `${Math.round((resume.book.progress ?? 0) * 100)}%` }} /></span>}
              </span>
            </button>
            <button type="button" onClick={() => start(resume.book.id)} aria-label={t('{{v0}} abspielen', { v0: resume.book.title })}
              className="grid h-[56px] w-[56px] shrink-0 place-items-center rounded-full bg-text text-bg"><Play size={24} fill="currentColor" aria-hidden className="translate-x-0.5" /></button>
          </div>
        ) : loading ? <SkeletonGrid n={2} /> : (
          <Empty title={t('Nichts zum Hören geplant')} text={t('Setze eine Serie auf «To Read», dann erscheint hier der nächste Band zum Abspielen.')} />
        )}
      </section>

      <GoalsCard />

      {queue.length > 0 && (
        <section className="mb-8">
          <h2 className="mb-2 text-lg font-semibold">{t('Als Nächstes')}</h2>
          <ul className="overflow-hidden rounded-xl border border-line bg-surface">
            {queue.slice(0, 8).map(x => (
              <li key={x.key} className="flex items-center gap-3 border-t border-line px-3 py-2.5 first:border-t-0">
                <Cover src={x.cover ?? `/api/cover/${x.book.abs_item_id}`} alt={x.book.title} className="w-[48px] shrink-0 rounded-md" />
                <div className="min-w-0 flex-1">
                  {x.next_series && <p className="text-[0.6875rem] font-semibold uppercase tracking-wider text-accent">{t('Nächste Serie')}</p>}
                  <p className="flex items-center gap-1.5 text-sm font-semibold"><span className="truncate">{x.next_series ? x.series ?? x.book.title : x.series && x.book.sequence ? `${x.series} ${x.book.sequence}` : x.book.title}</span><OfflineMark bookId={x.book.id} /></p>
                  <p className="truncate text-xs text-muted">{[x.series && x.book.title, x.author, x.book.runtime_min && t('{{n}} h', { n: Math.round(x.book.runtime_min / 60) })].filter(Boolean).join(' · ')}</p>
                </div>
                <button type="button" onClick={() => start(x.book.id)} aria-label={t('{{v0}} abspielen', { v0: x.book.title })}
                  className="grid h-10 w-10 shrink-0 place-items-center rounded-full text-accent hover:bg-surface-2"><Play size={18} aria-hidden /></button>
              </li>
            ))}
          </ul>
        </section>
      )}

      <ShelvesSection />

      <ToReadList src={toread} />

      <Actions />
    </Page>
  )
}

function useOnline() {
  const [online, setOnline] = useState(() => navigator.onLine)
  useEffect(() => {
    const on = () => setOnline(navigator.onLine)
    window.addEventListener('online', on)
    window.addEventListener('offline', on)
    return () => { window.removeEventListener('online', on); window.removeEventListener('offline', on) }
  }, [])
  return online
}

/** Bewerten (gold) und Weiterempfehlen (blau) am Ende der Übersicht. */
function Actions() {
  const ratings = useFeature('ratings')
  const open = useData<{ open: number }>(ratings ? '/ratings/count' : null, 30000).data?.open ?? 0
  const btn = 'group flex min-h-16 items-center gap-3 rounded-2xl px-4 shadow-lg shadow-black/20 ring-1 ring-inset ring-white/25 transition-[transform,filter] duration-150 hover:brightness-105 active:scale-[.98]'
  return (
    <section className="mt-2 grid gap-3 sm:grid-cols-2" aria-label={t('Bewerten und Weiterempfehlen')}>
      {ratings && <Link to="/bewertungen" className={btn}
        style={{ background: 'linear-gradient(135deg, #fde68a, #fbbf24 45%, #d97706)', color: '#3a2500' }}>
        <Star size={22} fill="currentColor" aria-hidden className="shrink-0" />
        <span className="min-w-0 flex-1">
          <span className="block font-semibold">{t('Bewerten')}</span>
          <span className="block text-xs opacity-80">{open ? t('{{n}} Bücher warten auf deine Bewertung', { n: open }) : t('Alle gehörten Bücher sind bewertet')}</span>
        </span>
        {open > 0 && <span className="tabular rounded-full bg-black/15 px-2 py-0.5 text-sm font-bold">{open}</span>}
        <ChevronRight size={18} aria-hidden className="shrink-0 transition-transform group-hover:translate-x-0.5" />
      </Link>}
      <Link to="/to-read/empfehlen" className={btn}
        style={{ background: 'linear-gradient(135deg, #7cc4ff, #3b82f6 50%, #1d4ed8)', color: '#ffffff' }}>
        <Send size={21} aria-hidden className="shrink-0" />
        <span className="min-w-0 flex-1">
          <span className="block font-semibold">{t('Weiterempfehlen')}</span>
          <span className="block text-xs opacity-80">{t('Gehörte Serien anderen empfehlen')}</span>
        </span>
        <ChevronRight size={18} aria-hidden className="shrink-0 transition-transform group-hover:translate-x-0.5" />
      </Link>
    </section>
  )
}

function Current() {
  const { state: st } = usePlayer()
  const ch = st.info?.chapters ?? []
  const i = chapterIndex(ch, st.positionMs / 1000)
  const left = (st.durationMs - st.positionMs) / st.speed
  const pct = st.durationMs ? (st.positionMs / st.durationMs) * 100 : 0
  return (
    <div className="flex items-center gap-4 rounded-2xl border border-line bg-surface p-4">
      <button type="button" onClick={openPlayer} className="flex min-w-0 flex-1 items-center gap-4 text-left" aria-label={t('Player öffnen')}>
        <Cover src={st.cover} alt={st.title} className="w-[80px] shrink-0 rounded-xl sm:w-[96px]" />
        <span className="min-w-0 flex-1">
          <span className="flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wider text-accent"><Headphones size={13} aria-hidden />{st.playing ? t('Läuft') : t('Pausiert')}</span>
          <span className="mt-1 block truncate text-lg font-semibold">{st.title}</span>
          <span className="block truncate text-sm text-muted">
            {ch.length ? t('Kapitel {{a}} von {{b}}', { a: i + 1, b: ch.length }) : st.author}{st.durationMs ? ` · ${t('noch {{v0}}', { v0: hoursLeft(left) })}` : ''}
          </span>
          <span className="mt-2 block h-1.5 max-w-64 overflow-hidden rounded-full bg-surface-2"><span className="block h-full bg-accent" style={{ width: `${pct}%` }} /></span>
          <span className="tabular mt-1 block text-xs text-faint">{clock(st.positionMs)} · {t('Buch endet {{v0}}', { v0: endsAt(left) })}</span>
        </span>
      </button>
      <button type="button" onClick={toggle} aria-label={st.playing ? t('Pause') : t('Abspielen')} className="grid h-[56px] w-[56px] shrink-0 place-items-center rounded-full bg-text text-bg">
        {st.playing ? <Pause size={22} fill="currentColor" aria-hidden /> : <Play size={24} fill="currentColor" aria-hidden className="translate-x-0.5" />}
      </button>
    </div>
  )
}
