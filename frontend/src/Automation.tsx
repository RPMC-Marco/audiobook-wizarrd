import { Toggle } from './settings/blocks'

/** Schalter ohne Kartenzeile (Assistent, Serienseite): Name und Wirkung links, Schalter rechts, wie überall. */
export function Switch({ on, onChange, label, hint, disabled }: { on: boolean; onChange: (v: boolean) => void; label: string; hint: string; disabled?: boolean }) {
  return (
    <div className={`flex min-h-11 items-start gap-3 ${disabled ? 'opacity-50' : ''}`}>
      <span className="min-w-0 flex-1"><span className="block text-sm font-semibold">{label}</span><span className="block text-sm text-muted">{hint}</span></span>
      <span className="pt-0.5"><Toggle on={on} onChange={onChange} label={label} disabled={disabled} /></span>
    </div>
  )
}
