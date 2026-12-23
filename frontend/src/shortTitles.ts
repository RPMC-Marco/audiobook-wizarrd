import type { Book } from './api'

/** Kurze Titel für die Bandliste: Der Serienname steht schon gross darüber, darum fällt weg, was sich in jeder Zeile
 *  wiederholt («Harry Potter und der Feuerkelch - Gesprochen von …» → «Der Feuerkelch»). Erst ab drei Bänden, sonst ist
 *  nicht erkennbar, was sich wiederholt. Die vollen Titel stehen im Blatt zum Band. */
export function shortTitles(books: Pick<Book, 'id' | 'title' | 'sequence'>[], names: string[]): Map<number, string> {
  const out = new Map(books.map(b => [b.id, b.title]))
  if (books.length < 3) return out
  // Gemeinsamer Schluss, der mit « - » oder « (» beginnt
  let end = books[0].title
  for (const b of books) { while (end && !b.title.endsWith(end)) end = end.slice(1) }
  const at = end.search(/ [-–(]/)
  const tail = at >= 0 ? end.slice(at) : ''
  const bare = (s: string) => s.replace(/ [-–] .*$/, '').replace(/\s*\([^)]*\)\s*$/, '').trim()
  const heads = [...new Set(names.map(bare))].filter(n => n.length > 2)
  for (const b of books) {
    let s = tail ? b.title.slice(0, -tail.length).trim() : b.title
    if (b.sequence) {
      // «…, Book 3» und «… (Book 3)»: die Nummer steht schon vor dem Titel. Bleibt nur der Serienname, gilt der volle Titel
      const no = `(?:Book|Band|Teil|Folge|Tome|Livre|Boek|Deel) ${b.sequence.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}`
      const cut = s.replace(new RegExp(`(?:, ${no}| \\(${no}\\))$`, 'i'), '')
      if (!heads.some(n => n.toLowerCase() === cut.toLowerCase())) s = cut
    }
    for (const n of heads) {
      const after = s.toLowerCase().startsWith(n.toLowerCase()) ? s.slice(n.length) : ''
      // «Konosuba, Vol. 3» → «Vol. 3», «Dead End, Book 4: Last Save» → «Last Save». Nur mit Bandangabe: «Mistrunner: A Cyberpunk
      // LitRPG» hat dahinter keinen Bandtitel, sondern einen Genre-Zusatz
      const own = after.match(/^\s*[,:–-]\s*((?:Vol\.|Volume|Books?|Buch|Band|Teil|Folge|Part|Tome|Livre|Boek|Deel) [\w.-]+)(?:\s*[:–-]\s*(\S.{2,}))?$/i)
      if (own) { s = own[2] ?? own[1]; break }
      const rest = after.startsWith(' ') ? after.slice(1) : ''
      const m = rest.match(/^(?:und|and|et|en|&) (.{3,})$/i)
      if (m) { s = m[1][0].toUpperCase() + m[1].slice(1); break }
    }
    if (s.length > 2) out.set(b.id, s)
  }
  // Zwei gleiche Kurztitel helfen niemandem
  return new Set(out.values()).size === out.size ? out : new Map(books.map(b => [b.id, b.title]))
}
