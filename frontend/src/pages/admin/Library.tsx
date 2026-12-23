import { useState } from 'react'
import { contentLangs, langName } from '../../api'
import { FolderForm } from '../../Folders'
import { FolderCheckPanel } from '../../FolderCheck'
import { PlacementRules } from '../../PlacementRules'
import { LibraryTrash } from '../../Convert'
import { t } from '../../i18n'
import { Card, More, Need, Row, ServiceRow, SwitchRow } from '../../settings/blocks'
import { TaskCard, useAutomation } from '../../settings/automation'
import { AdminFrame, ConfigSwitch, GroupSheet, Loading, sourceHint, sourceTone, useCfg, useSettings } from './shared'

const MORE_LIBS = (v?: string) => { try { const r = JSON.parse(v || '[]'); return Array.isArray(r) ? r.length : 0 } catch { return 0 } }

/** Verwaltung › Bibliothek & Ablage: wo die Bücher liegen und wie ABW sie ablegt. */
export default function LibraryAdmin() {
  const cfg = useCfg()
  const settings = useSettings()
  const { a, error, retry } = useAutomation()
  const [sheet, setSheet] = useState<'abs' | 'library' | null>(null)
  if (!cfg.data || !a) return <Loading title={t('Bibliothek & Ablage')} error={cfg.error && !cfg.data ? cfg.error : error} retry={() => { cfg.reload(); retry() }} />
  const c = cfg.data
  const abs = settings.data?.sources.find(s => s.key === 'abs')
  const langs = contentLangs().filter(l => c.fields[`ABS_LIBRARY_${l.code.toUpperCase()}`]?.value)
  const more = MORE_LIBS(c.fields.ABS_LIBRARIES_MORE?.value)
  const importOn = a.auto.import_enabled
  const changed = () => { cfg.reload(); a.reload(); settings.reload() }
  return (
    <AdminFrame title={t('Bibliothek & Ablage')} subtitle={t('Wo die Bücher liegen und wie ABW sie ablegt.')}>
      <Card id="abs" title={t('Audiobookshelf')} hint={t('Pflicht. ABW liest Bestand, Benutzer und Hörfortschritt von dort und legt neue Bücher dort ab.')}>
        <ServiceRow tone={sourceTone(abs)} title={t('Verbindung')} hint={abs?.ok ? (c.fields.ABS_URL?.value || abs.hint) : sourceHint(abs, '')} onClick={() => setSheet('abs')} />
        <Row title={t('Bibliotheken')} onClick={() => setSheet('library')}
          hint={langs.length ? t('{{v0}} · {{v1}} weitere', { v0: langs.map(l => langName(l.code)).join(', '), v1: more }) : t('Noch keine gewählt')} />
      </Card>

      <TaskCard id="ablage" a={a} task="verify" title={t('Ankunftsprüfung und Ablage')}
        hint={t('Prüft angekommene Hörbücher: Dateien, Laufzeit gegen Audible, Tags und gesprochene Ansage. Bestandene Bücher legt ABW auf Wunsch selbst in die Bibliothek.')}>
        <ConfigSwitch cfg={c} name="IMPORT_ENABLED" label={t('ABW darf Bücher in die Bibliothek legen')}
          hint={t('Grundschalter. Ohne ihn legt ABW nichts ab, auch nicht von Hand.')} onSaved={changed} />
        {importOn
          ? <SwitchRow label={t('Bestandene Bücher selbst ablegen')} hint={t('Sonst wartet jedes Buch unter Prüfen auf dich.')} on={a.auto.auto_import}
            paused={a.auto.paused && a.auto.auto_import} onChange={v => a.set({ auto_import: v })} />
          : <Need>{t('Selbst ablegen braucht den Grundschalter darüber.')}</Need>}
        <ConfigSwitch cfg={c} name="IMPORT_HARDLINK" label={t('Hardlinks statt Kopien')}
          hint={t('Nur wenn Downloads und Bibliothek auf derselben Platte liegen. Sonst kopiert ABW.')} onSaved={changed} />
        <SwitchRow label={t('Nach der Ablage in Audiobookshelf matchen')} on={a.auto.auto_abs_match} paused={a.auto.paused && a.auto.auto_abs_match}
          hint={t('Übernimmt Cover, Beschreibung und weitere Angaben von Audible. Serie und ASIN bleiben, Übersetzer und Herausgeber kommen nicht zu den Autoren.')} onChange={v => a.set({ auto_abs_match: v })} />
        <SwitchRow label={t('Wiedergabelisten in Audiobookshelf abbilden')} on={a.auto.auto_abs_lists} paused={a.auto.paused && a.auto.auto_abs_lists}
          hint={t('Jede Liste erscheint im Konto des Benutzers als Playlist. Selbst angelegte Playlists bleiben unberührt.')} onChange={v => a.set({ auto_abs_lists: v })} />
        <ConfigSwitch cfg={c} name="WRITE_METADATA_JSON" label={t('metadata.json in den Buchordner legen')}
          hint={t('Damit Audiobookshelf Serie, Bandnummer und ASIN gleich beim ersten Scan liest. Audiobookshelf zieht die Datei aber bei jedem Scan vor: Änderungen, die du dort machst, setzt ein neuer Scan zurück.')} onSaved={changed} />
      </TaskCard>

      <Card id="ordner" title={t('Ordnerstruktur')}>
        <div className="px-4 pb-4"><FolderForm cfg={c} onSaved={changed} bar bare /></div>
        <More label={t('Ordnerprüfung: Bücher, die nicht nach dem Schema liegen')}><FolderCheckPanel /></More>
      </Card>

      <Card id="regeln" title={t('Ablageregeln')}>
        <div className="px-4 pb-4"><PlacementRules bar bare /></div>
      </Card>

      <Card id="papierkorb" title={t('Papierkorb der Bibliothek')} hint={t('Für Originale umgewandelter und ersetzter Bücher. Die Reste von Downloads haben einen eigenen Papierkorb unter Suchen & Laden.')}>
        <Row title={t('Ordner')} hint={t('Bibliotheken auf einem anderen Laufwerk nutzen stattdessen einen eigenen Ordner .abw-trash.')} onClick={() => setSheet('library')}>
          <span className="max-w-[45%] truncate text-sm text-muted">{c.fields.LIBRARY_TRASH?.value}</span>
        </Row>
        <div className="border-t border-line px-4 py-3"><LibraryTrash /></div>
      </Card>

      {sheet === 'abs' && <GroupSheet group="abs" onClose={() => setSheet(null)} onSaved={changed} />}
      {sheet === 'library' && <GroupSheet group="library" omit={['IMPORT_ENABLED', 'IMPORT_HARDLINK', 'WRITE_METADATA_JSON']} onClose={() => setSheet(null)} onSaved={changed} />}
    </AdminFrame>
  )
}
