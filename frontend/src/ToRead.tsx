import { createContext, useContext, useState } from 'react'
import { BookmarkCheck, BookmarkPlus, Loader2 } from 'lucide-react'
import { useFeature } from './session'
import { useLists } from './Lists'
import { api } from './api'
import { roundBtn, rowBtn, type Look } from './ui'
import { t } from './i18n'

/** Schlüssel der Einträge auf den Wiedergabelisten («e12» = Fassung 12, «b40» = Buch 40) und ein Auffrischen danach. */
export const ToReadKeys = createContext<{ keys: Set<string>; reload: () => void }>({ keys: new Set(), reload: () => {} })

/** Knopf «Auf die Liste»: setzt eine ganze Serie (Fassung) oder ein Einzelbuch auf eine Liste oder nimmt es wieder herunter.
 *  Bei mehreren Listen fragt er, auf welche. */
export function ToReadButton({ kind, id, title, look = 'button' }: { kind: 'edition' | 'book'; id: number; title: string; look?: Look }) {
  const { keys, reload } = useContext(ToReadKeys)
  const key = `${kind[0]}${id}`
  const [over, setOver] = useState<boolean | null>(null)
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState<string | null>(null)
  const on = over ?? keys.has(key)
  const listen = useFeature('listen')
  const { choose, lists, reload: reloadLists } = useLists()
  if (!listen) return null  // Listen gehören zu «Hören»
  const toggle = async (ev: React.MouseEvent) => {
    ev.preventDefault(); ev.stopPropagation()
    const to = await choose(title, key)
    if (!to) return
    const off = to.list ? !!to.remove : on
    setBusy(true); setErr(null)
    try {
      if (off) await api(`/toread/${kind}/${id}${to.list ? `?list=${to.list}` : ''}`, { method: 'DELETE' })
      else await api('/toread', { method: 'POST', body: JSON.stringify({ kind, id, list: to.list }) })
      setOver(!off || lists.some(x => x.id !== to.list && to.list && x.keys.includes(key))); reload(); reloadLists()
    } catch (e) { setErr((e as Error).message) } finally { setBusy(false) }
  }
  const Icon = on ? BookmarkCheck : BookmarkPlus
  const text = on ? t('Auf der Liste') : t('Auf die Liste')
  return (
    <>
      <button type="button" onClick={toggle} disabled={busy} aria-pressed={on} aria-label={look === 'icon' ? text : undefined}
        title={on ? t('«{{v0}}» steht auf einer Wiedergabeliste. Klicken zum Ändern.', { v0: title }) : kind === 'edition' ? t('Setzt die Serie auf eine Wiedergabeliste; sie zeigt immer den nächsten Band, den du noch nicht gehört hast') : t('Setzt das Buch auf eine Wiedergabeliste')}
        className={look === 'icon' ? `${roundBtn} ${on ? 'text-accent!' : ''}` : look === 'row' ? rowBtn : `inline-flex min-h-9 items-center gap-1.5 rounded-lg border px-3 text-xs font-semibold transition-colors disabled:opacity-50 ${
          on ? 'border-accent text-accent' : 'border-line hover:border-accent hover:text-accent'}`}>
        <Icon size={look === 'button' ? 14 : 20} aria-hidden className={look === 'row' && on ? 'text-accent' : ''} />{look !== 'icon' && text}
      </button>
      {err && <span role="alert" className="text-xs" style={{ color: 'var(--bad)' }}>{err}</span>}
    </>
  )
}

/** Audible-Nummern auf den Listen (Serien und ihre Bände), für die Knöpfe unter Entdecken. */
/** asins: aktueller Stand für die Knöpfe; hide: Stand beim Laden der Seite für den Filter «auf der Liste ausblenden»
 *  (so verschwindet eine Karte nicht schon beim Klick). */
export const ToReadAsins = createContext<{ asins: Set<string>; hide: Set<string>; reload: () => void }>({ asins: new Set(), hide: new Set(), reload: () => {} })

export interface DiscoverItem { asin: string; lang?: string; title?: string | null; author?: string | null; series?: string | null; cover_url?: string | null; kind?: 'book' | 'series' }

/** «Auf die Liste» unter Entdecken: setzt die Serie (oder das Einzelbuch) auf die Liste; fehlt der Titel in ABW, wird er
 *  zuerst wie mit «Hinzufügen» in die Bibliothek aufgenommen. */
export function DiscoverToReadButton({ item }: { item: DiscoverItem }) {
  const { asins, reload } = useContext(ToReadAsins)
  const [over, setOver] = useState<boolean | null>(null)
  const [busy, setBusy] = useState(false)
  const [note, setNote] = useState<string | null>(null)
  const on = over ?? asins.has(item.asin)
  const listen = useFeature('listen')
  const { choose, reload: reloadLists } = useLists()
  if (!listen) return null
  const add = async (ev: React.MouseEvent) => {
    ev.preventDefault(); ev.stopPropagation()
    if (on) return
    const to = await choose(item.series ?? item.title ?? '')
    if (!to) return
    setBusy(true); setNote(null)
    try {
      const r = await api<{ ok: boolean; pending?: boolean; message?: string; library?: boolean }>(`/toread/discover${to.list ? `?list=${to.list}` : ''}`, { method: 'POST', body: JSON.stringify(item) })
      setOver(true); reload(); reloadLists()
      setNote(r.pending ? (r.message ?? t('Vorgemerkt.')) : r.library ? t('In die Bibliothek aufgenommen und auf die Liste gesetzt.') : null)
    } catch (e) { setNote((e as Error).message) } finally { setBusy(false) }
  }
  return (
    <>
      <button type="button" onClick={add} disabled={busy || on} aria-pressed={on}
        title={on ? t('Steht auf einer Wiedergabeliste') : item.kind === 'series' ? t('Setzt die Serie auf eine Wiedergabeliste; fehlt sie in ABW, wird sie auch in die Bibliothek aufgenommen und gesucht') : t('Setzt die Serie dieses Buchs (oder das Einzelbuch) auf eine Wiedergabeliste; fehlt es in ABW, wird es auch in die Bibliothek aufgenommen und gesucht')}
        className={`flex min-h-9 w-full items-center justify-center gap-1.5 rounded-lg border text-xs font-semibold transition-colors disabled:cursor-default ${
          on ? 'border-accent text-accent' : 'border-line hover:border-accent hover:text-accent disabled:opacity-50'}`}>
        {busy ? <Loader2 size={14} aria-hidden className="animate-spin" /> : on ? <BookmarkCheck size={14} aria-hidden /> : <BookmarkPlus size={14} aria-hidden />}
        {busy ? t('Setzt…') : on ? t('Auf der Liste') : t('Auf die Liste')}
      </button>
      {note && <p role="status" className="mt-1 text-xs text-muted">{note}</p>}
    </>
  )
}
