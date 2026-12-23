import { useState } from 'react'
import { Link } from 'react-router-dom'
import { Check } from 'lucide-react'
import { api, useData } from './api'
import { Switch } from './Automation'
import { ALL_FEATURES, type Feature, type Features } from './session'
import { t } from './i18n'

interface State { features: Features; hint: boolean }

export const FEATURE_TEXT: Record<Feature, { label: string; hint: string }> = {
  authors: { label: t('Autoren'), hint: t('Autorenseiten mit allen Serien und Büchern eines Autors.') },
  listen: { label: t('Hören'), hint: t('Eigener Player im Browser und in der Android-App, Wiedergabelisten und Weiterempfehlen.') },
  discover: { label: t('Entdecken'), hint: t('Vorschläge «Für dich», weitere Serien deiner Autoren und Audible-Toplisten. Holt dafür Genres von Goodreads.') },
  ratings: { label: t('Bewertungen'), hint: t('Sterne für gehörte Bücher und die Topliste je Tag.') },
  history: { label: t('Hörverlauf'), hint: t('Wer wann was gehört hat und der Jahresrückblick. Liest dafür die Hörsitzungen aus Audiobookshelf.') },
  stats: { label: t('Statistik'), hint: t('Zahlen zu Bestand, Downloads, Autoren und Sprechern.') },
  users: { label: t('Benutzer & Einladungen'), hint: t('Weitere Konten und Einladungen; setzt in Audiobookshelf den Tag «Gewünscht von».') },
}
export const KEYS = Object.keys(FEATURE_TEXT) as Feature[]
const NONE = Object.fromEntries(KEYS.map(k => [k, false])) as Features

export async function saveFeatures(body: { features?: Partial<Features>; hint?: boolean }): Promise<State> {
  const r = await api<State>('/features', { method: 'POST', body: JSON.stringify(body) })
  window.dispatchEvent(new Event('abw-features'))  // App liest die Funktionen neu, Navigation passt sich an
  return r
}

function Switches({ f, onChange, disabled }: { f: Features; onChange: (k: Feature, on: boolean) => void; disabled?: boolean }) {
  return (
    <div className="space-y-3">
      {KEYS.map(k => <Switch key={k} on={f[k]} onChange={v => onChange(k, v)} label={FEATURE_TEXT[k].label} hint={FEATURE_TEXT[k].hint} disabled={disabled} />)}
    </div>
  )
}

type Preset = 'essential' | 'full' | 'custom'

/** Einrichtungsassistent: Essential, Vollständig oder selbst wählen. Speichert sofort. */
export function FeatureStep() {
  const saved = useData<State>('/features').data?.features
  const [own, setOwn] = useState<{ f: Features; preset: Preset } | null>(null)
  const [err, setErr] = useState<string | null>(null)
  // Beim Zurückblättern den gespeicherten Stand zeigen
  const f = own?.f ?? saved ?? ALL_FEATURES
  const preset: Preset = own?.preset ?? (KEYS.every(k => f[k]) ? 'full' : KEYS.every(k => !f[k]) ? 'essential' : 'custom')
  const apply = async (next: Features, p: Preset) => {
    setErr(null); setOwn({ f: next, preset: p })
    try { await saveFeatures({ features: next, hint: false }) } catch (e) { setErr((e as Error).message) }
  }
  const cards: { key: Preset; title: string; text: string; set: Features }[] = [
    { key: 'essential', title: t('Essential'), text: t('Bibliothek, fehlende Bände, Kalender und Downloads. Kein Player, keine weiteren Benutzer, kein Entdecken.'), set: NONE },
    { key: 'full', title: t('Vollständig'), text: t('Alle Funktionen: dazu Hören mit eigenem Player, Entdecken, Bewertungen, Hörverlauf, Statistik und weitere Benutzer.'), set: ALL_FEATURES },
    { key: 'custom', title: t('Selbst wählen'), text: t('Funktionen einzeln einschalten.'), set: f },
  ]
  return (
    <div className="space-y-4">
      <h2 className="font-display text-lg font-semibold">{t('Umfang')}</h2>
      <p className="text-sm text-muted">{t('Du kannst das jederzeit unter Verwaltung › System › Funktionen ändern. Gespeicherte Daten bleiben beim Abschalten erhalten.')}</p>
      <div role="radiogroup" aria-label={t('Umfang')} className="grid gap-3 sm:grid-cols-3">
        {cards.map(c => (
          <button key={c.key} type="button" role="radio" aria-checked={preset === c.key} onClick={() => apply(c.set, c.key)}
            className={`flex flex-col gap-1 rounded-xl border p-4 text-left text-sm transition-colors ${preset === c.key ? 'border-accent bg-accent/10' : 'border-line bg-surface hover:border-faint'}`}>
            <span className="flex items-center gap-2 font-semibold">{preset === c.key && <Check size={15} aria-hidden className="text-accent" />}{c.title}</span>
            <span className="text-muted">{c.text}</span>
          </button>
        ))}
      </div>
      {preset === 'custom' && (
        <div className="rounded-xl border border-line bg-surface p-4">
          <Switches f={f} onChange={(k, on) => apply({ ...f, [k]: on }, 'custom')} />
        </div>
      )}
      {err && <p role="alert" className="text-sm text-bad">{err}</p>}
    </div>
  )
}

/** Einmaliger Hinweis für bestehende Installationen in der Verwaltungsübersicht. */
export function FeatureHint() {
  const { data, reload } = useData<State>('/features')
  if (!data?.hint) return null
  const close = async () => { await saveFeatures({ hint: false }); reload() }
  return (
    <div role="status" className="mb-4 flex flex-wrap items-center gap-3 rounded-xl border border-accent/40 bg-accent/10 p-4 text-sm">
      <p className="min-w-0 flex-1">{t('Neu: Funktionen, die du nicht brauchst (Hören, Entdecken, Bewertungen, Hörverlauf, Statistik, Benutzer), lassen sich unter Verwaltung › System › Funktionen abschalten.')}</p>
      <Link to="/verwaltung/system#funktionen" className="font-semibold text-accent hover:underline">{t('Ansehen')}</Link>
      <button type="button" onClick={close} className="min-h-9 rounded-lg px-3 text-muted hover:text-text">{t('Ausblenden')}</button>
    </div>
  )
}
