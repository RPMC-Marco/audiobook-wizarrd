// Eine offene Seite (Browser-Tab, Android-App im Hintergrund) läuft nach einem Server-Update sonst mit der alten Oberfläche weiter.
// Jede API-Antwort nennt die Serverversion; weicht sie ab, lädt die Seite neu, sobald das niemanden stört.
let pending = false
let busyElsewhere = () => false
/** Weitere Gründe, nicht sofort neu zu laden (z. B. Wiedergabe in der App). */
export const busyWhen = (fn: () => boolean) => { busyElsewhere = fn }
const KEY = 'abw-reloaded-for'

function busy(): boolean {
  if (busyElsewhere()) return true
  const el = document.activeElement
  if (el instanceof HTMLInputElement || el instanceof HTMLTextAreaElement || el instanceof HTMLSelectElement) return true
  if (document.querySelector('dialog[open], [role="dialog"]')) return true
  return [...document.querySelectorAll('audio, video')].some(m => !(m as HTMLMediaElement).paused)
}

function reload(server: string) {
  try {
    // Nur einmal je Serverversion: liefert ein Zwischenspeicher weiter die alte Seite, kein Neuladen im Kreis
    if (sessionStorage.getItem(KEY) === server) return
    sessionStorage.setItem(KEY, server)
  } catch { /* ohne sessionStorage trotzdem einmal neu laden */ }
  location.reload()
}

export function noteServerVersion(server: string | null) {
  if (!server || server === __APP_VERSION__ || pending) return
  pending = true
  if (document.visibilityState === 'visible' && !busy()) { reload(server); return }
  // Sonst beim nächsten Zurückkehren auf die Seite
  document.addEventListener('visibilitychange', function back() {
    if (document.visibilityState !== 'visible' || busy()) return
    document.removeEventListener('visibilitychange', back)
    reload(server)
  })
}
