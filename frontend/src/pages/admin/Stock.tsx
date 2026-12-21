import { useState } from 'react'
import { Link } from 'react-router-dom'
import { Search } from 'lucide-react'
import type { Book } from '../../api'
import { AsinPanel } from '../../Asin'
import { ChapterStatus, ConvertStatus } from '../../Convert'
import { locale, t } from '../../i18n'
import { More } from '../../settings/blocks'
import { SearchDialog } from '../../SearchDialog'
import { TaskCard, useAutomation, type Damaged } from '../../settings/automation'
import { AdminFrame, Loading } from './shared'
import { ReportsCard } from '../../Reports'
import { ChapterNamesCard } from '../../ChapterNames'
import { clock } from '../../player/ui'
import { GapsCard } from '../../Gaps'
import { JournalCard } from '../../Journal'

/** Zustand des neuesten Downloads eines beschädigten Buchs, solange der Ersatz unterwegs ist. */
const REPLACING: Record<string, string> = { queued: t('Ersatz lädt'), downloading: t('Ersatz lädt'), arrived: t('Ersatz wird geprüft'), verified: t('Ersatz wird geprüft'), review: t('Ersatz wartet auf Prüfen') }

/** Verwaltung › Bestand pflegen: Dateien im Bestand verbessern und prüfen. */
export default function StockAdmin() {
  const { a, error, retry } = useAutomation()
  const [pick, setPick] = useState<Damaged | null>(null)
  if (!a) return <Loading title={t('Bestand pflegen')} error={error} retry={retry} />
  const { asin, embed, integrity } = a.auto
  const n = (v: number) => v.toLocaleString(locale())
  return (
    <AdminFrame title={t('Bestand pflegen')} subtitle={t('Dateien im Bestand verbessern und prüfen.')}>
      <ReportsCard />

      <GapsCard />

      <TaskCard id="umwandeln" a={a} task="convert" sw="auto_convert" title={t('MP3 zu M4B umwandeln')}
        hint={t('Wandelt jede Stunde ein Buch aus vielen Dateien in eine M4B mit Kapiteln um, kleinste zuerst. Die Originale gehen in den Papierkorb der Bibliothek.')}>
        <More label={t('Warteschlange und Ergebnisse')}><ConvertStatus /></More>
      </TaskCard>

      <TaskCard id="kapitel" a={a} task="chapters" sw="auto_chapters" title={t('Kapitel ergänzen')}
        hint={t('Setzt bei Büchern aus einer Datei ohne Kapitel die Kapitel von Audible in Audiobookshelf, wenn die Laufzeit passt. Die Datei bleibt unverändert.')}>
        <More label={t('Zahlen und Ergebnisse')}><ChapterStatus /></More>
      </TaskCard>

      <ChapterNamesCard a={a} />

      <TaskCard id="asin" a={a} task="asin" sw="auto_asin" title={t('ASIN abgleichen')}
        info={t('Geprüft: {{v0}} von {{v1}} Büchern', { v0: n(asin.checked), v1: n(asin.total) }) + (asin.set ? ' · ' + t('{{v0}} gesetzt', { v0: asin.set }) : '') + (asin.report ? ' · ' + t('{{v0}} zu prüfen', { v0: asin.report }) : '')}
        hint={t('Ordnet Bücher ihrer Audible-Ausgabe zu, über Titel, Sprecher, Laufzeit und Kapitelmarken. Fehlende ASINs setzt die Aufgabe nur bei sicherem Treffer; passt eine vorhandene ASIN schlechter als eine andere Ausgabe, erscheint ein Vorschlag.')}>
        <More label={asin.report ? t('Vorschläge ansehen ({{v0}})', { v0: asin.report }) : t('Vorschläge und selbst gesetzte ASINs')}><AsinPanel /></More>
      </TaskCard>

      <TaskCard id="embed" a={a} task="embed" sw="auto_embed" title={t('Metadaten in die Dateien schreiben')}
        info={t('Eingebettet: {{v0}}, offen: {{v1}}, fehlgeschlagen: {{v2}}', { v0: embed.ok, v1: embed.open + embed.busy, v2: embed.failed })}
        hint={t('Lässt Audiobookshelf Titel, Sprecher, Serie, Cover und Kapitel in die Dateien der von ABW abgelegten Bücher schreiben und prüft danach die Tags. Verändert die Dateien.')} />

      <TaskCard id="sammelbaende" a={a} task="libsplit" sw="auto_libsplit" title={t('Sammelbände im Bestand aufteilen')}
        hint={t('Schneidet Sammelbände aus einer Datei an den Kapitelgrenzen in Einzelbände, wenn Kapiteltitel oder Audible-Laufzeiten die Grenzen sicher zeigen. Sind alle Bände abgelegt, geht der Sammelband in den Papierkorb der Bibliothek. Unsichere Fälle stehen unter Prüfen › Sammelbände.')} />

      <TaskCard id="schaeden" a={a} task="integrity" sw="auto_integrity" title={t('Bestand auf Schäden prüfen')}
        info={t('Geprüft: {{v0}} von {{v1}} Büchern', { v0: n(integrity.checked), v1: n(integrity.total) }) + (integrity.damaged.length ? ' · ' + t('{{v0}} beschädigt', { v0: integrity.damaged.length }) : '')}
        hint={t('Liest nachts (01–07 Uhr) jede Datei einmal ganz und sucht Lücken aus Null-Bytes. Beschädigte Bücher werden neu gesucht und nach bestandener Prüfung ersetzt.')}>
        {integrity.damaged.length > 0 && (
          <More label={t('Beschädigte Bücher ({{v0}})', { v0: integrity.damaged.length })} startOpen>
            <ul className="divide-y divide-line text-sm">
              {integrity.damaged.map(d => (
                <li key={d.book_id} className="flex items-center gap-3 py-2">
                  <div className="min-w-0 flex-1">
                    {d.series_id ? <Link to={`/serie/${d.series_id}`} className="font-medium hover:underline">{d.title}</Link> : <span className="font-medium">{d.title}</span>}
                    <span className="block text-xs text-muted">{d.detail}{REPLACING[d.download_state ?? ''] ? ` · ${REPLACING[d.download_state ?? '']}` : ''}</span>
                    {d.gaps && d.gaps.length > 0 && (
                      <ul className="mt-1 text-xs text-muted">
                        {d.gaps.slice(0, 6).map((g, i) => (
                          <li key={i} className="tabular">
                            {t('Datei {{v0}} von {{v1}}', { v0: g.index, v1: g.of })}
                            {g.from != null && g.to != null ? ` · ${t('etwa {{v0}} bis {{v1}}', { v0: clock(g.from * 1000), v1: clock(g.to * 1000) })}` : ''}
                            {g.chapter ? ` · ${g.chapter}` : ''}
                          </li>
                        ))}
                        {d.gaps.length > 6 && <li>{t('und {{v0}} weitere Lücken', { v0: d.gaps.length - 6 })}</li>}
                      </ul>
                    )}
                    {d.files_only && <span className="mt-1 block text-xs" style={{ color: 'var(--info)' }}>{t('Hat der Ersatz dieselben Dateinamen, tauscht ABW nur die beschädigten Dateien aus; der Rest bleibt unverändert.')}</span>}
                  </div>
                  <button type="button" onClick={() => setPick(d)} title={t('Ersatz von Hand suchen und Treffer selbst wählen')}
                    className="inline-flex min-h-9 shrink-0 items-center gap-1.5 rounded-lg border border-line px-3 text-xs font-semibold hover:border-accent hover:text-accent">
                    <Search size={13} aria-hidden />{t('Suchen')}
                  </button>
                </li>
              ))}
            </ul>
          </More>
        )}
      </TaskCard>
      <JournalCard />
      {pick && (
        <SearchDialog books={[{ id: pick.book_id, title: pick.title, sequence: null } as Book]} initial={pick.book_id}
          onClose={() => setPick(null)} onStarted={a.reload} />
      )}
    </AdminFrame>
  )
}
