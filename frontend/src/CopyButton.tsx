import { useState } from 'react'
import { Check, Copy } from 'lucide-react'
import { tell } from './ui'
import { t } from './i18n'

/** Ohne HTTPS gibt der Browser die Zwischenablage nicht frei: dann über ein unsichtbares Textfeld. */
async function copyText(text: string): Promise<boolean> {
  try { await navigator.clipboard.writeText(text); return true } catch { /* weiter mit dem Textfeld */ }
  const f = document.createElement('textarea')
  f.value = text
  f.style.cssText = 'position:fixed;opacity:0'
  document.body.appendChild(f)
  f.select()
  try { return document.execCommand('copy') } catch { return false } finally { f.remove() }
}

/** Kopiert Titel und Autor, um das Buch anderswo zu suchen. */
export function CopyTitle({ title, author }: { title: string; author: string | null }) {
  const [done, setDone] = useState(false)
  const text = [title, author].filter(Boolean).join(' ')
  const copy = async () => {
    if (!await copyText(text)) { await tell(text); return }
    setDone(true)
    setTimeout(() => setDone(false), 2000)
  }
  const label = done ? t('Kopiert') : t('Titel und Autor kopieren')
  return (
    <button type="button" onClick={copy} aria-label={label} title={label}
      className="inline-grid h-9 w-9 shrink-0 place-items-center rounded-lg border border-line text-muted hover:border-accent hover:text-accent">
      {done ? <Check size={14} aria-hidden style={{ color: 'var(--ok)' }} /> : <Copy size={14} aria-hidden />}
    </button>
  )
}
