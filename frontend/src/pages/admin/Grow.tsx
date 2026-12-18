import { Link } from 'react-router-dom'
import { GROUPS, GroupForm } from '../../Connections'
import { t } from '../../i18n'
import { Row } from '../../settings/blocks'
import { TaskCard, useAutomation } from '../../settings/automation'
import { href } from '../../settings/registry'
import { AdminFrame, Loading, useCfg, useSettings } from './shared'

/** Verwaltung › Bibliothek erweitern: wie neue Serien und Wünsche dazukommen. */
export default function GrowAdmin() {
  const { a, error, retry } = useAutomation()
  const settings = useSettings()
  const cfg = useCfg()
  if (!a) return <Loading title={t('Bibliothek erweitern')} error={error} retry={retry} />
  const linked = settings.data?.users.filter(u => u.goodreads) ?? []
  const catalogs = GROUPS.find(g => g.key === 'catalogs')!
  return (
    <AdminFrame title={t('Bibliothek erweitern')} subtitle={t('Wie neue Serien und Wünsche dazukommen.')}>
      <TaskCard id="autoren" a={a} task="author_series" sw="auto_author_series" title={t('Serien gehörter Autoren aufnehmen')}
        hint={t('Hat irgendein Benutzer ein Buch fertig gehört, kommen alle Serien dieses Autors in allen Sprachen mit Bibliothek in die Bibliothek und werden gesucht. Ohne gekürzte Fassungen; entfernte Serien bleiben weg.')} />

      <TaskCard id="wunsch" a={a} task="wishlist" title={t('Wunschlisten abgleichen')}
        hint={<>{t('Liest die verknüpften Goodreads-Regale, sucht die Bücher bei Audible und nimmt Treffer als fehlend auf; die Suche läuft dann mit Vorrang.')}{' '}
          <Link to={href('verknuepfungen')} className="text-accent hover:underline">{t('Eigenes Regal verknüpfen')}</Link></>}>
        {linked.length === 0
          ? <Row title={t('Noch kein Regal verknüpft')} hint={t('Jeder Benutzer verknüpft sein Regal unter Einstellungen › Goodreads & API-Schlüssel.')} />
          : linked.map(u => <Row key={u.id} title={u.name} hint={t('Goodreads verknüpft')} />)}
      </TaskCard>

      <TaskCard id="kataloge" a={a} task="fallback" title={t('Weitere Kataloge')}>
        <div className="border-t border-line px-4 py-4">
          {cfg.data ? <GroupForm group={catalogs} cfg={cfg.data} bar bare onSaved={() => cfg.reload()} /> : <div className="skeleton h-32 rounded-xl" />}
        </div>
      </TaskCard>

      <TaskCard id="autorenkatalog" a={a} task="authors" title={t('Autorenkatalog prüfen')}
        hint={t('Sucht weitere Serien deiner Autoren auf Audible und verknüpft Sprachfassungen. Daraus entstehen die Vorschläge unter Entdecken.')} />
    </AdminFrame>
  )
}
