import { Link } from 'react-router-dom'
import { Plus } from 'lucide-react'
import { t } from './i18n'

/** Knopf «Buch hinzufügen»: öffnet die Suche im Audible-Katalog, auf Wunsch gleich mit einem Suchbegriff. `short`: am Handy nur das Plus. */
export function AddBookLink({ q = '', short }: { q?: string; short?: boolean }) {
  return (
    <Link to={`/hinzufuegen${q ? `?q=${encodeURIComponent(q)}` : ''}`}
      className="inline-flex min-h-10 shrink-0 items-center gap-1.5 rounded-lg border border-line bg-surface px-3.5 text-sm font-semibold hover:border-accent hover:text-accent">
      <Plus size={16} aria-hidden /><span className={short ? 'max-sm:sr-only' : ''}>{t('Buch hinzufügen')}</span>
    </Link>
  )
}
