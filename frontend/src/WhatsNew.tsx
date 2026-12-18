import { useEffect, useState } from 'react'
import { Sparkles, Smartphone } from 'lucide-react'
import { api } from './api'
import { useAdmin } from './session'
import { Button } from './ui'
import { t } from './i18n'
import { pending, setNewsOpener, type NewsRelease, type NewsState } from './whatsnew'

/** Popup «Was ist neu»: nach einem Update einmal je Benutzer, mit allem, was er seit dem letzten Mal verpasst hat. */
export function WhatsNew() {
  const admin = useAdmin()
  const [state, setState] = useState<NewsState | null>(null)
  const [shown, setShown] = useState<NewsRelease[] | null>(null)

  useEffect(() => {
    api<NewsState>('/news').then(s => {
      setState(s)
      const list = pending(s, admin)
      if (list.length) setShown(list)
      else if (s.seen !== s.server || (s.app && s.app !== s.app_seen)) markSeen(s)  // nichts für diese Rolle: still als gesehen merken
    }).catch(() => {})
  }, [admin])
  useEffect(() => {
    setNewsOpener(() => { if (state) setShown(pending(state, admin, true)) })
    return () => setNewsOpener(null)
  }, [state, admin])
  const close = () => {
    setShown(null)
    if (state) markSeen(state)
  }
  useEffect(() => {
    if (!shown) return
    const key = (e: KeyboardEvent) => { if (e.key === 'Escape') close() }
    window.addEventListener('keydown', key)
    return () => window.removeEventListener('keydown', key)
  })

  if (!shown) return null
  return (
    <div className="anim-fade fixed inset-0 z-50 flex items-end justify-center bg-black/60 p-4 sm:items-center" onClick={close}>
      <div role="dialog" aria-modal="true" aria-labelledby="abw-news-title" onClick={e => e.stopPropagation()}
        className="anim-rise flex max-h-[85dvh] w-full max-w-lg flex-col rounded-2xl border border-line bg-surface shadow-2xl">
        <h2 id="abw-news-title" className="flex items-center gap-2 px-5 pt-5 text-lg font-semibold">
          <Sparkles size={18} className="text-accent" aria-hidden />{t('Was ist neu')}
        </h2>
        <div className="min-h-0 flex-1 space-y-4 overflow-y-auto px-5 py-4">
          {shown.length === 0 && <p className="text-sm text-muted">{t('Gerade gibt es nichts Neues.')}</p>}
          {shown.map(r => (
            <section key={r.version ?? `app-${r.app}`}>
              <h3 className="mb-1.5 flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wider text-muted">
                {r.app && <Smartphone size={13} aria-hidden />}
                {r.app ? t('App {{v0}}', { v0: r.app }) : t('Version {{v0}}', { v0: r.version })}
              </h3>
              <ul className="list-disc space-y-1 pl-5 text-sm leading-relaxed">
                {r.items.map(i => <li key={i.text}>{i.text}</li>)}
              </ul>
            </section>
          ))}
        </div>
        <div className="flex justify-end border-t border-line px-5 py-3">
          <Button variant="primary" autoFocus onClick={close}>{t('Verstanden')}</Button>
        </div>
      </div>
    </div>
  )
}

function markSeen(s: NewsState) {
  api('/news/seen', { method: 'POST', body: JSON.stringify({ server: s.server, app: s.app }) }).catch(() => {})
}
