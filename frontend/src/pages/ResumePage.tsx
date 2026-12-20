import { Link, useParams, useSearchParams } from 'react-router-dom'
import { ChevronLeft, Play } from 'lucide-react'
import { useData } from '../api'
import { Cover, ErrorBox } from '../ui'
import { t } from '../i18n'
import { clock } from '../player/ui'
import { chapterIndex, playAt } from '../player/store'
import { openPlayer } from '../player/host'

interface Info { title: string; author: string | null; series: string | null; sequence: string | null; cover: string; chapters: { start: number; end: number; title: string }[] }

/** Ziel der Links im Markdown-Export: Buch und Stelle zeigen, ein Tipp spielt dort ab.
 *  Nicht von selbst abspielen: Browser lassen Ton erst nach einem Tipp zu. */
export default function ResumePage() {
  const { id } = useParams()
  const [params] = useSearchParams()
  const sec = Math.max(0, Number(params.get('t')) || 0)
  const info = useData<Info>(id ? `/player/book/${id}` : null)
  const d = info.data
  const ch = d ? d.chapters[chapterIndex(d.chapters, sec)] : undefined
  const start = () => { playAt(Number(id), sec * 1000); openPlayer() }
  return (
    <main className="anim-page mx-auto flex w-full max-w-md flex-col px-4 pb-6 pt-1">
      <Link to="/hoeren" className="-ml-2 inline-flex min-h-11 items-center gap-1 self-start rounded-lg px-2 text-sm text-muted hover:text-text">
        <ChevronLeft size={18} aria-hidden />{t('Hören')}
      </Link>
      {info.error && <div className="mt-6"><ErrorBox message={info.error} onRetry={info.reload} /></div>}
      {!d && !info.error && <div className="mt-6 aspect-square w-64 max-w-[70vw] animate-pulse self-center rounded-2xl bg-surface-2" />}
      {d && (
        <div className="mt-4 flex flex-col items-center text-center">
          <Cover src={d.cover} alt={d.title} className="w-64 max-w-[70vw] rounded-2xl shadow-lg" />
          <h1 className="mt-5 text-xl font-semibold">{d.series && d.sequence ? `${d.series} ${d.sequence}` : d.title}</h1>
          <p className="text-sm text-muted">{[d.series && d.title, d.author].filter(Boolean).join(' · ')}</p>
          <p className="tabular mt-3 text-sm">{clock(sec * 1000)}{ch?.title ? ` · ${ch.title}` : ''}</p>
          <button type="button" onClick={start}
            className="mt-5 inline-flex h-12 items-center gap-2 rounded-full bg-accent-strong px-6 text-sm font-semibold text-on-accent">
            <Play size={18} fill="currentColor" aria-hidden />{t('Ab {{v0}} abspielen', { v0: clock(sec * 1000) })}
          </button>
        </div>
      )}
    </main>
  )
}
