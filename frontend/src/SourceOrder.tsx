import { useState } from 'react'
import { ArrowDown, ArrowUp, RotateCcw, Save } from 'lucide-react'
import { api } from './api'
import { Button } from './ui'
import { SaveBar, saved as savedHint } from './settings/blocks'
import { t } from './i18n'
import type { CfgView } from './Connections'

/** Reihenfolge der Quellen beim Suchen. Gespeichert als Kennungen mit Komma; leer heisst Grundreihenfolge. */
export function SourceOrderForm({ cfg, onSaved, saveLabel = t('Speichern'), bar, bare }: { cfg: CfgView; onSaved: (c: CfgView) => void; saveLabel?: string; bar?: boolean; bare?: boolean }) {
  const [list, setList] = useState(cfg.sources)
  const [saved, setSaved] = useState(cfg.sources.map(s => s.key).join(','))
  const [stop, setStop] = useState(cfg.fields.SEARCH_STOP_SCORE?.value || '60')
  const [savedStop, setSavedStop] = useState(stop)
  const stopOk = /^\d+$/.test(stop) && +stop >= 1 && +stop <= 100
  const [busy, setBusy] = useState(false)
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null)
  const custom = cfg.fields.SOURCE_ORDER?.source !== 'default' && !!cfg.fields.SOURCE_ORDER?.value
  const dirty = list.map(s => s.key).join(',') !== saved || stop !== savedStop
  const move = (i: number, by: number) => setList(l => {
    const n = [...l]; [n[i], n[i + by]] = [n[i + by], n[i]]; return n
  })
  const store = async (value: string | null) => {
    setBusy(true); setMsg(null)
    try {
      const c = await api<CfgView>('/config', { method: 'PUT', body: JSON.stringify({ values: { SOURCE_ORDER: value, SEARCH_STOP_SCORE: stop } }) })
      setList(c.sources); setSaved(c.sources.map(s => s.key).join(',')); setSavedStop(stop)
      setMsg(bar ? null : { ok: true, text: t('Gespeichert') }); onSaved(c)
      if (bar) savedHint()
    } catch (e) { setMsg({ ok: false, text: (e as Error).message }) } finally { setBusy(false) }
  }

  return (
    <div className={bare ? '' : 'rounded-xl border border-line bg-surface p-4'}>
      <p className="mb-4 text-sm text-muted">{t('In dieser Reihenfolge fragt ABW die Quellen. Hat die Automatik einen sicheren Einzelband gefunden, fragt sie die übrigen nicht mehr. Erweiterungen fragt ABW nur, solange noch nichts Sicheres gefunden ist. Bei mehreren sicheren Treffern gewinnt die Quelle weiter oben, ein Einzelband geht aber immer vor einem Sammelband.')}</p>
      <ol className="space-y-2">
        {list.map((s, i) => (
          <li key={s.key} className="flex min-h-11 items-center gap-3 rounded-lg border border-line bg-bg px-3 text-sm">
            <span className="w-5 text-right font-semibold tabular-nums text-muted">{i + 1}</span>
            <span className="flex-1 font-semibold">{s.name}{!s.active && <span className="ml-2 text-xs font-normal text-muted">{t('nicht eingerichtet')}</span>}</span>
            <button type="button" onClick={() => move(i, -1)} disabled={i === 0} aria-label={t('{{v0}} nach oben', { v0: s.name })}
              className="inline-flex h-9 w-9 items-center justify-center rounded-lg hover:bg-surface-2 disabled:opacity-30"><ArrowUp size={16} aria-hidden /></button>
            <button type="button" onClick={() => move(i, 1)} disabled={i === list.length - 1} aria-label={t('{{v0}} nach unten', { v0: s.name })}
              className="inline-flex h-9 w-9 items-center justify-center rounded-lg hover:bg-surface-2 disabled:opacity-30"><ArrowDown size={16} aria-hidden /></button>
          </li>
        ))}
      </ol>
      <label className="mt-5 flex flex-wrap items-center gap-x-3 gap-y-1 text-sm">
        <span className="font-semibold">{t('Suche von Hand hält an ab')}</span>
        <input type="number" inputMode="numeric" min={1} max={100} value={stop} onChange={e => setStop(e.target.value)}
          className="h-10 w-20 rounded-lg border border-line bg-bg px-3 text-sm tabular-nums" aria-invalid={!stopOk} />
        <span className="text-muted">{t('Punkten')}</span>
        <span className="basis-full text-xs text-muted">{t('Die geführte Suche fragt eine Quelle nach der anderen. Bringt eine Quelle einen Treffer mit so vielen Punkten, hält sie an; weitersuchen geht dann von Hand. Grundwert 60.')}</span>
      </label>
      <div className="mt-4 flex flex-wrap items-center gap-2">
        {!bar && <Button variant="primary" onClick={() => store(list.map(s => s.key).join(','))} disabled={busy || !dirty || !stopOk}><Save size={15} aria-hidden />{saveLabel}</Button>}
        {custom && <Button onClick={() => store(null)} disabled={busy}><RotateCcw size={15} aria-hidden />{t('Grundreihenfolge')}</Button>}
        {!bar && msg && <span role="status" className={`text-sm ${msg.ok ? 'text-muted' : 'text-bad'}`}>{msg.text}</span>}
      </div>
      {bar && <SaveBar dirty={dirty} busy={busy} msg={msg} disabled={!stopOk} onSave={() => store(list.map(s => s.key).join(','))}
        onReset={() => { setList(l => saved.split(',').map(k => l.find(x => x.key === k)).filter((x): x is typeof l[number] => !!x)); setStop(savedStop); setMsg(null) }} />}
    </div>
  )
}
