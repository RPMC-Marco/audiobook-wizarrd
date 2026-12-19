import { t } from './i18n'

/** Ein Punkt im Popup «Was ist neu». admin: nur für Administratoren (Einstellungen, Werkzeuge, Werkstatt). */
export interface NewsItem { text: string; admin?: boolean }
/** Neuerungen einer Server-Version («version») oder einer App-Version («app»). */
export interface NewsRelease { version?: string; app?: string; items: NewsItem[] }

/** Neueste zuerst. Bei jeder Version mit sichtbaren Änderungen ergänzen; kurze Sätze aus Sicht der Benutzer.
 *  Als Funktion, damit die Texte in der gerade gewählten Sprache kommen. */
export function releases(): NewsRelease[] {
  return [
    { version: '0.17.3', items: [
      { text: t('Bestand pflegen: Jedes beschädigte Buch hat einen Knopf «Suchen» für die Suche von Hand, der gewählte Treffer ersetzt nach bestandener Prüfung das alte.'), admin: true },
    ] },
    { app: '2.23', items: [
      { text: t('Ohne Netz öffnet die App die gewohnte Oberfläche mit dem Player, samt Logo und Covern der geladenen Bücher.') },
      { text: t('Ist noch nichts gespeichert, zeigt die App die geladenen Bücher in einer eigenen Liste und spielt sie von dort ab. Kommt das Netz zurück, lädt sie die Oberfläche von selbst.') },
    ] },
    { version: '0.17.1', items: [
      { text: t('Nach einem Neustart öffnen Prüfen und Downloads wieder sofort: ABW misst die Hörbuchdateien nicht jedes Mal neu.'), admin: true },
      { text: t('Ordnerstruktur: neuer Platzhalter {pubyear} mit dem Erscheinungsjahr aus Audiobookshelf und eine Liste «Zeichen ersetzen», etwa «???=Fragezeichen».'), admin: true },
      { text: t('API-Schlüssel «nur Kennzahlen»: liest nur /api/metrics, auch mit ?key=… für Prometheus.'), admin: true },
    ] },
    { version: '0.17.0', items: [
      { text: t('Neuer Bereich «Ich»: Hörverlauf, Statistik und Bewertungen stehen zusammen, unten in der Leiste neben «Hören».') },
      { text: t('Die Einstellungen sind in Konto, Gewohnheiten und Dieses Gerät gegliedert, jeder Bereich zeigt seinen Stand, und die Suche «Wo ist …?» findet jede Einstellung.') },
      { text: t('Das Profilmenü ist aufgeräumt: Einstellungen, Design, Sprache, Was ist neu und Abmelden.') },
    ] },
    { version: '0.16.0', items: [
      { text: t('Die Verwaltung ist nach Themen geordnet: Bibliothek & Ablage, Suchen & Laden, Bestand pflegen, Bibliothek erweitern, Benutzer & Einladungen und System. Schalter, Zugänge und Listen eines Themas stehen zusammen.'), admin: true },
      { text: t('Die Übersicht zeigt alle Schalter der Automatik auf einen Blick, und die Suche «Wo ist …?» findet jede Einstellung.'), admin: true },
      { text: t('Neu einstellbar: Bände je Suchlauf, Abstand zu Audible, Whisper-Cache und Eingangsordner des Handimports. Werte, die nur in .env stehen, zeigt System zum Nachsehen.'), admin: true },
      { text: t('Funktionen, KI-Rechte, der Standard für Datum und Uhrzeit und «Anmeldung abschalten» stehen jetzt in der Verwaltung statt in den eigenen Einstellungen.'), admin: true },
    ] },
    { version: '0.15.44', items: [
      { text: t('Hinweistexte nennen wieder die richtigen Stellen in der Verwaltung, und unter Einstellungen › Konto steht «Abmelden» nur noch einmal.') },
    ] },
    { version: '0.15.43', items: [
      { text: t('Hinweis auf neue Versionen: «Überspringen» blendet eine Version aus, bis eine neuere erscheint. Die übersprungenen stehen unter Automatik › Meldungen.'), admin: true },
    ] },
    { version: '0.15.42', items: [
      { text: t('ABW sagt Bescheid, wenn eine neue Version erschienen ist: Hinweis in der Übersicht und eine Meldung. Abschalten unter Automatik › Meldungen.'), admin: true },
    ] },
    { version: '0.15.41', items: [
      { text: t('Übersicht: Liegen Bücher nicht nach dem Ordnerschema, steht das unter «Braucht dich», mit Link zu den Werkzeugen.'), admin: true },
    ] },
    { version: '0.15.40', items: [
      { text: t('Ordnerprüfung: «Automatik pausieren und alle verschieben» verschiebt alle Vorschläge einer Art in einem Lauf. Die Automatik wartet so lange und läuft danach wie vorher.'), admin: true },
    ] },
    { version: '0.15.39', items: [
      { text: t('Nach einem Update zeigt ABW einmal, was neu ist. Später findest du es im Profilmenü unter «Was ist neu».') },
    ] },
    { app: '2.21', items: [
      { text: t('Android Auto: Weiterhören, Als Nächstes und Offline, dazu Kapitel zurück, Sprünge und Tempo. Die Sprachsuche findet Bücher aus diesen Listen.') },
      { text: t('Widget für den Startbildschirm (4 × 1) mit Cover, Kapitel, Sprüngen und Play.') },
      { text: t('Benachrichtigung und Sperrbildschirm zeigen das Cover.') },
    ] },
    { version: '0.15.37', items: [
      { text: t('Ordnerprüfung: Mit «Windows-sichere Namen» schlägt sie auch Ordner mit «?» oder einem Punkt am Ende zum Umbenennen vor.'), admin: true },
    ] },
    { version: '0.15.36', items: [
      { text: t('Ordnerstruktur: Schalter «Windows-sichere Namen» macht aus «:» ein « - », für Bibliotheken über Windows, SMB oder exFAT.'), admin: true },
      { text: t('Neuer Platzhalter {authors} mit allen Autoren. Bücher in einem Ordner, der alle ihre Autoren nennt, bleiben dort.'), admin: true },
      { text: t('Ordnerprüfung: Einzelne Vorschläge lassen sich ignorieren und wieder anzeigen.'), admin: true },
    ] },
  ]
}

/** Versionen vergleichen: «0.15.10» nach «0.15.9». */
export function newer(a: string, b: string): boolean {
  const x = a.split('.').map(Number), y = b.split('.').map(Number)
  for (let i = 0; i < Math.max(x.length, y.length); i++) {
    if ((x[i] ?? 0) !== (y[i] ?? 0)) return (x[i] ?? 0) > (y[i] ?? 0)
  }
  return false
}

let opener: (() => void) | null = null
export function setNewsOpener(f: (() => void) | null) { opener = f }
/** Profilmenü «Was ist neu»: alle sichtbaren Neuerungen, auch schon gesehene. */
export function showWhatsNew() { opener?.() }

export interface NewsState { server: string; seen: string; app: string | null; app_seen: string }

/** Was dieser Benutzer noch nicht gesehen hat: Server-Versionen nach «seen» bis zur laufenden, App-Versionen nach
 *  «app_seen» bis zu seiner App. Nur Punkte für seine Rolle; höchstens die letzten 5 Versionen. all: alles Sichtbare. */
export function pending(s: NewsState, admin: boolean, all = false): NewsRelease[] {
  return releases()
    .filter(r => r.version
      ? !newer(r.version, s.server) && (all || newer(r.version, s.seen))
      : !!r.app && !!s.app && !newer(r.app, s.app) && (all || newer(r.app, s.app_seen)))
    .map(r => ({ ...r, items: r.items.filter(i => admin || !i.admin) }))
    .filter(r => r.items.length > 0)
    .slice(0, 5)
}
