/** Offline-Bücher in der Android-App: Assistent beim ersten Start, Verwaltung in den Einstellungen, Status in Listen.
 *  Die App lädt selbst: das aktuelle Buch, die nächsten 3 Bände der Serie, am Serienende den ersten Band der nächsten. */
import { useState } from 'react'
import { ArrowDownToLine, Clock, HardDrive, Headphones, Pin, PinOff, RefreshCw, Settings, Signal, Trash2, TriangleAlert, Wifi, CircleCheck } from 'lucide-react'
import { Link } from 'react-router-dom'
import { Button, Cover, Empty, Page, Section, SkeletonGrid, ask } from '../ui'
import { locale, t } from '../i18n'
import { offlineBook, offlineCommand, usePlayer, type Offline, type OfflineBook } from './store'

const gb = (bytes: number) => (bytes / 1e9).toLocaleString(locale(), { maximumFractionDigits: 1 })

function NetworkChoice({ value, onChange }: { value: Offline['network']; onChange: (v: 'wifi' | 'any') => void }) {
  const opt = (v: 'wifi' | 'any', icon: React.ReactNode, title: string, text: string) => (
    <button type="button" role="radio" aria-checked={value === v} onClick={() => onChange(v)}
      className={`flex min-h-16 w-full items-center gap-3 rounded-xl border px-4 py-3 text-left transition-colors ${value === v ? 'border-accent bg-accent/10' : 'border-line bg-surface hover:border-faint'}`}>
      <span className={value === v ? 'text-accent' : 'text-muted'}>{icon}</span>
      <span className="min-w-0 flex-1"><span className="block text-sm font-semibold">{title}</span><span className="block text-xs text-muted">{text}</span></span>
    </button>
  )
  return (
    <div role="radiogroup" aria-label={t('Netz für Downloads')} className="grid gap-2">
      {opt('wifi', <Wifi size={22} aria-hidden />, t('Nur im WLAN'), t('Downloads warten, bis das Handy im WLAN ist.'))}
      {opt('any', <Signal size={22} aria-hidden />, t('WLAN und mobile Daten'), t('Lädt auch unterwegs, das kann viel Datenvolumen brauchen.'))}
    </div>
  )
}

function LimitSlider({ value, onChange }: { value: number; onChange: (v: number) => void }) {
  return (
    <label className="block">
      <span className="flex items-baseline justify-between text-sm"><span>{t('Speicherrahmen')}</span><span className="tabular text-lg font-semibold">{value} GB</span></span>
      <input type="range" min={3} max={10} step={1} value={value} onChange={e => onChange(Number(e.target.value))}
        className="mt-2 w-full accent-[var(--accent)]" aria-valuetext={`${value} GB`} />
      <span className="flex justify-between text-xs text-faint"><span>3 GB</span><span>10 GB</span></span>
    </label>
  )
}

function Rules() {
  return (
    <ol className="list-decimal space-y-1.5 pl-5 text-sm text-muted">
      <li>{t('Die App lädt das aktuelle Buch und die nächsten 3 Bände der Serie. Am Serienende kommt der erste Band der nächsten Serie.')}</li>
      <li>{t('Ein fertig gehörtes Buch wird sofort gelöscht, dazu alle Bücher, die nicht zur aktuellen oder nächsten Serie gehören. Von Hand geladene Bücher bleiben dabei.')}</li>
      <li>{t('Andere Bücher verschwinden 4 Wochen nach dem letzten Hören (nie gehört: 4 Wochen nach dem Download).')}</li>
      <li>{t('Ist der Rahmen voll, macht das am längsten nicht gehörte Buch Platz. Das aktuelle und das nächste Buch bleiben.')}</li>
      <li>{t('Angeheftete Bücher («Offline behalten») zählen zum Rahmen und werden nie automatisch gelöscht.')}</li>
      <li>{t('Ein von Hand gelöschtes Buch lädt die App erst wieder, wenn du es hörst.')}</li>
    </ol>
  )
}

/** Beim ersten Start (und nach Updates mit neuen Fragen) nur die Schritte, die noch offen sind. */
export function OfflineWizard() {
  const { state: st } = usePlayer()
  const o = st.offline
  const [later, setLater] = useState(() => { try { return sessionStorage.getItem('abw-offline-later') === '1' } catch { return false } })
  const [network, setNetwork] = useState<Offline['network']>(null)
  const [limit, setLimit] = useState(5)
  const [step, setStep] = useState(0)
  if (!o || o.configured || later) return null
  const steps: ('network' | 'limit' | 'rules')[] = [...(o.network ? [] : ['network' as const]), ...(o.limitGb == null ? ['limit' as const] : []), 'rules']
  const cur = steps[Math.min(step, steps.length - 1)]
  const last = cur === 'rules'
  const skip = () => { try { sessionStorage.setItem('abw-offline-later', '1') } catch { /* nur jetzt */ } setLater(true) }
  const finish = () => offlineCommand({ action: 'offlineSetup', network: network ?? o.network ?? undefined, limitGb: o.limitGb ?? limit })
  return (
    <div className="anim-fade fixed inset-0 z-[80] flex items-end justify-center bg-black/60 sm:items-center" role="dialog" aria-modal="true" aria-label={t('Offline hören einrichten')}>
      <div className="anim-sheet w-full max-w-md rounded-t-2xl border border-line bg-bg p-5 pb-[max(1.25rem,env(safe-area-inset-bottom))] sm:rounded-2xl">
        <p className="text-xs font-semibold uppercase tracking-wider text-accent">{t('Schritt {{a}} von {{b}}', { a: steps.indexOf(cur) + 1, b: steps.length })}</p>
        <h2 className="mt-1 flex items-center gap-2 text-xl font-semibold"><ArrowDownToLine size={20} aria-hidden />{t('Offline hören einrichten')}</h2>
        <div className="mt-4">
          {cur === 'network' && <>
            <p className="mb-3 text-sm text-muted">{t('Wann darf die App Hörbücher herunterladen?')}</p>
            <NetworkChoice value={network} onChange={setNetwork} />
          </>}
          {cur === 'limit' && <>
            <p className="mb-3 text-sm text-muted">{t('Wie viel Platz dürfen Hörbücher auf dem Handy belegen? Ein Hörbuch braucht meist 0,3 bis 1 GB.')}</p>
            <LimitSlider value={limit} onChange={setLimit} />
            <p className="mt-2 text-xs text-faint">{t('Frei auf dem Gerät: {{v0}} GB', { v0: gb(o.free) })}</p>
          </>}
          {cur === 'rules' && <>
            <p className="mb-3 text-sm text-muted">{t('So hält die App die Bücher bereit:')}</p>
            <Rules />
          </>}
        </div>
        <div className="mt-6 flex items-center gap-2">
          <button type="button" onClick={skip} className="min-h-10 px-2 text-sm text-muted hover:text-text">{t('Später')}</button>
          <span className="flex-1" />
          {step > 0 && <Button onClick={() => setStep(step - 1)}>{t('Zurück')}</Button>}
          <Button variant="primary" disabled={cur === 'network' && !network} onClick={() => last ? finish() : setStep(step + 1)}>
            {last ? t('Fertig') : t('Weiter')}
          </Button>
        </div>
      </div>
    </div>
  )
}

const stateText = (b: OfflineBook) => b.state === 'done' ? t('offline verfügbar')
  : b.state === 'loading' ? t('lädt {{n}} %', { n: Math.round(b.progress * 100) })
  : b.state === 'waiting' ? (b.error ? t(b.error) : t('wartet'))
  : b.state === 'wanted' ? t('wird geladen') : t(b.error || 'Fehler')

/** Kleines Zeichen neben einem Buch: geladen, lädt, wartet oder Fehler. Nichts, wenn das Buch nicht auf dem Gerät ist. */
export function OfflineMark({ bookId }: { bookId: number }) {
  usePlayer()
  const b = offlineBook(bookId)
  if (!b) return null
  const icon = b.state === 'done' ? <CircleCheck size={14} aria-hidden className="text-ok" />
    : b.state === 'error' ? <TriangleAlert size={14} aria-hidden className="text-bad" />
    : b.state === 'loading' ? <ArrowDownToLine size={14} aria-hidden className="text-accent" /> : <Clock size={14} aria-hidden className="text-muted" />
  return (
    <span className="inline-flex shrink-0 items-center gap-1 text-[0.6875rem] text-muted" title={stateText(b)}>
      {icon}{b.state === 'loading' && <span className="tabular">{Math.round(b.progress * 100)} %</span>}
      {b.pinned && <Pin size={12} aria-hidden className="text-accent" />}
      <span className="sr-only">{stateText(b)}</span>
    </span>
  )
}

/** Ein Zeichen pro Zeile in Bandlisten: Ladeknopf, solange das Buch nicht auf dem Gerät ist, danach nur noch der Zustand.
    Geladen wird ohne Anheften; das geht im Tab «Downloads». Den Befehl kennt die App ab Brücke 10,
    ältere Apps können ein Buch nur laden, indem sie es offline behalten. */
export function LoadButton({ bookId, title }: { bookId: number; title: string }) {
  const { state: st } = usePlayer()
  if (!st.offline?.configured) return null
  const b = offlineBook(bookId)
  if (b && b.state !== 'error') return <span className="grid h-10 w-10 shrink-0 place-items-center"><OfflineMark bookId={bookId} /></span>
  const old = st.appBridge < 10
  const label = old ? t('«{{v0}}» offline behalten', { v0: title }) : t('«{{v0}}» herunterladen', { v0: title })
  return (
    <button type="button" aria-label={label} title={label} onClick={() => offlineCommand(old ? { action: 'offlinePin', bookId, pinned: true } : { action: 'offlineDownload', bookId })}
      className={`grid h-10 w-10 shrink-0 place-items-center rounded-full hover:text-accent ${b ? 'text-bad' : 'text-muted'}`}>
      <ArrowDownToLine size={17} aria-hidden />
    </button>
  )
}

/** Eintrag im Menü «Mehr» des Players und im Blatt eines Buchs. */
export function PinRow({ bookId, className }: { bookId: number; className: string }) {
  const { state: st } = usePlayer()
  if (!st.offline?.configured) return null
  const pinned = !!offlineBook(bookId)?.pinned
  return (
    <button type="button" className={className} onClick={() => offlineCommand({ action: 'offlinePin', bookId, pinned: !pinned })}>
      {pinned ? <PinOff size={18} aria-hidden className="text-accent" /> : <Pin size={18} aria-hidden className="text-accent" />}
      {pinned ? t('Nicht mehr offline behalten') : t('Offline behalten')}
    </button>
  )
}

/** Einstellungen → Offline (nur in der App ab Brücke 4). */
export function OfflinePanel() {
  const { state: st } = usePlayer()
  const o = st.offline
  if (!o) return null
  const limit = o.limitGb ?? 5
  const pct = Math.min(100, (o.used / (limit * 1e9)) * 100)
  return (
    <Section title={t('Offline')} hint={o.pending ? t('{{n}} Hörstände warten auf Netz', { n: o.pending }) : undefined}>
      <div className="space-y-5 rounded-xl border border-line bg-surface p-4">
        <NetworkChoice value={o.network} onChange={network => offlineCommand({ action: 'offlineSetup', network })} />
        <LimitSlider value={limit} onChange={limitGb => offlineCommand({ action: 'offlineSetup', limitGb })} />
        <div>
          <div className="flex items-center gap-2 text-sm"><HardDrive size={15} aria-hidden className="text-muted" />
            <span className="tabular">{t('{{a}} von {{b}} GB belegt', { a: gb(o.used), b: limit })}</span></div>
          <div className="mt-2 h-2 overflow-hidden rounded-full bg-surface-2"><div className="h-full bg-accent transition-[width]" style={{ width: `${pct}%` }} /></div>
          <p className="tabular mt-1 text-xs text-faint">{t('frei auf dem Gerät: {{v0}} GB', { v0: gb(o.free) })}</p>
        </div>
        {o.reason && <p className="flex gap-2 rounded-lg bg-bad/10 px-3 py-2 text-sm text-bad"><TriangleAlert size={16} aria-hidden className="mt-0.5 shrink-0" />{t(o.reason)}</p>}
        {!o.configured && <p className="text-sm text-muted">{t('Wähle oben das Netz, dann lädt die App die nächsten Bücher.')}</p>}
        <Link to="/downloads" className="inline-flex min-h-10 items-center gap-2 text-sm font-medium text-accent hover:underline">
          <ArrowDownToLine size={15} aria-hidden />{t('Downloads auf dem Gerät ansehen ({{n}})', { n: o.books.length })}
        </Link>
        <details className="text-sm"><summary className="cursor-pointer text-muted">{t('Regeln')}</summary><div className="mt-2"><Rules /></div></details>
        <Button onClick={() => offlineCommand({ action: 'offlineSync' })}><RefreshCw size={15} aria-hidden />{t('Jetzt abgleichen')}</Button>
      </div>
    </Section>
  )
}

const label = (b: OfflineBook) => b.series && b.sequence ? `${b.series} ${b.sequence}` : b.title || `#${b.id}`

/** Unterer Tab «Downloads» (nur in der App): Bücher auf dem Gerät mit Belegung, Anheften und Löschen. */
export function DownloadsPage() {
  const { state: st } = usePlayer()
  const o = st.offline
  const subtitle = t('Hörbücher auf diesem Gerät, zum Hören ohne Netz.')
  if (!o) return (
    <Page title={t('Downloads')} subtitle={subtitle}>
      {st.native || st.oldApp ? <Empty title={t('App aktualisieren')} text={t('Downloads gibt es ab der App-Version 2.2. Installiere die neue Fassung der App.')} /> : <SkeletonGrid n={3} />}
    </Page>
  )
  const limit = o.limitGb ?? 5
  const pct = Math.min(100, (o.used / (limit * 1e9)) * 100)
  // Das Buch im Player, sonst das zuletzt gehörte auf dem Gerät
  const listening = st.bookId ?? [...o.books].filter(b => b.lastPlayedAt > 0).sort((a, b) => b.lastPlayedAt - a.lastPlayedAt)[0]?.id ?? null
  const books = [...o.books].sort((a, b) => Number(b.id === listening) - Number(a.id === listening) || b.lastPlayedAt - a.lastPlayedAt)
  const remove = async (b: OfflineBook) => {
    const text = b.id === listening
      ? st.playing && st.bookId === b.id
        ? t('Du hörst «{{v0}}» gerade. Die Wiedergabe stoppt, das Buch wird vom Gerät gelöscht und wieder heruntergeladen, sobald du weiterhörst.', { v0: label(b) })
        : t('Du hörst «{{v0}}» gerade. Es wird vom Gerät gelöscht und wieder heruntergeladen, sobald du weiterhörst.', { v0: label(b) })
      : t('«{{v0}}» vom Gerät löschen? Die App lädt es erst wieder, wenn du es hörst.', { v0: label(b) })
    if (await ask(text, t('Löschen'))) offlineCommand({ action: 'offlineDelete', bookId: b.id })
  }
  return (
    <Page title={t('Downloads')} subtitle={subtitle}>
      <div className="mb-5 rounded-2xl border border-line bg-surface p-4">
        <div className="flex items-center gap-2 text-sm"><HardDrive size={15} aria-hidden className="text-muted" />
          <span className="tabular flex-1">{t('{{a}} von {{b}} GB belegt', { a: gb(o.used), b: limit })}</span>
          <span className="tabular text-xs text-faint">{t('frei auf dem Gerät: {{v0}} GB', { v0: gb(o.free) })}</span></div>
        <div className="mt-2 h-2 overflow-hidden rounded-full bg-surface-2"><div className="h-full bg-accent transition-[width]" style={{ width: `${pct}%` }} /></div>
        {o.pending > 0 && <p className="mt-2 text-xs text-muted">{t('{{n}} Hörstände warten auf Netz', { n: o.pending })}</p>}
        {o.reason && <p className="mt-3 flex gap-2 rounded-lg bg-bad/10 px-3 py-2 text-sm text-bad"><TriangleAlert size={16} aria-hidden className="mt-0.5 shrink-0" />{t(o.reason)}</p>}
      </div>
      {!o.configured ? (
        <Empty title={t('Offline hören ist noch nicht eingerichtet')} text={t('Wähle in den Einstellungen unter «Offline» das Netz, dann lädt die App die nächsten Bücher.')} />
      ) : books.length === 0 ? (
        <Empty title={t('Noch nichts auf dem Gerät')} text={t('Die App lädt das aktuelle Buch und die nächsten Bände, sobald das passende Netz da ist.')} />
      ) : (
        <ul className="overflow-hidden rounded-xl border border-line bg-surface">
          {books.map(b => (
            <li key={b.id} className="flex items-center gap-3 border-t border-line px-3 py-2.5 first:border-t-0">
              {b.cover ? <Cover src={b.cover} alt={b.title} className="w-12 shrink-0 rounded-md" />
                : <span className="grid aspect-square w-12 shrink-0 place-items-center rounded-md bg-surface-2 text-muted"><ArrowDownToLine size={18} aria-hidden /></span>}
              <div className="min-w-0 flex-1">
                {b.id === listening && <p className="flex items-center gap-1 text-[0.6875rem] font-semibold uppercase tracking-wider text-accent"><Headphones size={12} aria-hidden />{t('Hörst du gerade')}</p>}
                <p className="flex items-center gap-1.5 text-sm font-semibold"><span className="truncate">{label(b)}</span><OfflineMark bookId={b.id} /></p>
                <p className="truncate text-xs text-muted">{[b.series && b.title, b.state !== 'done' && stateText(b), b.bytes ? `${gb(b.bytes)} GB` : null].filter(Boolean).join(' · ')}</p>
              </div>
              <button type="button" onClick={() => offlineCommand({ action: 'offlinePin', bookId: b.id, pinned: !b.pinned })}
                aria-label={b.pinned ? t('Nicht mehr offline behalten') : t('Offline behalten')} aria-pressed={b.pinned}
                className={`grid h-10 w-10 shrink-0 place-items-center rounded-full hover:bg-surface-2 ${b.pinned ? 'text-accent' : 'text-muted'}`}>
                {b.pinned ? <Pin size={17} aria-hidden fill="currentColor" /> : <Pin size={17} aria-hidden />}
              </button>
              <button type="button" onClick={() => remove(b)} aria-label={t('{{v0}} löschen', { v0: b.title })}
                className="grid h-10 w-10 shrink-0 place-items-center rounded-full text-muted hover:bg-surface-2 hover:text-bad"><Trash2 size={17} aria-hidden /></button>
            </li>
          ))}
        </ul>
      )}
      <div className="mt-5 flex flex-wrap gap-2">
        <Button onClick={() => offlineCommand({ action: 'offlineSync' })}><RefreshCw size={15} aria-hidden />{t('Jetzt abgleichen')}</Button>
        <Link to="/einstellungen" className="inline-flex min-h-10 items-center gap-2 rounded-lg px-3 text-sm font-medium text-muted hover:bg-surface hover:text-text"><Settings size={15} aria-hidden />{t('Netz und Speicherrahmen')}</Link>
      </div>
      <details className="mt-5 text-sm"><summary className="cursor-pointer text-muted">{t('Regeln')}</summary><div className="mt-2"><Rules /></div></details>
    </Page>
  )
}
