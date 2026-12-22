import { createContext, useContext } from 'react'
import type { Lang } from './api'

/** Zuschaltbare Funktionen. Bibliothek, Fehlend, Kalender, Meldungen und Verwaltung sind immer da («Essential»). */
export type Feature = 'authors' | 'listen' | 'discover' | 'ratings' | 'history' | 'stats' | 'users'
export type Features = Record<Feature, boolean>
export const ALL_FEATURES: Features = { authors: true, listen: true, discover: true, ratings: true, history: true, stats: true, users: true }

export interface Me { id: number; user: string | null; role: 'admin' | 'user'; langs: Lang[]; features: Features; vpn?: boolean }
export const MeContext = createContext<Me>({ id: 1, user: null, role: 'admin', langs: ['en', 'de'], features: ALL_FEATURES })
/** Der angemeldete Benutzer. Benutzer ohne Administratorrolle sehen die Verwaltung nicht und wählen keine Treffer von Hand. */
export const useMe = () => useContext(MeContext)
export const useAdmin = () => useContext(MeContext).role === 'admin'
/** Sprachen mit eingerichteter Bibliothek; Sprachwahl erscheint nur bei mehreren. */
export const useLangs = () => useContext(MeContext).langs
/** Ist die Funktion eingeschaltet? */
export const useFeature = (f: Feature) => useContext(MeContext).features[f]

// Audible-Store je Sprache (Einstellung des Servers), für Links auf die Produktseite
let sites: Record<string, string> = { en: 'audible.com', de: 'audible.de', fr: 'audible.fr' }
export const setAudibleSites = (s?: Record<string, string>) => { if (s) sites = { ...sites, ...s } }
export const audibleUrl = (lang: string, asin: string) => `https://www.${sites[lang] ?? sites.en}/pd/${asin}`
