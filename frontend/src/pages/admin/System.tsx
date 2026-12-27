import { useState } from 'react'
import { Copy } from 'lucide-react'
import { api, clearCache, fmtDateTime, useData } from '../../api'
import { GROUPS, GroupForm, type Group } from '../../Connections'
import { FEATURE_TEXT, KEYS, saveFeatures } from '../../Features'
import { DateFormatPicker } from '../../DateFormatPicker'
import { setDateTimeFormat, type DateFormat, type TimeFormat } from '../../dates'
import { ALL_FEATURES, type Feature, type Features } from '../../session'
import { Button, ErrorBox } from '../../ui'
import { t } from '../../i18n'
import { Card, FieldRow, More, Need, Pill, Row, ServiceRow, SwitchRow, saved, selectClass } from '../../settings/blocks'
import { RunButton, RunLine, TaskCard, taskFailed, useAutomation, type Run, type Task } from '../../settings/automation'
import { AdminFrame, GroupSheet, Loading, sourceTone, useCfg, useSettings } from './shared'
import { skipUpdate } from './Overview'

interface EnvItem { env: string; label: string; hint: string; value: string | null; text: string | null }
interface McpSettings { write: boolean; pick: boolean; pick_daily: number; picks_today: number; tools: string[] }
interface DisplayInfo { default_date_format: DateFormat; default_time_format: TimeFormat; date_format: string; time_format: string }

/** Funktionen für alle Benutzer zu- und abschalten. */
function FeaturesCard() {
  const { data, error, reload } = useData<{ features: Features; hint: boolean }>('/features')
  const [err, setErr] = useState<string | null>(null)
  const f = data?.features ?? ALL_FEATURES
  const change = async (k: Feature, on: boolean) => {
    setErr(null)
    try { await saveFeatures({ features: { [k]: on }, hint: false }); reload(); saved() } catch (e) { setErr((e as Error).message) }
  }
  return (
    <Card id="funktionen" title={t('Funktionen')} hint={t('Immer dabei sind Serien, Fehlend, Kalender, Meldungen und die Verwaltung. Was du abschaltest, verschwindet für alle Benutzer aus der Navigation, und die zugehörigen Hintergrundaufgaben ruhen. Gespeicherte Daten bleiben erhalten.')}>
      {error && !data ? <div className="border-t border-line p-4"><ErrorBox message={error} onRetry={reload} /></div>
        : KEYS.map(k => <SwitchRow key={k} label={FEATURE_TEXT[k].label} hint={FEATURE_TEXT[k].hint} on={f[k]} onChange={v => change(k, v)} disabled={!data} />)}
      {err && <p role="alert" className="border-t border-line px-4 py-2 text-sm text-bad">{err}</p>}
    </Card>
  )
}

/** Standard für Datum und Uhrzeit; jeder Benutzer kann ihn für sich ändern. */
function StandardsCard() {
  const { data, reload } = useData<DisplayInfo>('/me')
  const [err, setErr] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const save = async (date: string, time: string) => {
    setErr(null); setBusy(true)
    try {
      const r = await api<DisplayInfo>('/display', { method: 'POST', body: JSON.stringify({ date_format: date, time_format: time }) })
      clearCache(); saved()
      if (setDateTimeFormat(r.date_format, r.time_format)) location.reload()  // alle Daten neu darstellen
      else reload()
    } catch (e) { setErr((e as Error).message) } finally { setBusy(false) }
  }
  return (
    <Card id="standards" title={t('Standard für Datum und Uhrzeit')} hint={t('Gilt für alle, die kein eigenes Format gewählt haben, auch in Meldungen. Jeder kann es unter Einstellungen › Darstellung für sich ändern.')}>
      <div className="border-t border-line p-4">
        {data ? <DateFormatPicker idPrefix="default" date={data.default_date_format} time={data.default_time_format} disabled={busy} onChange={save} /> : <div className="skeleton h-20 rounded-xl" />}
        {err && <p role="alert" className="mt-2 text-sm text-bad">{err}</p>}
      </div>
    </Card>
  )
}

/** Was KI-Assistenten über den MCP-Server dürfen, dazu die Adressen der Schnittstellen. */
function AiCard() {
  const { data, reload } = useData<McpSettings>('/mcp/settings')
  const base = window.location.origin
  const set = async (body: Partial<Pick<McpSettings, 'write' | 'pick' | 'pick_daily'>>) => { await api('/mcp/settings', { method: 'POST', body: JSON.stringify(body) }); reload(); saved() }
  const copy = async (text: string) => { try { await navigator.clipboard.writeText(text); saved(t('Kopiert')) } catch { /* Kopieren nicht erlaubt: Adresse steht zum Markieren da */ } }
  const addr = (label: string, path: string, hint?: string) => (
    <Row title={label} hint={<><code className="break-all font-mono text-xs">{base}{path}</code>{hint && <> · {hint}</>}</>}>
      <button type="button" onClick={() => copy(base + path)} aria-label={t('{{v0}} kopieren', { v0: label })} className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg border border-line text-muted hover:text-text"><Copy size={15} aria-hidden /></button>
    </Row>
  )
  return (
    <Card id="ki" title={t('KI und Schnittstellen')} hint={t('Für KI-Assistenten, Skripte und Kennzahlen. Die Schlüssel legt jeder unter Einstellungen › Goodreads & API-Schlüssel an, mit dem Kopf «Authorization: Bearer <Schlüssel>».')}>
      {data && <>
        <SwitchRow label={t('KI darf Bücher hinzufügen')} hint={t('Schaltet das MCP-Werkzeug «add_wish» frei. Ohne bleibt der MCP-Server nur lesend.')} on={data.write} onChange={v => set({ write: v })} />
        <SwitchRow label={t('KI darf Treffer wählen')} hint={t('Schaltet «pick_hit», «decline_hits» und «hide_hit» frei, nur für Schlüssel von Administratoren. Gewählt wird aus der gespeicherten Trefferliste, die Ankunftsprüfung läuft wie immer.')} on={data.pick} onChange={v => set({ pick: v })} />
        {data.pick && <FieldRow label={t('Höchstens je 24 Stunden')} hint={t('bisher {{v0}}', { v0: data.picks_today })} htmlFor="pick-daily">
          <select id="pick-daily" className={selectClass} value={data.pick_daily} onChange={e => set({ pick_daily: Number(e.target.value) })}>
            {[1, 3, 5, 10, 20, 50].map(n => <option key={n} value={n}>{t('{{v0}} Downloads', { v0: n })}</option>)}
          </select>
        </FieldRow>}
      </>}
      {addr(t('MCP-Server'), '/api/mcp', t('Werkzeuge auf Englisch, mit ?lang=de auf Deutsch, ?lang=fr auf Französisch'))}
      {addr(t('Kennzahlen für Prometheus'), '/api/metrics')}
      {addr(t('Kennzahlen als JSON (Home Assistant)'), '/api/metrics.json')}
    </Card>
  )
}

/** Hilfsdienste und Werte, die bisher nur in der Datei .env standen. */
function helpGroup(): Group {
  const extra = GROUPS.find(g => g.key === 'extra')!
  return { ...extra, text: '', fields: [
    ...extra.fields,
    { name: 'WHISPER_CACHE', label: t('Ordner mit geladenem Whisper-Modell'), hint: t('Leer = Modell wird beim ersten Mal geladen') },
    { name: 'AUDIBLE_DELAY', label: t('Abstand zwischen Abfragen bei Audible (Sekunden)'), hint: t('Grösser, wenn Audible Anfragen ablehnt. Standard 0.35') },
    { name: 'IMPORT_ROOT', label: t('Eingangsordner des Handimports'), hint: t('Pfad in ABW, nur lesend eingebunden') },
  ] }
}

function TaskRow({ x, run }: { x: Task; run: (k: string) => void }) {
  return (
    <div className="flex min-h-14 items-center gap-3 border-t border-line px-4 py-2">
      <div className="min-w-0 flex-1"><p className="truncate text-sm font-medium" title={x.description}>{x.name}</p><RunLine task={x} />
        {taskFailed(x) && x.last?.message && <p className="text-xs" style={{ color: 'var(--bad)' }}>{x.last.message}</p>}</div>
      <RunButton task={x} run={run} compact />
    </div>
  )
}

/** Alle Aufgaben mit letztem Lauf, dazu der Verlauf der Läufe. */
function TasksCard({ tasks, runs, run }: { tasks: Task[]; runs: Run[]; run: (k: string) => void }) {
  const [onlyErr, setOnlyErr] = useState(false)
  const sorted = [...tasks].sort((a, b) => Number(taskFailed(b)) - Number(taskFailed(a)))
  const failed = tasks.filter(taskFailed).length
  const shown = onlyErr ? runs.filter(r => r.status === 'error') : runs
  return (
    <Card id="aufgaben" title={t('Aufgaben und Läufe')} hint={t('{{v0}} Aufgaben, {{v1}} davon mit Fehler beim letzten Lauf. Abgleiche ohne Schalter laufen immer, nur lesend oder ohne Risiko.', { v0: tasks.length, v1: failed })}
      right={failed > 0 ? <Pill tone="bad">{t('{{v0}} Fehler', { v0: failed })}</Pill> : <Pill tone="ok">{t('alles in Ordnung')}</Pill>}>
      {sorted.filter(taskFailed).map(x => <TaskRow key={x.key} x={x} run={run} />)}
      <More label={t('Alle {{v0}} Aufgaben', { v0: tasks.length })}>
        <div className="-mx-4 [&>*:first-child]:border-t-0">{sorted.map(x => <TaskRow key={x.key} x={x} run={run} />)}</div>
      </More>
      <More label={t('Verlauf der Läufe')}>
        <label className="mb-2 flex min-h-10 items-center gap-2 text-sm"><input type="checkbox" checked={onlyErr} onChange={e => setOnlyErr(e.target.checked)} className="h-[18px] w-[18px]" />{t('Nur Fehler')}</label>
        <p className="mb-2 text-xs text-muted">{t('Routineläufe ohne Fehler erscheinen nur einmal')}</p>
        <div className="overflow-x-auto">
          <table className="w-full min-w-[560px] text-left text-sm">
            <thead className="text-xs uppercase tracking-wide text-faint"><tr><th className="py-2 pr-3 font-semibold">{t('Aufgabe')}</th><th className="py-2 pr-3 font-semibold">{t('Start')}</th><th className="py-2 pr-3 font-semibold">{t('Status')}</th><th className="py-2 font-semibold">{t('Ergebnis')}</th></tr></thead>
            <tbody>
              {shown.map(r => (
                <tr key={r.id} className="border-t border-line">
                  <td className="py-2 pr-3 font-medium">{r.name}</td>
                  <td className="tabular py-2 pr-3 text-muted">{fmtDateTime(r.started)}</td>
                  <td className="py-2 pr-3">{r.status === 'running' ? <Pill tone="load">{t('Läuft')}</Pill> : r.status === 'ok' ? <Pill tone="ok">{t('Erfolgreich')}</Pill> : <Pill tone="bad">{t('Fehler')}</Pill>}</td>
                  <td className="py-2 text-muted">{r.message ?? '–'}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </More>
    </Card>
  )
}

/** Verwaltung › System: was für die ganze Instanz gilt. */
export default function SystemAdmin() {
  const { a, error, retry } = useAutomation()
  const settings = useSettings()
  const cfg = useCfg()
  const env = useData<EnvItem[]>('/system/env').data
  const [sheet, setSheet] = useState(false)
  const [note, setNote] = useState<string | null>(null)
  if (!a) return <Loading title={t('System')} error={error} retry={retry} />
  const src = (k: string) => settings.data?.sources.find(s => s.key === k)
  const test = async () => { setNote(null); try { const r = await api<{ enabled: boolean }>('/notify/test', { method: 'POST' }); setNote(r.enabled ? t('Testmeldung gesendet.') : t('Testmeldung gesendet. Der Schalter oben ist aber aus: Echte Meldungen gehen erst hinaus, wenn er eingeschaltet ist.')) } catch (e) { setNote((e as Error).message) } }
  const up = a.auto.update
  return (
    <AdminFrame title={t('System')} subtitle={t('Was für die ganze Instanz gilt.')}>
      <FeaturesCard />

      <TaskCard id="kanaele" a={a} task="notify" sw="notify" title={t('Meldungen über ntfy und Webhook')} pausable={false}
        hint={t('Schickt Meldungen zu Serien, Autoren und Sprechern, die mindestens ein Benutzer markiert hat, sowie neue Bücher im Bestand, Fälle für «Prüfen», Schäden und Speicherplatz an ntfy oder einen Webhook. Persönliches wie Empfehlungen bleibt bei Glocke und Push; die laufen immer, jeder Benutzer stellt sie selbst ein.')}>
        {!a.auto.notify_configured && <Need>{t('Erst ntfy oder einen Webhook einrichten, dann lässt sich der Schalter einschalten.')}</Need>}
        <ServiceRow tone={sourceTone(src('ntfy'))} title="ntfy" hint={src('ntfy')?.hint ?? ''} onClick={() => setSheet(true)} />
        <ServiceRow tone={sourceTone(src('webhook'))} title={t('Webhook')} hint={src('webhook')?.hint ?? ''} onClick={() => setSheet(true)} />
        <Row title={t('Testmeldung')} hint={note ?? t('Schickt eine Meldung an alle eingerichteten Kanäle.')}>
          <Button onClick={test} disabled={!a.auto.notify_configured}>{t('Senden')}</Button>
        </Row>
      </TaskCard>

      <TaskCard id="updates" a={a} task="updates" sw="update_check" title={t('Neue ABW-Version melden')} pausable={false}
        info={t('Installiert: {{v0}}', { v0: up.current }) + (up.latest ? ' · ' + t('neueste auf GitHub: {{v0}}', { v0: up.latest }) : '')}
        hint={t('Fragt einmal am Tag auf GitHub nach, ob es eine neuere Version gibt. Dann steht in der Übersicht unter «Braucht dich» ein Hinweis, und die Administratoren bekommen eine Meldung. Ausgeschaltet fragt ABW GitHub nicht.')}>
        {up.skipped.length > 0 && (
          <More label={t('Übersprungene Versionen ({{v0}})', { v0: up.skipped.length })}>
            <ul className="flex flex-col">
              {up.skipped.map(s => (
                <li key={s.version} className="flex min-h-10 items-center justify-between gap-3 text-sm">
                  <span><a href={s.url} target="_blank" rel="noreferrer" className="font-medium text-accent hover:underline">{s.version}</a><span className="text-xs text-faint"> · {fmtDateTime(s.at)}</span></span>
                  <button type="button" onClick={async () => { await skipUpdate(s.version, false); a.reload() }} className="text-sm font-medium text-accent hover:underline">{t('Wieder anzeigen')}</button>
                </li>
              ))}
            </ul>
          </More>
        )}
      </TaskCard>

      <StandardsCard />
      <AiCard />

      <Card id="uebersetzen" title={t('Übersetzen beim Mitlesen')} hint={t('DeepL, LibreTranslate oder ein KI-Modell übersetzen Sätze aus dem Mitlesen in die Sprache der Oberfläche.')}>
        <div className="border-t border-line p-4">
          {cfg.data ? <GroupForm group={{ ...GROUPS.find(g => g.key === 'translate')!, text: '' }} cfg={cfg.data} bar bare onSaved={() => cfg.reload()} /> : <div className="skeleton h-32 rounded-xl" />}
        </div>
      </Card>

      <Card id="hilfe" title={t('Hilfsdienste')} hint={t('FlareSolverr für Genres von Goodreads und für Erweiterungen, die Spracherkennung der Ansage und seltene Feinheiten.')}>
        <div className="border-t border-line p-4">
          {cfg.data ? <GroupForm group={helpGroup()} cfg={cfg.data} bar bare onSaved={() => cfg.reload()} /> : <div className="skeleton h-32 rounded-xl" />}
          {cfg.data && !cfg.data.speech && <p className="mt-3 text-sm text-muted">{t('Spracherkennung der Ansage ist nicht installiert (schlankes Image). Mit ABW_WHISPER=1 bauen, um sie zu nutzen.')}</p>}
        </div>
      </Card>

      <TasksCard tasks={a.tasks.tasks} runs={a.tasks.runs} run={a.run} />

      <Card id="env" title={t('Werte aus .env')} hint={t('Nur zum Nachsehen. Ändern in der Datei .env, danach den Container neu starten.')}>
        {(env ?? []).map(e => (
          <Row key={e.env} title={e.label} hint={<><code className="font-mono text-xs">{e.env}</code> · {e.hint}</>}>
            <span className="max-w-[45%] truncate text-right text-sm text-muted">{e.value ?? e.text}</span>
          </Row>
        ))}
      </Card>

      {sheet && <GroupSheet group="notify" title={t('ntfy und Webhook')} onClose={() => setSheet(false)} onSaved={() => { settings.reload(); a.reload() }} />}
    </AdminFrame>
  )
}
