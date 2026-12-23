/** Sprache der Oberfläche (react-i18next). Schlüssel sind die deutschen Texte selbst: fehlt eine Übersetzung, erscheint
 *  der deutsche Text. Englisch steht in locales/en.json, Französisch in locales/fr.json (fehlt dort ein Text, gilt der
 *  englische). Die Sprache gilt je Benutzer und Gerät: gespeicherte Wahl, sonst die erste unterstützte Sprache des
 *  Browsers, sonst Englisch. */
import i18next from 'i18next'
import { initReactI18next } from 'react-i18next'
import en from './locales/en.json'
import fr from './locales/fr.json'

export type UiLang = 'de' | 'en' | 'fr'
/** Wählbare Sprachen, jeweils in der eigenen Sprache benannt */
export const UI_LANGS: { code: UiLang; name: string }[] = [{ code: 'de', name: 'Deutsch' }, { code: 'en', name: 'English' }, { code: 'fr', name: 'Français' }]
const isLang = (v: string | null | undefined): v is UiLang => v === 'de' || v === 'en' || v === 'fr'
const KEY = 'abw-ui-lang'

function stored(): UiLang | null {
  try { const v = localStorage.getItem(KEY); return isLang(v) ? v : null } catch { return null }
}

/** Gespeicherte Wahl, sonst die erste Sprache aus den Browser-Einstellungen, die ABW kennt («fr-CA» -> fr) */
export function detect(): UiLang {
  const prefs = navigator.languages?.length ? navigator.languages : [navigator.language ?? 'en']
  return stored() ?? prefs.map(l => l?.slice(0, 2).toLowerCase()).find(isLang) ?? 'en'
}

i18next.use(initReactI18next).init({
  resources: { en: { translation: en }, de: { translation: {} }, fr: { translation: fr } },
  lng: detect(),
  fallbackLng: code => (code === 'fr' ? ['en'] : []),
  keySeparator: false,
  nsSeparator: false,
  interpolation: { escapeValue: false },
  returnEmptyString: false,
})
document.documentElement.lang = i18next.language

/** Text übersetzen. Platzhalter: t('{{n}} Bände', { n }) */
export const t = (text: string, vars?: Record<string, unknown>): string => (vars ? i18next.t(text, vars as never) : i18next.t(text)) as string

/** «Band» oder «Bände» nach einer Zahl: auf Englisch und Französisch klein («8 volumes»), anders als in Überschriften */
export const volWord = (n: number): string => { const w = n === 1 ? t('Band') : t('Bände'); return uiLang() === 'de' ? w : w.toLowerCase() }

/** Zahlen- und Datumsformat zur Sprache der Oberfläche */
export const locale = (): string => ({ de: 'de-CH', en: 'en-GB', fr: 'fr-FR' })[uiLang()]

export const uiLang = (): UiLang => (isLang(i18next.language) ? i18next.language : 'en')

/** Sprache wechseln, merken und neu laden (Texte ausserhalb von Komponenten werden beim Laden gesetzt). */
export function setUiLang(lang: UiLang): void {
  try { localStorage.setItem(KEY, lang) } catch { /* privat: nur für diese Sitzung */ }
  location.reload()
}

export default i18next
