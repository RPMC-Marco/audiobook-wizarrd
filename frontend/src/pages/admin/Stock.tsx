import { Link } from 'react-router-dom'
import { AsinPanel } from '../../Asin'
import { ChapterStatus, ConvertStatus } from '../../Convert'
import { locale, t } from '../../i18n'
import { More } from '../../settings/blocks'
import { TaskCard, useAutomation } from '../../settings/automation'
import { AdminFrame, Loading } from './shared'

/** Zustand des neuesten Downloads eines beschädigten Buchs, solange der Ersatz unterwegs ist. */
const REPLACING: Record<string, string> = { queued: t('Ersatz lädt'), downloading: t('Ersatz lädt'), arrived: t('Ersatz wird geprüft'), verified: t('Ersatz wird geprüft'), review: t('Ersatz wartet auf Prüfen') }

/** Verwaltung › Bestand pflegen: Dateien im Bestand verbessern und prüfen. */
export default function StockAdmin() {
  const { a, error, retry } = useAutomation()
  if (!a) return <Loading title={t('Bestand pflegen')} error={error} retry={retry} />
  const { asin, embed, integrity } = a.auto
  const n = (v: number) => v.toLocaleString(locale())
  return (
    <AdminFrame title={t('Bestand pflegen')} subtitle={t('Dateien im Bestand verbessern und prüfen.')}>
      <TaskCard id="umwandeln" a={a} task="convert" sw="auto_convert" title={t('MP3 zu M4B umwandeln')}
        hint={t('Wandelt jede Stunde ein Buch aus vielen Dateien in eine M4B mit Kapiteln um, kleinste zuerst. Die Originale gehen in den Papierkorb der Bibliothek.')}>
        <More label={t('Warteschlange und Ergebnisse')}><ConvertStatus /></More>
      </TaskCard>

      <TaskCard id="kapitel" a={a} task="chapters" sw="auto_chapters" title={t('Kapitel ergänzen')}
        hint={t('Setzt bei Büchern aus einer Datei ohne Kapitel die Kapitel von Audible in Audiobookshelf, wenn die Laufzeit passt. Die Datei bleibt unverändert.')}>
        <More label={t('Zahlen und Ergebnisse')}><ChapterStatus /></More>
      </TaskCard>

      <TaskCard id="asin" a={a} task="asin" sw="auto_asin" title={t('ASIN abgleichen')}
        info={t('Geprüft: {{v0}} von {{v1}} Büchern', { v0: n(asin.checked), v1: n(asin.total) }) + (asin.set ? ' · ' + t('{{v0}} gesetzt', { v0: asin.set }) : '') + (asin.report ? ' · ' + t('{{v0}} zu prüfen', { v0: asin.report }) : '')}
        hint={t('Ordnet Bücher ihrer Audible-Ausgabe zu, über Titel, Sprecher, Laufzeit und Kapitelmarken. Fehlende ASINs setzt die Aufgabe nur bei sicherem Treffer; passt eine vorhandene ASIN schlechter als eine andere Ausgabe, erscheint ein Vorschlag.')}>
        <More label={asin.report ? t('Vorschläge ansehen ({{v0}})', { v0: asin.report }) : t('Vorschläge und selbst gesetzte ASINs')}><AsinPanel /></More>
      </TaskCard>

      <TaskCard id="embed" a={a} task="embed" sw="auto_embed" title={t('Metadaten in die Dateien schreiben')}
        info={t('Eingebettet: {{v0}}, offen: {{v1}}, fehlgeschlagen: {{v2}}', { v0: embed.ok, v1: embed.open + embed.busy, v2: embed.failed })}
        hint={t('Lässt Audiobookshelf Titel, Sprecher, Serie, Cover und Kapitel in die Dateien der von ABW abgelegten Bücher schreiben und prüft danach die Tags. Verändert die Dateien.')} />

      <TaskCard id="schaeden" a={a} task="integrity" sw="auto_integrity" title={t('Bestand auf Schäden prüfen')}
        info={t('Geprüft: {{v0}} von {{v1}} Büchern', { v0: n(integrity.checked), v1: n(integrity.total) }) + (integrity.damaged.length ? ' · ' + t('{{v0}} beschädigt', { v0: integrity.damaged.length }) : '')}
        hint={t('Liest nachts (01–07 Uhr) jede Datei einmal ganz und sucht Lücken aus Null-Bytes. Beschädigte Bücher werden neu gesucht und nach bestandener Prüfung ersetzt.')}>
        {integrity.damaged.length > 0 && (
          <More label={t('Beschädigte Bücher ({{v0}})', { v0: integrity.damaged.length })} startOpen>
            <ul className="divide-y divide-line text-sm">
              {integrity.damaged.map(d => (
                <li key={d.book_id} className="py-2">
                  {d.series_id ? <Link to={`/serie/${d.series_id}`} className="font-medium hover:underline">{d.title}</Link> : <span className="font-medium">{d.title}</span>}
                  <span className="block text-xs text-muted">{d.detail}{REPLACING[d.download_state ?? ''] ? ` · ${REPLACING[d.download_state ?? '']}` : ''}</span>
                </li>
              ))}
            </ul>
          </More>
        )}
      </TaskCard>
    </AdminFrame>
  )
}
