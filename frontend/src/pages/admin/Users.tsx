import { useState } from 'react'
import { createPortal } from 'react-dom'
import { CheckCircle2, Download, KeyRound, Link2, ShieldCheck, Trash2, Unlink, UserPlus, UserRound } from 'lucide-react'
import { api, fmtDate, useData } from '../../api'
import { Button, ErrorBox, ask, prompt, tell } from '../../ui'
import { Sheet } from '../../player/ui'
import { InvitesPanel } from '../../Invite'
import { AuthPanel, type MeInfo } from '../SettingsPage'
import { useMe } from '../../session'
import { t } from '../../i18n'
import { Card, More, Pill, Row, saved } from '../../settings/blocks'
import { href } from '../../settings/registry'
import { AdminFrame, Loading, useSettings, type AdminUser } from './shared'

interface AbsUser { id: string; username: string; type: string; isActive: boolean; last_seen: string | null; own: boolean; linked: { id: number; name: string } | null; same_name: { id: number; name: string } | null; skip_all: boolean }
type RecMode = 'admins' | 'all' | 'custom' | 'off'
interface RecRules { mode: RecMode; users: { id: number; name: string; role: 'admin' | 'user' }[]; allow: [number, number][] }

const field = 'h-11 w-full rounded-lg border border-line bg-bg px-3 text-sm'
const roleText = (r: 'admin' | 'user') => r === 'admin' ? t('Administrator') : t('Benutzer')

function userHint(u: AdminUser) {
  return [
    u.abs_user_id ? t('Audiobookshelf: {{v0}}{{v1}}', { v0: u.abs_name, v1: u.abs_active ? '' : t(' (dort gesperrt oder gelöscht)') }) : t('eigenes Passwort'),
    u.goodreads ? t('Goodreads verknüpft') : '',
    u.app_version ? t('App {{v0}}, zuletzt {{v1}}', { v0: u.app_version, v1: fmtDate(u.app_seen) }) : u.app_old ? t('App älter als 2.19') : '',
  ].filter(Boolean).join(' · ')
}

/** Blatt eines Zugangs: Rolle, Passwort, Löschen. Das eigene Konto ändert man unter Einstellungen › Konto. */
function UserSheet({ u, me, minLength, recMode, onClose, onChange }: { u: AdminUser; me: boolean; minLength: number; recMode: RecMode; onClose: () => void; onChange: () => void }) {
  const [busy, setBusy] = useState(false)
  const run = async (fn: () => Promise<unknown>, done: string, close = false) => {
    setBusy(true)
    try { await fn(); saved(done); onChange(); if (close) onClose() } catch (e) { await tell((e as Error).message) } finally { setBusy(false) }
  }
  const flip = async () => {
    const to = u.role === 'admin' ? 'user' : 'admin'
    if (!await ask(to === 'admin' ? t('«{{v0}}» zum Administrator machen? Er darf dann alles, auch Prüfen, Automatik und Benutzer verwalten.', { v0: u.name }) : t('«{{v0}}» zum Benutzer machen? Er sieht dann die Verwaltung nicht mehr.', { v0: u.name }), t('Rolle ändern'))) return
    run(() => api(`/users/${u.id}`, { method: 'POST', body: JSON.stringify({ role: to }) }), t('«{{v0}}» ist jetzt {{v1}}.', { v0: u.name, v1: roleText(to) }))
  }
  const reset = async () => {
    const pw = await prompt(u.abs_user_id && u.abs_active
      ? t('Neues Passwort für «{{v0}}» (mindestens {{v1}} Zeichen). Es gilt auch in Audiobookshelf, seine Geräte werden abgemeldet.', { v0: u.name, v1: minLength })
      : t('Neues Passwort für «{{v0}}» (mindestens {{v1}} Zeichen). Seine Geräte werden abgemeldet.', { v0: u.name, v1: minLength }))
    if (pw) run(() => api(`/users/${u.id}`, { method: 'POST', body: JSON.stringify({ password: pw }) }), t('Neues Passwort für «{{v0}}» gesetzt.', { v0: u.name }))
  }
  const remove = async () => {
    if (!await ask(t('Benutzer «{{v0}}» löschen? Seine Markierungen und Benachrichtigungen gehen verloren. Was er hinzugefügt hat, bleibt in der Bibliothek.', { v0: u.name }), t('Löschen'))) return
    run(() => api(`/users/${u.id}`, { method: 'DELETE' }), t('Benutzer «{{v0}}» gelöscht.', { v0: u.name }), true)
  }
  const rec = { admins: t('Nur an Administratoren'), all: t('Alle an alle'), custom: t('Eigene Auswahl'), off: t('Aus') }[recMode]
  return createPortal(
    <Sheet title={u.name} onClose={onClose}>
      <div className="overflow-hidden rounded-xl border border-line [&>*:first-child]:border-t-0">
        <Row title={t('Rolle')} hint={u.role === 'admin' ? t('Darf alles, auch die Verwaltung') : t('Sieht die Verwaltung nicht')}>
          {me ? <span className="text-sm text-muted">{roleText(u.role)}</span>
            : <Button onClick={flip} disabled={busy}>{u.role === 'admin' ? t('Zum Benutzer machen') : t('Zum Administrator machen')}</Button>}
        </Row>
        <Row title={t('Anmeldung')} hint={userHint(u) || t('eigenes Passwort')} />
        <Row title={t('Darf empfehlen')} hint={rec} to={href('benutzer', 'empfehlen')} />
        {!me && <Row title={t('Passwort')} hint={u.abs_user_id && u.abs_active ? t('Gilt auch in Audiobookshelf. Seine Geräte werden abgemeldet.') : t('Seine Geräte werden abgemeldet.')}>
          <Button onClick={reset} disabled={busy}><KeyRound size={14} aria-hidden />{t('Passwort setzen')}</Button>
        </Row>}
      </div>
      {me
        ? <p className="mt-3 text-sm text-muted">{t('Dein eigenes Konto änderst du unter Einstellungen › Konto.')}</p>
        : <div className="mt-4 flex flex-wrap items-center gap-3">
          <Button onClick={remove} disabled={busy}><Trash2 size={14} aria-hidden style={{ color: 'var(--bad)' }} />{t('Benutzer löschen')}</Button>
          <span className="text-xs text-muted">{t('Markierungen und Meldungen gehen verloren, Hinzugefügtes bleibt in der Bibliothek.')}</span>
        </div>}
    </Sheet>, document.body)
}

function NewUserSheet({ minLength, onClose, onChange }: { minLength: number; onClose: () => void; onChange: () => void }) {
  const [name, setName] = useState('')
  const [password, setPassword] = useState('')
  const [role, setRole] = useState<'user' | 'admin'>('user')
  const [err, setErr] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const create = async (ev: React.FormEvent) => {
    ev.preventDefault(); setBusy(true); setErr(null)
    try {
      await api('/users', { method: 'POST', body: JSON.stringify({ name, password, role }) })
      saved(t('Benutzer «{{v0}}» angelegt.', { v0: name })); onChange(); onClose()
    } catch (e) { setErr((e as Error).message) } finally { setBusy(false) }
  }
  return createPortal(
    <Sheet title={t('Neuer Benutzer')} onClose={onClose}>
      <form onSubmit={create} className="flex flex-col gap-4">
        <div><label htmlFor="nu-name" className="mb-1 block text-sm font-semibold">{t('Benutzername')}</label>
          <input id="nu-name" className={field} value={name} onChange={e => setName(e.target.value)} autoComplete="off" autoCapitalize="none" required /></div>
        <div><label htmlFor="nu-pass" className="mb-1 block text-sm font-semibold">{t('Passwort')}</label>
          <input id="nu-pass" className={field} value={password} onChange={e => setPassword(e.target.value)} autoComplete="off" minLength={minLength} required />
          <p className="mt-1 text-xs text-muted">{t('Mindestens {{v0}} Zeichen. Das Passwort kann er unter Einstellungen selbst ändern.', { v0: minLength })}</p></div>
        <fieldset><legend className="mb-1 text-sm font-semibold">{t('Rolle')}</legend>
          <div role="radiogroup" className="grid max-w-sm grid-cols-2 gap-1 rounded-xl bg-bg p-1">
            {(['user', 'admin'] as const).map(r => (
              <button key={r} type="button" role="radio" aria-checked={role === r} onClick={() => setRole(r)}
                className={`min-h-10 rounded-lg text-sm font-semibold ${role === r ? 'bg-accent-strong text-on-accent' : 'text-muted hover:text-text'}`}>{roleText(r)}</button>
            ))}
          </div></fieldset>
        {err && <p role="alert" className="text-sm text-bad">{err}</p>}
        <div><Button type="submit" variant="primary" disabled={busy}><UserPlus size={15} aria-hidden />{t('Benutzer anlegen')}</Button></div>
        <p className="text-xs text-muted">{t('Einfacher geht es oft mit einer Einladung oder über ein Konto aus Audiobookshelf.')}</p>
      </form>
    </Sheet>, document.body)
}

/** Anmeldung der Instanz: Stand und Abschalten (geht nur ohne weitere Benutzer). */
function LoginCard({ me, users, onChange }: { me: MeInfo; users: number; onChange: () => void }) {
  const [current, setCurrent] = useState('')
  const [err, setErr] = useState<string | null>(null)
  if (!me.auth_enabled) return (
    <Card id="anmeldung" title={t('Anmeldung')} hint={t('Ausgeschaltet. Lege ein Passwort fest, bevor du ABW von aussen erreichbar machst.')}>
      <div className="border-t border-line p-4"><AuthPanel me={me} onChange={onChange} /></div>
    </Card>
  )
  const alone = users <= 1
  const disable = async () => {
    setErr(null)
    if (!current) { setErr(t('Zum Abschalten das bisherige Passwort eingeben.')); return }
    if (!await ask(t('Anmeldung abschalten? ABW ist danach für jeden erreichbar, der die Adresse aufrufen kann.'), t('Abschalten'))) return
    try { await api('/auth/disable', { method: 'POST', body: JSON.stringify({ current }) }); window.location.reload() } catch (e) { setErr((e as Error).message) }
  }
  return (
    <Card id="anmeldung" title={t('Anmeldung')} hint={t('Gilt für die ganze Instanz.')}>
      <Row title={t('Anmeldung ist eingeschaltet')} hint={t('Ein Gerät bleibt {{v0}} Tage angemeldet.', { v0: me.session_days })}><Pill tone="ok">{t('an')}</Pill></Row>
      <Row title={t('Anmeldung abschalten')} hint={alone ? t('Danach kann jeder ABW öffnen, der die Adresse kennt.') : t('Geht nur, solange es keine weiteren Benutzer gibt.')}>
        {alone && <input type="password" aria-label={t('Bisheriges Passwort')} placeholder={t('Bisheriges Passwort')} value={current} onChange={e => setCurrent(e.target.value)}
          autoComplete="current-password" className="h-9 w-40 rounded-lg border border-line bg-bg px-2 text-sm" />}
        <Button onClick={disable} disabled={!alone}>{t('Abschalten')}</Button>
      </Row>
      {err && <p role="alert" className="border-t border-line px-4 py-2 text-sm text-bad">{err}</p>}
    </Card>
  )
}

/** Wer wem empfehlen darf: eine Grundregel oder eine eigene Tabelle «von → an». Jede Änderung speichert sofort. */
function RecRulesCard() {
  const { data, error, reload } = useData<RecRules>('/recommend/rules')
  const [err, setErr] = useState<string | null>(null)
  if (error && !data) return <Card id="empfehlen" title={t('Weiterempfehlen')}><div className="p-4"><ErrorBox message={error} onRetry={reload} /></div></Card>
  if (!data) return <div className="skeleton h-40 rounded-2xl" />
  const pairs = new Set(data.allow.map(([a, b]) => `${a}:${b}`))
  const store = async (mode: RecMode, next: Set<string>) => {
    setErr(null)
    try { await api('/recommend/rules', { method: 'PUT', body: JSON.stringify({ mode, allow: [...next].map(k => k.split(':').map(Number)) }) }); reload(); saved() }
    catch (e) { setErr((e as Error).message) }
  }
  const toggle = (a: number, b: number) => { const k = `${a}:${b}`, n = new Set(pairs); if (n.has(k)) n.delete(k); else n.add(k); store('custom', n) }
  const modes: { key: RecMode; label: string; hint: string }[] = [
    { key: 'admins', label: t('Nur an Administratoren'), hint: t('Administratoren empfehlen allen, Benutzer nur den Administratoren.') },
    { key: 'all', label: t('Alle an alle'), hint: t('Jeder kann jedem anderen Benutzer empfehlen.') },
    { key: 'custom', label: t('Eigene Auswahl'), hint: t('Du legst für jeden Benutzer fest, wem er empfehlen darf.') },
    { key: 'off', label: t('Aus'), hint: t('Niemand kann empfehlen.') },
  ]
  return (
    <Card id="empfehlen" title={t('Weiterempfehlen')} hint={t('Empfohlene Serien erscheinen beim Empfänger unter «To Read», er entscheidet selbst, ob sie auf seine Liste kommen.')}>
      <div role="radiogroup" aria-label={t('Wer wem empfehlen darf')}>
        {modes.map(m => (
          <button key={m.key} type="button" role="radio" aria-checked={data.mode === m.key} onClick={() => data.mode !== m.key && store(m.key, pairs)}
            className="flex min-h-14 w-full items-center gap-3 border-t border-line px-4 py-2.5 text-left hover:bg-surface-2">
            <span className={`grid h-5 w-5 shrink-0 place-items-center rounded-full border-2 ${data.mode === m.key ? 'border-accent-strong' : 'border-faint'}`} aria-hidden>
              {data.mode === m.key && <span className="h-2.5 w-2.5 rounded-full bg-accent-strong" />}
            </span>
            <span className="flex min-w-0 flex-col"><span className="text-sm font-medium">{m.label}</span><span className="text-xs text-muted">{m.hint}</span></span>
          </button>
        ))}
      </div>
      {data.mode === 'custom' && (
        <div className="overflow-x-auto border-t border-line px-4 py-3">
          <table className="text-sm">
            <caption className="mb-2 text-left text-xs text-muted">{t('Zeile = wer empfiehlt, Spalte = wer die Empfehlung bekommt')}</caption>
            <thead><tr><th className="p-2 text-left font-normal text-muted">{t('von ↓ / an →')}</th>{data.users.map(u => <th key={u.id} scope="col" className="p-2 font-semibold">{u.name}</th>)}</tr></thead>
            <tbody>
              {data.users.map(a => (
                <tr key={a.id} className="border-t border-line">
                  <th scope="row" className="p-2 text-left font-semibold">{a.name}</th>
                  {data.users.map(b => (
                    <td key={b.id} className="p-2 text-center">
                      {a.id === b.id ? <span className="text-faint">–</span>
                        : <input type="checkbox" aria-label={t('{{v0}} darf {{v1}} empfehlen', { v0: a.name, v1: b.name })} checked={pairs.has(`${a.id}:${b.id}`)}
                          onChange={() => toggle(a.id, b.id)} className="h-4 w-4 accent-[var(--accent)]" />}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {err && <p role="alert" className="border-t border-line px-4 py-2 text-sm text-bad">{err}</p>}
    </Card>
  )
}

/** Konten aus Audiobookshelf als Zugänge übernehmen oder mit bestehenden verknüpfen. */
function AbsAccounts({ users, onChange }: { users: AdminUser[]; onChange: () => void }) {
  const { data, error, reload } = useData<AbsUser[]>('/abs/users')
  const [target, setTarget] = useState<Record<string, string>>({})
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null)
  const [busy, setBusy] = useState(false)
  const run = async (fn: () => Promise<string>) => {
    setBusy(true); setMsg(null)
    try { setMsg({ ok: true, text: await fn() }); reload(); onChange() } catch (e) { setMsg({ ok: false, text: (e as Error).message }) } finally { setBusy(false) }
  }
  const summary = (r: { created: string[]; linked: string[]; errors: string[] }) => {
    if (r.errors.length && !r.created.length && !r.linked.length) throw new Error(r.errors.join(' '))
    const parts = [
      r.created.length ? t('Angelegt: {{v0}}.', { v0: r.created.join(', ') }) : '',
      r.linked.length ? t('Verknüpft: {{v0}}.', { v0: r.linked.join(', ') }) : '',
      r.errors.length ? t('Nicht übernommen: {{v0}}', { v0: r.errors.join(' ') }) : '',
    ].filter(Boolean)
    return parts.length ? t('{{v0}} Der Hörfortschritt wird jetzt gelesen.', { v0: parts.join(' ') }) : t('Es gab nichts zu übernehmen.')
  }
  const importIds = (ids?: string[]) => run(async () => summary(await api('/abs/users/import', { method: 'POST', body: JSON.stringify(ids ? { ids } : {}) })))
  const take = (a: AbsUser) => {
    const to = target[a.id] ?? (a.same_name ? String(a.same_name.id) : 'new')
    if (to === 'new') return importIds([a.id])
    const u = users.find(x => String(x.id) === to)
    return run(async () => {
      await api(`/users/${to}/abs`, { method: 'POST', body: JSON.stringify({ abs_user_id: a.id }) })
      return t('«{{v0}}» ist mit «{{v1}}» verknüpft. Benutzername und Passwort aus Audiobookshelf gelten jetzt auch hier.', { v0: u?.name, v1: a.username })
    })
  }
  const unlink = async (a: AbsUser) => {
    if (!a.linked) return
    if (!await ask(t('Verknüpfung von «{{v0}}» mit «{{v1}}» trennen? Das Audiobookshelf-Passwort gilt danach hier nicht mehr, der Hörfortschritt wird nicht mehr gezeigt.', { v0: a.linked.name, v1: a.username }), t('Trennen'))) return
    // Ohne eigenes ABW-Passwort käme der Benutzer danach nicht mehr hinein: gleich eines festlegen
    let password: string | null = null
    if (!users.find(u => u.id === a.linked!.id)?.has_password) {
      password = await prompt(t('«{{v0}}» meldet sich bisher mit dem Passwort aus Audiobookshelf an. Neues Passwort für ABW:', { v0: a.linked.name }))
      if (!password) return
    }
    run(async () => { await api(`/users/${a.linked!.id}/abs`, { method: 'POST', body: JSON.stringify(password ? { password } : {}) }); return t('Verknüpfung getrennt.') })
  }
  const open = data?.filter(a => a.isActive && !a.linked && !a.skip_all) ?? []
  const linked = data?.filter(a => a.linked) ?? []
  const free = users.filter(u => !u.abs_user_id)
  const own = data?.find(a => a.skip_all)
  const absRow = (a: AbsUser, right: React.ReactNode) => (
    <Row key={a.id} title={a.username}
      hint={`${a.type === 'root' || a.type === 'admin' ? t('Administrator in Audiobookshelf') : t('Benutzer in Audiobookshelf')}${!a.isActive ? t(' · gesperrt') : ''}${a.last_seen ? t(' · zuletzt aktiv {{v0}}', { v0: fmtDate(a.last_seen) }) : t(' · noch nie angemeldet')}`}>
      {right}
    </Row>
  )
  return (
    <Card id="abskonten" title={t('Konten aus Audiobookshelf')}
      hint={<>{t('Gleicher Benutzername, gleiches Passwort. ABW speichert das Passwort nicht, sondern fragt bei der Anmeldung Audiobookshelf.')}
        {own && t(' Das Konto «{{v0}}», mit dem ABW selbst liest, ist bei «Alle übernehmen» ausgenommen: Verknüpfe es mit deinem eigenen Zugang.', { v0: own.username })}</>}
      right={<Button variant="primary" onClick={() => importIds()} disabled={busy || !open.length}><Download size={15} aria-hidden />{t('Alle übernehmen ({{v0}})', { v0: open.length })}</Button>}>
      {error && !data && <div className="border-t border-line p-4"><ErrorBox message={error} onRetry={reload} /></div>}
      {!data && !error && <div className="skeleton mx-4 mb-4 h-24 rounded-xl" />}
      {data?.filter(a => !a.linked).map(a => absRow(a, (
        <span className="flex flex-wrap items-center gap-2">
          <select aria-label={t('Zugang für {{v0}}', { v0: a.username })} className="h-9 rounded-lg border border-line bg-bg px-2 text-sm" disabled={busy || !a.isActive}
            value={target[a.id] ?? (a.same_name ? String(a.same_name.id) : 'new')} onChange={e => setTarget({ ...target, [a.id]: e.target.value })}>
            {!a.same_name && <option value="new">{t('Neuen Zugang anlegen')}</option>}
            {free.map(u => <option key={u.id} value={u.id}>{t('Mit «{{v0}}» verknüpfen', { v0: u.name })}</option>)}
          </select>
          <Button onClick={() => take(a)} disabled={busy || !a.isActive}><Link2 size={14} aria-hidden />{t('Übernehmen')}</Button>
        </span>
      )))}
      {linked.length > 0 && (
        <More label={t('Verknüpfte Konten ({{v0}})', { v0: linked.length })}>
          <div className="-mx-4 [&>*:first-child]:border-t-0">
            {linked.map(a => absRow(a, (
              <span className="flex flex-wrap items-center gap-2">
                <span className="inline-flex items-center gap-1 text-sm" style={{ color: 'var(--ok)' }}><CheckCircle2 size={15} aria-hidden />{a.linked!.name}</span>
                <Button onClick={() => unlink(a)} disabled={busy}><Unlink size={14} aria-hidden />{t('Trennen')}</Button>
              </span>
            )))}
          </div>
        </More>
      )}
      {msg && <p role={msg.ok ? 'status' : 'alert'} className="border-t border-line px-4 py-2 text-sm" style={{ color: msg.ok ? 'var(--ok)' : 'var(--bad)' }}>{msg.text}</p>}
    </Card>
  )
}

/** Verwaltung › Benutzer: Zugänge, Anmeldung, Einladungen, Weiterempfehlen und Konten aus Audiobookshelf. */
export default function UsersAdmin() {
  const me = useData<MeInfo>('/me')
  const settings = useSettings()
  const rec = useData<RecRules>('/recommend/rules')
  const { features } = useMe()
  const [open, setOpen] = useState<number | 'new' | null>(null)
  const [all, setAll] = useState(false)
  if (!me.data || !settings.data) return <Loading title={t('Benutzer & Einladungen')} error={(me.error && !me.data ? me.error : null) ?? (settings.error && !settings.data ? settings.error : null)} retry={() => { me.reload(); settings.reload() }} />
  const users = settings.data.users
  const m = me.data
  const shown = all ? users : users.slice(0, 6)
  const admins = users.filter(u => u.role === 'admin').length
  const reload = () => { settings.reload(); me.reload(); rec.reload() }
  const current = typeof open === 'number' ? users.find(u => u.id === open) : undefined
  return (
    <AdminFrame title={t('Benutzer & Einladungen')} subtitle={t('Zugänge, Einladungen und wer wem empfehlen darf.')}>
      {m.auth_enabled && features.users && (
        <Card id="zugaenge" title={t('Zugänge')}
          hint={admins === 1 ? t('{{v0}} Zugänge: ein Administrator, {{v1}} Benutzer. Ein Tipp öffnet Rolle, Passwort und Löschen.', { v0: users.length, v1: users.length - 1 })
            : t('{{v0}} Zugänge: {{v1}} Administratoren, {{v2}} Benutzer. Ein Tipp öffnet Rolle, Passwort und Löschen.', { v0: users.length, v1: admins, v2: users.length - admins })}
          right={<Button variant="primary" onClick={() => setOpen('new')}><UserPlus size={15} aria-hidden />{t('Neu')}</Button>}>
          {shown.map(u => (
            <Row key={u.id} onClick={() => setOpen(u.id)}
              title={<span className="flex items-center gap-2">{u.role === 'admin' ? <ShieldCheck size={16} aria-hidden className="text-accent" /> : <UserRound size={16} aria-hidden className="text-muted" />}{u.name}{u.id === m.id && <span className="font-normal text-muted">{t('(du)')}</span>}</span>}
              hint={userHint(u)}>
              {u.role === 'admin' && <Pill tone="load">{t('Admin')}</Pill>}
            </Row>
          ))}
          {users.length > 6 && (
            <button type="button" onClick={() => setAll(!all)} aria-expanded={all} className="min-h-11 w-full border-t border-dashed border-line px-4 text-left text-sm font-semibold text-accent hover:bg-surface-2">
              {all ? t('Weniger zeigen') : t('Alle {{v0}} zeigen', { v0: users.length })}
            </button>
          )}
        </Card>
      )}
      <LoginCard me={m} users={users.length} onChange={reload} />
      {m.auth_enabled && features.users && <>
        <Card id="einladen" title={t('Einladen')} hint={t('Seite mit App, Anmeldung und QR-Codes für neue Mitglieder.')}><div className="border-t border-line p-4"><InvitesPanel /></div></Card>
        {users.length > 1 && <RecRulesCard />}
        <AbsAccounts users={users} onChange={reload} />
      </>}
      {current && <UserSheet u={current} me={current.id === m.id} minLength={m.min_length} recMode={rec.data?.mode ?? 'admins'} onClose={() => setOpen(null)} onChange={reload} />}
      {open === 'new' && <NewUserSheet minLength={m.min_length} onClose={() => setOpen(null)} onChange={reload} />}
    </AdminFrame>
  )
}
