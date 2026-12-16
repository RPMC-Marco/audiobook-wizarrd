import { t } from './i18n'

/** Wie lange erschienene Bände im Kalender bleiben (Tage, -1 = immer), damit ein Termin nicht am Erscheinungstag verschwindet */
export const PAST = [0, 30, 90, 365, -1] as const
export const pastLabel = (d: number) => d === 0 ? t('Keine') : d < 0 ? t('Immer') : t('{{n}} Tage', { n: d })
