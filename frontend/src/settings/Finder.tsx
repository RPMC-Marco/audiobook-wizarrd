import { useState } from 'react'
import { Link } from 'react-router-dom'
import { ChevronRight, Search } from 'lucide-react'
import { t } from '../i18n'
import { useMe } from '../session'
import { find, href, where } from './registry'

/** Suche «Wo ist …?»: findet jede Einstellung und springt direkt zu ihrer Karte. */
export function Finder({ admin }: { admin: boolean }) {
  const { features } = useMe()
  const [q, setQ] = useState('')
  const hits = find(q, admin, features)
  return (
    <div>
      <label className="flex min-h-11 items-center gap-2 rounded-xl border border-line bg-surface px-3 focus-within:border-accent">
        <Search size={16} aria-hidden className="shrink-0 text-faint" />
        <span className="sr-only">{t('Einstellung suchen')}</span>
        <input type="search" value={q} onChange={e => setQ(e.target.value)} placeholder={t('Wo ist …? z. B. Papierkorb')}
          className="min-w-0 flex-1 bg-transparent text-sm outline-none placeholder:text-faint" />
      </label>
      {q.trim().length >= 2 && (
        hits.length
          ? <ul className="mt-2 overflow-hidden rounded-xl border border-line bg-surface">
            {hits.map(h => (
              <li key={h.label + h.place} className="border-t border-line first:border-t-0">
                <Link to={href(h.place, h.anchor)} onClick={() => setQ('')} className="flex min-h-12 items-center gap-3 px-4 py-2 hover:bg-surface-2">
                  <span className="flex min-w-0 flex-1 flex-col"><span className="text-sm font-medium">{h.label}</span><span className="text-xs text-muted">{where(h.place)}</span></span>
                  <ChevronRight size={16} aria-hidden className="shrink-0 text-faint" />
                </Link>
              </li>
            ))}
          </ul>
          : <p className="mt-2 px-1 text-sm text-muted">{t('Nichts gefunden.')}</p>
      )}
    </div>
  )
}
