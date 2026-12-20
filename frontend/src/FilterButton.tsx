import { useState, type ReactNode } from 'react'
import { createPortal } from 'react-dom'
import { SlidersHorizontal } from 'lucide-react'
import { Sheet } from './player/ui'
import { t } from './i18n'

/** Schwebender Filterknopf unten rechts; Filter, Sprache und Sortierung stehen im Blatt, die Suche bleibt oben. */
export function FilterButton({ active, onReset, children }: { active: number; onReset: () => void; children: ReactNode }) {
  const [open, setOpen] = useState(false)
  return (
    <>
      {/* Klebt am unteren Rand des Inhalts, also über Mini-Player und Leiste; am Desktop über dem schwebenden Mini-Player */}
      <div className="pointer-events-none sticky bottom-4 z-20 mt-4 flex justify-end lg:bottom-28">
        <button type="button" onClick={() => setOpen(true)} aria-haspopup="dialog"
          aria-label={active ? t('Filter, {{v0}} aktiv', { v0: active }) : t('Filter')}
          className="pointer-events-auto relative flex h-14 items-center gap-2 rounded-full bg-accent-strong px-5 text-sm font-semibold text-on-accent shadow-xl transition-transform active:scale-95">
          <SlidersHorizontal size={19} aria-hidden />{t('Filter')}
          {active > 0 && <span className="tabular -mr-1 min-w-5 rounded-full bg-on-accent px-1.5 text-center text-[0.6875rem] font-bold leading-5 text-accent-strong">{active}</span>}
        </button>
      </div>
      {/* Am Dokument, sonst liegt das Blatt in der Ebene des Knopfs unter Kopf und Leiste */}
      {open && createPortal(
        <Sheet title={t('Filter')} onClose={() => setOpen(false)}>
          <div className="flex flex-col gap-4">{children}</div>
          <div className="mt-5 flex gap-2">
            <button type="button" onClick={onReset} disabled={!active}
              className="min-h-11 flex-1 rounded-lg border border-line px-4 text-sm font-semibold disabled:opacity-40">{t('Zurücksetzen')}</button>
            <button type="button" onClick={() => setOpen(false)}
              className="min-h-11 flex-1 rounded-lg bg-accent-strong px-4 text-sm font-semibold text-on-accent">{t('Fertig')}</button>
          </div>
        </Sheet>, document.body,
      )}
    </>
  )
}

/** Überschrift einer Gruppe im Filterblatt. */
export function FilterGroup({ label, children }: { label: string; children: ReactNode }) {
  return (
    <section>
      <h3 className="mb-2 text-xs font-semibold uppercase tracking-[0.08em] text-faint">{label}</h3>
      {children}
    </section>
  )
}
