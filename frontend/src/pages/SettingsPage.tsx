import { ProgressBackup } from '../player/backup'
import { useEffect, useRef, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { Bell, ChevronLeft, ChevronRight, Compass, Download, FileUp, Headphones, KeyRound, Link2, LogOut, Palette, RefreshCw, Save, ShieldCheck,
  Smartphone, UserRound, type LucideIcon } from 'lucide-react'
import { useMe, type Feature } from '../session'
import { api, clearCache, fmtDate, useData } from '../api'
import { Button, ErrorBox, Page } from '../ui'
import { ApiKeys } from '../ApiKeys'
import { ImportRuns } from '../ImportRuns'
import { PushPanel } from '../Push'
import { setUiLang, t, UI_LANGS, uiLang } from '../i18n'
import { setDateTimeFormat, type DateFormat, type TimeFormat } from '../dates'
import { DateFormatPicker } from '../DateFormatPicker'
import { NotificationPrefs } from './NotificationsPage'
import { PlayerSettingsFields } from '../player/ui'
import { appCommand, usePlayer } from '../player/store'
import { OfflinePanel } from '../player/offline'
import { getSettings } from '../player/store'
import { Card, GroupLabel, SwitchRow, saved } from '../settings/blocks'
import { Finder } from '../settings/Finder'
import { href, where } from '../settings/registry'

interface Goodreads { user: string; shelf: string; added: number; owned: number; waiting: number; missing: { title: string; author: string | null }[] }
export interface MeInfo { id: number; user: string | null; role: 'admin' | 'user'; auth_enabled: boolean; session_days: number; min_length: number; goodreads: Goodreads; abs_name: string | null; has_password: boolean; abs_url: string }

const field = 'h-11 w-full rounded-lg border border-line bg-bg px-3 text-sm'

function Field({ id, label, hint, ...rest }: { id: string; label: string; hint?: string } & React.InputHTMLAttributes<HTMLInputElement>) {
  return (
    <div>
      <label htmlFor={id} className="mb-1 block text-sm font-semibold">{label}</label>
      <input id={id} className={field} {...rest} />
      {hint && <p className="mt-1 text-xs text-muted">{hint}</p>}
    </div>
  )
}

export function AuthPanel({ me, onChange }: { me: MeInfo; onChange: () => void }) {
  const [user, setUser] = useState(me.user ?? '')
  const [password, setPassword] = useState('')
  const [repeat, setRepeat] = useState('')
  const [current, setCurrent] = useState('')
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null)
  const [busy, setBusy] = useState(false)
  const on = me.auth_enabled
  const admin = me.role === 'admin'
  const run = async (fn: () => Promise<unknown>, done: string, reloadPage = false) => {
    setBusy(true); setMsg(null)
    try { await fn(); setMsg({ ok: true, text: done }); setPassword(''); setRepeat(''); setCurrent(''); if (reloadPage) window.location.reload(); else onChange() }
    catch (e) { setMsg({ ok: false, text: (e as Error).message }) } finally { setBusy(false) }
  }
  const save = (ev: React.FormEvent) => {
    ev.preventDefault()
    if (password !== repeat) { setMsg({ ok: false, text: t('Die beiden Passwörter sind nicht gleich.') }); return }
    run(() => api('/auth/password', { method: 'POST', body: JSON.stringify({ user, password, current }) }),
      on ? t('Passwort geändert. Deine anderen Geräte müssen sich neu anmelden.') : t('Anmeldung eingeschaltet. Dieses Gerät ist angemeldet.'), !on)
  }
  const logout = async () => { await api('/auth/logout', { method: 'POST' }); clearCache(); window.location.reload() }
  return (
    <form onSubmit={save}>
      <p className="mb-4 text-sm text-muted">
        {on
          ? t('Du bist als «{{v0}}» angemeldet ({{v1}}). Ein Gerät bleibt {{v2}} Tage angemeldet.', { v0: me.user, v1: admin ? t('Administrator') : t('Benutzer'), v2: me.session_days })
            + (me.abs_name ? t(' Verknüpft mit dem Konto «{{v0}}» in Audiobookshelf: Es gilt dasselbe Passwort wie dort. Änderst du es hier, ändert es sich auch in Audiobookshelf.', { v0: me.abs_name }) : '')
          : t('Die Anmeldung ist ausgeschaltet: Jeder im Heimnetz und über Tailscale kann ABW öffnen. Lege ein Passwort fest, bevor du ABW von aussen erreichbar machst; damit wirst du Administrator und kannst weitere Benutzer anlegen.')}
      </p>
      <div className="grid grid-cols-1 gap-4 md:grid-cols-2 xl:grid-cols-4">
        {!(on && me.abs_name) && <Field id="auth-user" label={t('Benutzername')} value={user} onChange={e => setUser(e.target.value)} autoComplete="username" autoCapitalize="none" required />}
        {on && <Field id="auth-current" label={t('Bisheriges Passwort')} type="password" value={current} onChange={e => setCurrent(e.target.value)} autoComplete="current-password" />}
        <Field id="auth-new" label={on ? t('Neues Passwort') : t('Passwort')} type="password" value={password} onChange={e => setPassword(e.target.value)}
          autoComplete="new-password" minLength={me.min_length} required hint={t('Mindestens {{v0}} Zeichen.', { v0: me.min_length })} />
        <Field id="auth-repeat" label={t('Passwort wiederholen')} type="password" value={repeat} onChange={e => setRepeat(e.target.value)} autoComplete="new-password" required />
      </div>
      {msg && <p role={msg.ok ? 'status' : 'alert'} className="mt-3 text-sm" style={{ color: msg.ok ? 'var(--ok)' : 'var(--bad)' }}>{msg.text}</p>}
      <div className="mt-4 flex flex-wrap gap-2">
        <Button type="submit" variant="primary" disabled={busy}><KeyRound size={15} aria-hidden />{on ? t('Passwort ändern') : t('Anmeldung einschalten')}</Button>
        {on && <Button onClick={logout}><LogOut size={15} aria-hidden />{t('Abmelden')}</Button>}
      </div>
    </form>
  )
}

function GoodreadsPanel({ g, onChange }: { g: Goodreads; onChange: () => void }) {
  const [user, setUser] = useState(g.user)
  const [shelf, setShelf] = useState(g.shelf)
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null)
  const [busy, setBusy] = useState(false)
  const file = useRef<HTMLInputElement>(null)
  const run = async (fn: () => Promise<string>) => {
    setBusy(true); setMsg(null)
    try { setMsg({ ok: true, text: await fn() }); onChange() } catch (e) { setMsg({ ok: false, text: (e as Error).message }) } finally { setBusy(false) }
  }
  const save = (ev: React.FormEvent) => {
    ev.preventDefault()
    run(async () => {
      await api('/me/goodreads', { method: 'POST', body: JSON.stringify({ user, shelf }) })
      return user.trim() ? t('Gespeichert. Der Abgleich läuft im Hintergrund; Treffer kommen als fehlend in die Bibliothek und werden gesucht.') : t('Goodreads-Regal entfernt.')
    })
  }
  const upload = (f: File | undefined) => {
    if (!f) return
    run(async () => {
      const r = await api<{ total: number; new: number }>('/me/goodreads/csv', { method: 'POST', body: JSON.stringify({ text: await f.text() }) })
      return t('{{v0}} Bücher im Regal «{{v1}}» gefunden, {{v2}} neu vorgemerkt. Der Abgleich mit Audible läuft im Hintergrund.', { v0: r.total, v1: shelf, v2: r.new })
    })
    if (file.current) file.current.value = ''
  }
  return (
    <div>
      <p className="mb-4 text-sm text-muted">
        {t('ABW liest die 100 zuletzt hinzugefügten Bücher deines öffentlichen Goodreads-Regals und sucht sie bei Audible. Treffer kommen als fehlend in die Bibliothek und werden mit Vorrang gesucht und geladen. Gehört ein Buch zu einer Serie, kommt die ganze Serie mit. Für längere Listen liest du einmal den Export ein (Goodreads: «My Books», «Import and export», «Export Library»).')}
      </p>
      <form onSubmit={save} className="grid grid-cols-1 items-end gap-4 md:grid-cols-[2fr_1fr_auto]">
        <Field id="gr-user" label={t('Benutzernummer oder Profil-Adresse')} value={user} onChange={e => setUser(e.target.value)}
          placeholder="https://www.goodreads.com/user/show/12345-name" hint={t('Leer lassen und speichern, um das Regal zu entfernen.')} />
        <Field id="gr-shelf" label={t('Regal')} value={shelf} onChange={e => setShelf(e.target.value)} placeholder="to-read" hint={t('Name des Regals bei Goodreads.')} />
        <div className="pb-5"><Button type="submit" variant="primary" disabled={busy}><Save size={15} aria-hidden />{t('Speichern')}</Button></div>
      </form>
      <div className="mt-2 flex flex-wrap items-center gap-2">
        <input ref={file} id="gr-file" type="file" accept=".csv,text/csv" className="sr-only" onChange={e => upload(e.target.files?.[0])} />
        <Button onClick={() => file.current?.click()} disabled={busy}><FileUp size={15} aria-hidden />{t('Export einlesen (CSV)')}</Button>
        <Button onClick={() => run(async () => { await api('/me/goodreads/sync', { method: 'POST' }); return t('Der Abgleich ist gestartet.') })} disabled={busy || (!g.user && !g.waiting)}>
          <RefreshCw size={15} aria-hidden />{t('Jetzt abgleichen')}
        </Button>
      </div>
      {msg && <p role={msg.ok ? 'status' : 'alert'} className="mt-3 text-sm" style={{ color: msg.ok ? 'var(--ok)' : 'var(--bad)' }}>{msg.text}</p>}
      <dl className="mt-4 grid grid-cols-2 gap-3 border-t border-line pt-4 text-sm sm:grid-cols-4">
        <div><dt className="text-faint">{t('In die Bibliothek aufgenommen')}</dt><dd className="tabular text-xl font-bold">{g.added}</dd></div>
        <div><dt className="text-faint">{t('Schon im Bestand')}</dt><dd className="tabular text-xl font-bold">{g.owned}</dd></div>
        <div><dt className="text-faint">{t('Warten auf den Abgleich')}</dt><dd className="tabular text-xl font-bold">{g.waiting}</dd></div>
        <div><dt className="text-faint">{t('Bei Audible nicht gefunden')}</dt><dd className="tabular text-xl font-bold">{g.missing.length}</dd></div>
      </dl>
      <ImportRuns path="/me/goodreads/runs" />
      {g.missing.length > 0 && (
        <details className="mt-3 text-sm">
          <summary className="min-h-9 cursor-pointer font-medium text-muted hover:text-text">{t('Nicht gefundene Bücher zeigen')}</summary>
          <ul className="mt-2 max-h-64 space-y-1 overflow-y-auto text-muted">
            {g.missing.map((m, i) => <li key={i}>{m.title}{m.author ? t(', {{v0}}', { v0: m.author }) : ''}</li>)}
          </ul>
        </details>
      )}
    </div>
  )
}

/** Nur in der Android-App: Serveradresse, Update, Neu laden und Offline. */
function AppPanel() {
  return (
    <>
      <div className="mt-6 flex flex-wrap gap-2">
        <Button onClick={() => appCommand('server')}><Link2 size={15} aria-hidden />{t('Serveradresse')}</Button>
        <Button onClick={() => appCommand('update')}><Download size={15} aria-hidden />{t('App-Update prüfen')}</Button>
        <Button onClick={() => appCommand('reload')}><RefreshCw size={15} aria-hidden />{t('Neu laden')}</Button>
      </div>
      <OfflinePanel />
    </>
  )
}

/** Tagespensum auf «Hören» (standardmässig aus): Zieldatum für ein Buch oder eine Serie. */
function GoalPrefs() {
  const { data, reload } = useData<{ goals_show: boolean }>('/me')
  const [err, setErr] = useState<string | null>(null)
  if (!data) return <div className="skeleton h-16 rounded-xl" />
  const set = async (v: boolean) => {
    setErr(null)
    try { await api('/me/prefs', { method: 'POST', body: JSON.stringify({ goals_show: v }) }); clearCache(); reload(); saved() } catch (e) { setErr((e as Error).message) }
  }
  return (
    <>
      <SwitchRow label={t('Tagespensum zeigen')} on={data.goals_show} onChange={set}
        hint={t('Bei einem Buch oder einer Serie ein Zieldatum setzen. «Hören» zeigt dann, wie viele Minuten du dafür jeden Tag hören musst und wie viel heute schon gehört ist.')} />
      {err && <p role="alert" className="border-t border-line px-4 py-2 text-sm" style={{ color: 'var(--bad)' }}>{err}</p>}
    </>
  )
}

/** Entdecken: was beim Hinzufügen automatisch passiert. */
function DiscoverPrefs() {
  const { data, reload } = useData<{ follow_on_add: boolean }>('/me')
  const [err, setErr] = useState<string | null>(null)
  if (!data) return <div className="skeleton h-24 rounded-xl" />
  const set = async (v: boolean) => {
    setErr(null)
    try { await api('/me/prefs', { method: 'POST', body: JSON.stringify({ follow_on_add: v }) }); clearCache(); reload(); saved() } catch (e) { setErr((e as Error).message) }
  }
  return (
    <>
      <SwitchRow label={t('Hinzugefügtes markieren')} on={data.follow_on_add} onChange={set}
        hint={t('Was du unter Entdecken hinzufügst, ist gleich markiert: Du bekommst Meldungen zu neuen Bänden und siehst es im Kalender.')} />
      {err && <p role="alert" className="border-t border-line px-4 py-2 text-sm" style={{ color: 'var(--bad)' }}>{err}</p>}
    </>
  )
}

interface DisplayInfo {
  own_date_format: string | null; own_time_format: string | null; default_date_format: DateFormat; default_time_format: TimeFormat
  date_format: string; time_format: string
}

/** Datum und Uhrzeit: eigene Wahl je Benutzer; Administratoren setzen zusätzlich den Standard für alle. */
function DateTimePrefs({ admin }: { admin: boolean }) {
  const { data, reload } = useData<DisplayInfo>('/me')
  const [err, setErr] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  if (!data) return <div className="skeleton h-32 rounded-xl" />
  const save = async (path: string, body: object) => {
    setErr(null); setBusy(true)
    try {
      const r = await api<DisplayInfo>(path, { method: 'POST', body: JSON.stringify(body) })
      clearCache()
      if (setDateTimeFormat(r.date_format, r.time_format)) location.reload()  // alle Daten neu darstellen
      else reload()
    } catch (e) { setErr((e as Error).message) } finally { setBusy(false) }
  }
  return (
    <div className="space-y-5">
      <div>
        <p className="mb-2 text-sm font-semibold">{t('Dein Format')}</p>
        <DateFormatPicker idPrefix="own" date={data.own_date_format ?? ''} time={data.own_time_format ?? ''} disabled={busy}
          inherit={{ date: data.default_date_format, time: data.default_time_format }}
          onChange={(date, time) => save('/me/prefs', { date_format: date, time_format: time })} />
        <p className="mt-2 text-sm text-muted">{t('Gilt für dein Konto auf allen Geräten, auch für Push-Meldungen. «Automatisch» folgt den Einstellungen des Browsers.')}</p>
      </div>
      {admin && <p className="text-sm text-muted">{t('Den Standard für alle Benutzer stellst du in der Verwaltung ein:')} <Link to={href('system', 'standards')} className="text-accent hover:underline">{where('system')}</Link></p>}
      {err && <p role="alert" className="text-sm" style={{ color: 'var(--bad)' }}>{err}</p>}
    </div>
  )
}

/** Darstellung und Sprache der Oberfläche, je Gerät. */
function LookPrefs() {
  const [theme, setTheme] = useState(() => document.documentElement.dataset.theme ?? 'dark')
  const pick = (v: string) => { setTheme(v); window.dispatchEvent(new CustomEvent('abw-theme', { detail: v })) }
  const seg = (on: boolean) => `min-h-11 rounded-lg text-sm font-semibold ${on ? 'bg-accent-strong text-on-accent' : 'text-muted hover:text-text'}`
  return (
    <div className="space-y-5">
      <div>
        <p className="mb-2 text-sm font-semibold">{t('Design')}</p>
        <div role="radiogroup" aria-label={t('Design')} className="grid max-w-sm grid-cols-2 gap-1 rounded-xl bg-bg p-1">
          <button type="button" role="radio" aria-checked={theme === 'dark'} className={seg(theme === 'dark')} onClick={() => pick('dark')}>{t('Dunkel')}</button>
          <button type="button" role="radio" aria-checked={theme === 'light'} className={seg(theme === 'light')} onClick={() => pick('light')}>{t('Hell')}</button>
        </div>
      </div>
      <div>
        <p className="mb-2 text-sm font-semibold">{t('Sprache')}</p>
        <div role="radiogroup" aria-label={t('Sprache')} className="grid max-w-sm grid-cols-3 gap-1 rounded-xl bg-bg p-1">
          {UI_LANGS.map(l => (
            <button key={l.code} type="button" role="radio" aria-checked={uiLang() === l.code} className={seg(uiLang() === l.code)}
              onClick={() => uiLang() !== l.code && setUiLang(l.code)}>{l.name}</button>
          ))}
        </div>
      </div>
      <p className="text-sm text-muted">{t('Gilt für dieses Gerät.')}</p>
    </div>
  )
}

function useMedia(query: string) {
  const [on, setOn] = useState(() => window.matchMedia(query).matches)
  useEffect(() => {
    const mq = window.matchMedia(query)
    const change = () => setOn(mq.matches)
    mq.addEventListener('change', change)
    return () => mq.removeEventListener('change', change)
  }, [query])
  return on
}

type Group = 'konto' | 'gewohnheiten' | 'geraet'
const GROUP_LABEL: Record<Group, string> = { konto: t('Konto'), gewohnheiten: t('Gewohnheiten'), geraet: t('Dieses Gerät') }
interface SectionDef { key: string; title: string; hint: string; icon: LucideIcon; group: Group; app?: boolean; feature?: Feature }
const SECTIONS: SectionDef[] = [
  { key: 'konto', title: t('Konto'), hint: t('Anmeldung, Passwort, Abmelden'), icon: UserRound, group: 'konto' },
  { key: 'verknuepfungen', title: t('Goodreads & API-Schlüssel'), hint: t('Regal verknüpfen, Zugang für Skripte'), icon: KeyRound, group: 'konto' },
  { key: 'benachrichtigungen', title: t('Benachrichtigungen'), hint: t('Was du bekommst, Push und Geräte'), icon: Bell, group: 'gewohnheiten' },
  { key: 'hoeren', title: t('Hören & Player'), hint: t('Springen, Schlaftimer, nächstes Buch'), icon: Headphones, group: 'gewohnheiten', feature: 'listen' },
  { key: 'entdecken', title: t('Entdecken'), hint: t('Hinzugefügtes markieren'), icon: Compass, group: 'gewohnheiten', feature: 'discover' },
  { key: 'darstellung', title: t('Darstellung & Sprache'), hint: t('Hell oder dunkel, Sprache, Datum und Uhrzeit'), icon: Palette, group: 'geraet' },
  { key: 'app', title: t('App & Offline'), hint: t('Server, Update, Bücher auf dem Gerät'), icon: Smartphone, group: 'geraet', app: true, feature: 'listen' },
]

interface Prefs { kinds: { kind: string; on: boolean }[]; digest: boolean }
interface MeExtra { follow_on_add: boolean; own_date_format: string | null }

/** Stand je Bereich in einer Zeile, damit man ohne Öffnen sieht, wie es eingestellt ist. Fehlt etwas, gilt der Beschreibungstext. */
function useSummaries(me: MeInfo): Record<string, string | undefined> {
  usePlayer()  // Player-Werte neu lesen, wenn sie sich ändern
  const prefs = useData<Prefs>('/notifications/prefs').data
  const push = useData<{ devices: unknown[] }>('/push').data
  const keys = useData<unknown[]>('/me/apikeys').data
  const extra = useData<MeExtra>('/me').data as (MeInfo & MeExtra) | undefined
  const p = getSettings()
  const theme = document.documentElement.dataset.theme === 'light' ? t('Hell') : t('Dunkel')
  const lang = UI_LANGS.find(l => l.code === uiLang())?.name ?? ''
  const on = prefs?.kinds.filter(k => k.on).length
  return {
    konto: me.user ? (me.abs_name ? t('Angemeldet als {{v0}} · Konto aus Audiobookshelf', { v0: me.user }) : t('Angemeldet als {{v0}}', { v0: me.user })) : undefined,
    verknuepfungen: [me.goodreads.user ? t('Goodreads verknüpft') : t('Goodreads nicht verknüpft'), keys ? (keys.length === 1 ? t('1 API-Schlüssel') : t('{{v0}} API-Schlüssel', { v0: keys.length })) : ''].filter(Boolean).join(' · '),
    benachrichtigungen: prefs ? [t('{{v0}} von {{v1}} Arten', { v0: on, v1: prefs.kinds.length }), push ? t('Push auf {{v0}} Geräten', { v0: push.devices.length }) : '', prefs.digest ? t('Push wöchentlich') : ''].filter(Boolean).join(' · ') : undefined,
    hoeren: t('−{{v0}} s / +{{v1}} s · Timer {{v2}} min', { v0: p.skipBack, v1: p.skipForward, v2: p.sleepMinutes }),
    entdecken: extra ? (extra.follow_on_add ? t('Hinzugefügtes markieren: ein') : t('Hinzugefügtes markieren: aus')) : undefined,
    darstellung: `${theme} · ${lang} · ${fmtDate(new Date().toISOString())}`,
  }
}

function SectionBody({ k, me, onMe }: { k: string; me: MeInfo; onMe: () => void }) {
  if (k === 'konto') return (
    <Card title={t('Anmeldung')}><div className="border-t border-line p-4"><AuthPanel key={String(me.auth_enabled) + me.user} me={me} onChange={onMe} /></div></Card>
  )
  if (k === 'benachrichtigungen') return (
    <>
      <NotificationPrefs />
      <Card title={t('Geräte mit Push')}><div className="border-t border-line p-4"><PushPanel box="" /></div></Card>
    </>
  )
  if (k === 'hoeren') return (
    <>
      <Card title={t('Player')} hint={t('Gilt auch im Player unter «Mehr» › Player-Einstellungen.')}><div className="border-t border-line p-4"><PlayerSettingsFields /></div></Card>
      <Card id="sicherung" title={t('Hörstände sichern')}><div className="border-t border-line p-4"><ProgressBackup /></div></Card>
      <Card id="tagespensum" title={t('Tagespensum')}><GoalPrefs /></Card>
    </>
  )
  if (k === 'app') return <Card title={t('App & Offline')}><div className="border-t border-line px-4 pb-4"><AppPanel /></div></Card>
  if (k === 'entdecken') return <Card title={t('Beim Hinzufügen')}><DiscoverPrefs /></Card>
  if (k === 'darstellung') return (
    <>
      <Card title={t('Design und Sprache')}><div className="border-t border-line p-4"><LookPrefs /></div></Card>
      <Card title={t('Datum und Uhrzeit')}><div className="border-t border-line p-4"><DateTimePrefs admin={me.role === 'admin'} /></div></Card>
    </>
  )
  return (
    <>
      <Card title={t('Goodreads verknüpfen')}><div className="border-t border-line p-4"><GoodreadsPanel key={me.goodreads.user + me.goodreads.shelf} g={me.goodreads} onChange={onMe} /></div></Card>
      <Card title={t('API-Schlüssel')} hint={t('Zugang für Skripte und andere Programme')}><div className="border-t border-line p-4"><ApiKeys /></div></Card>
    </>
  )
}

/** Bereiche nach Gruppe, als Liste mit dem Stand je Bereich (Handy) oder als Seitenleiste (Rechner). */
function SectionList({ sections, sums, current }: { sections: SectionDef[]; sums: Record<string, string | undefined>; current?: string }) {
  const groups = (Object.keys(GROUP_LABEL) as Group[]).filter(g => sections.some(x => x.group === g))
  return (
    <>
      {groups.map(g => (
        <div key={g}>
          <GroupLabel>{GROUP_LABEL[g]}</GroupLabel>
          <ul className="mt-3 overflow-hidden rounded-2xl border border-line bg-surface">
            {sections.filter(x => x.group === g).map(x => (
              <li key={x.key} className="border-b border-line last:border-b-0">
                <Link to={`/einstellungen/${x.key}`} aria-current={x.key === current ? 'page' : undefined}
                  className={`flex min-h-16 items-center gap-3 px-4 hover:bg-surface-2 ${x.key === current ? 'bg-surface-2' : ''}`}>
                  <x.icon size={20} aria-hidden className="shrink-0 text-accent" />
                  <span className="min-w-0 flex-1"><span className="block font-medium">{x.title}</span><span className="block truncate text-sm text-muted">{sums[x.key] ?? x.hint}</span></span>
                  <ChevronRight size={18} aria-hidden className="shrink-0 text-faint" />
                </Link>
              </li>
            ))}
          </ul>
        </div>
      ))}
    </>
  )
}

/** Einstellungen: am Handy eine Liste der Bereiche mit ihrem Stand, am Computer daneben der gewählte Bereich. Jeder Bereich hat eine eigene Adresse. */
export default function SettingsPage() {
  const { section } = useParams()
  const me = useData<MeInfo>('/me')
  const { state: st } = usePlayer()
  const wide = useMedia('(min-width: 1024px)')
  const admin = me.data?.role === 'admin'
  const { features } = useMe()
  const sections = SECTIONS.filter(x => (!x.app || st.appBridge >= 3) && (!x.feature || features[x.feature]))
  if (me.error && !me.data) return <Page title={t('Einstellungen')}><ErrorBox message={me.error} onRetry={me.reload} /></Page>
  if (!me.data) return <Page title={t('Einstellungen')}><div className="skeleton h-64 rounded-2xl" /></Page>
  return <SettingsBody me={me.data} onMe={me.reload} sections={sections} section={section} wide={wide} admin={admin} />
}

function SettingsBody({ me: m, onMe, sections, section, wide, admin }: { me: MeInfo; onMe: () => void; sections: SectionDef[]; section?: string; wide: boolean; admin: boolean }) {
  const sums = useSummaries(m)
  const current = sections.find(x => x.key === section) ?? (wide ? sections[0] : null)
  const head = (
    <div className="flex items-center gap-4 rounded-2xl border border-line bg-surface p-4">
      <span className="flex h-12 w-12 shrink-0 items-center justify-center rounded-full bg-accent/15 font-[family-name:var(--font-display)] text-xl font-bold text-accent">{(m.user ?? 'A').slice(0, 1).toUpperCase()}</span>
      <span className="min-w-0"><span className="block truncate text-lg font-semibold">{m.user ?? t('Ohne Anmeldung')}</span>
        <span className="block text-sm text-muted">{admin ? t('Administrator') : t('Benutzer')}{m.abs_name ? ` · ${t('Konto aus Audiobookshelf')}` : ''}</span></span>
    </div>
  )
  const adminLink = admin && (
    <Link to="/verwaltung" className="flex min-h-14 items-center gap-3 rounded-xl border border-accent/40 bg-accent/10 px-4 font-semibold text-text hover:bg-accent/15">
      <ShieldCheck size={20} aria-hidden className="text-accent" />
      <span className="flex-1">{t('Verwaltung öffnen')}<span className="block text-sm font-normal text-muted">{t('Prüfen, Bibliothek, Suchen & Laden, Benutzer, System')}</span></span>
      <ChevronRight size={18} aria-hidden className="text-muted" />
    </Link>
  )
  if (!current) return (
    <Page title={t('Einstellungen')}>
      <div className="flex flex-col gap-5">
        {head}
        {adminLink}
        <Finder admin={false} />
        <SectionList sections={sections} sums={sums} />
        <p className="text-center text-xs text-faint">AudioBook Wizarrd {__APP_VERSION__}</p>
      </div>
    </Page>
  )
  return (
    <Page title={wide ? t('Einstellungen') : current.title}>
      {!wide && <Link to="/einstellungen" className="-mt-1 mb-2 inline-flex min-h-10 items-center gap-1 text-sm text-accent hover:underline"><ChevronLeft size={16} aria-hidden />{t('Alle Einstellungen')}</Link>}
      <div className="flex gap-10">
        {wide && (
          <nav aria-label={t('Einstellungen')} className="flex w-80 shrink-0 flex-col gap-5">
            {head}
            <Finder admin={false} />
            <SectionList sections={sections} sums={sums} current={current.key} />
            {adminLink}
          </nav>
        )}
        <div className="flex min-w-0 max-w-3xl flex-1 flex-col gap-5">
          {wide && <div><h2 className="font-[family-name:var(--font-display)] text-2xl font-bold">{current.title}</h2><p className="text-sm text-muted">{sums[current.key] ?? current.hint}</p></div>}
          <SectionBody k={current.key} me={m} onMe={onMe} />
        </div>
      </div>
    </Page>
  )
}
