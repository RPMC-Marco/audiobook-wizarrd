import { t } from '../i18n'
import type { Feature } from '../session'

/** Verzeichnis aller Einstellungen: wo sie stehen, für wen, und welche Werte des Servers dazugehören.
 *  Daraus entstehen die Suche «Wo ist …?» und die Sprunglinks. backend/tests/test_settings_registry.py prüft,
 *  dass jeder Wert aus config.FIELDS und db.DEFAULTS hier einen Ort hat (Platzhalter * steht für die Sprache). */

export interface Place { path: string; label: string; admin?: boolean }
export const PLACES = {
  start: { path: '/verwaltung', label: t('Übersicht'), admin: true },
  pruefen: { path: '/pruefen', label: t('Prüfen'), admin: true },
  bibliothek: { path: '/verwaltung/bibliothek', label: t('Bibliothek & Ablage'), admin: true },
  laden: { path: '/verwaltung/laden', label: t('Suchen & Laden'), admin: true },
  bestand: { path: '/verwaltung/bestand', label: t('Bestand pflegen'), admin: true },
  erweitern: { path: '/verwaltung/erweitern', label: t('Bibliothek erweitern'), admin: true },
  benutzer: { path: '/verwaltung/benutzer', label: t('Benutzer & Einladungen'), admin: true },
  system: { path: '/verwaltung/system', label: t('System'), admin: true },
  vpn: { path: '/verwaltung/vpn', label: t('VPN'), admin: true },
  konto: { path: '/einstellungen/konto', label: t('Konto') },
  meldungen: { path: '/einstellungen/benachrichtigungen', label: t('Benachrichtigungen') },
  hoeren: { path: '/einstellungen/hoeren', label: t('Hören & Player') },
  entdecken: { path: '/einstellungen/entdecken', label: t('Entdecken') },
  darstellung: { path: '/einstellungen/darstellung', label: t('Darstellung & Sprache') },
  verknuepfungen: { path: '/einstellungen/verknuepfungen', label: t('Goodreads & API-Schlüssel') },
} satisfies Record<string, Place>
export type PlaceKey = keyof typeof PLACES

export interface Entry { label: string; place: PlaceKey; anchor?: string; words?: string; keys?: string[]; feature?: Feature }

export const ENTRIES: Entry[] = [
  // Verwaltung › Übersicht
  { label: t('Alles pausieren'), place: 'start', words: t('pause anhalten automatik'), keys: ['auto_paused'] },
  // Bibliothek & Ablage
  { label: t('Audiobookshelf'), place: 'bibliothek', anchor: 'abs', words: t('verbindung adresse schlüssel abs'), keys: ['ABS_URL', 'ABS_API_KEY', 'ABS_PUBLIC_URL'] },
  { label: t('Bibliotheken je Sprache'), place: 'bibliothek', anchor: 'abs', words: t('audible store ordner sprache weitere bibliotheken'), keys: ['ABS_LIBRARY_*', 'LIBRARY_*_ROOT', 'AUDIBLE_REGION_*', 'ABS_LIBRARIES_MORE'] },
  { label: t('Ablage in die Bibliothek'), place: 'bibliothek', anchor: 'ablage', words: t('import ablegen hardlinks ankunftsprüfung metadata.json match übersetzer wiedergabelisten playlist'), keys: ['IMPORT_ENABLED', 'IMPORT_HARDLINK', 'WRITE_METADATA_JSON', 'auto_import', 'auto_abs_match', 'auto_abs_lists'] },
  { label: t('Ordnerstruktur'), place: 'bibliothek', anchor: 'ordner', words: t('ordnerschema windows sichere namen ordnerprüfung verschieben zeichen ersetzen jahr'), keys: ['FOLDER_SERIES', 'FOLDER_SINGLE', 'FOLDER_SAFE', 'FOLDER_REPLACE', 'folders_resume'] },
  { label: t('Ablageregeln'), place: 'bibliothek', anchor: 'regeln', words: t('genre bibliothek regel'), keys: ['placement_rules'] },
  { label: t('Papierkorb der Bibliothek'), place: 'bibliothek', anchor: 'papierkorb', words: t('trash originale löschen'), keys: ['LIBRARY_TRASH', 'library_trash_keep_days', 'auto_library_trash_purge'] },
  // Suchen & Laden
  { label: t('Automatische Suche'), place: 'laden', anchor: 'suche', words: t('suchen fällig bände je lauf speicherplatz'), keys: ['auto_search', 'auto_batch', 'min_free_gb'] },
  { label: t('Prowlarr'), place: 'laden', anchor: 'quellen', words: t('indexer usenet torrent gedrosselt'), keys: ['PROWLARR_URL', 'PROWLARR_API_KEY', 'USENET_INDEXER_IDS', 'TORRENT_INDEXER_IDS', 'TORRENT_PACED_IDS', 'EBOOK_TORRENT_INDEXER_IDS'] },
  { label: t('Newznab-Indexer'), place: 'laden', anchor: 'quellen', words: t('usenet indexer'), keys: ['NEWZNAB_INDEXERS'] },
  { label: t('Usenet-Download'), place: 'laden', anchor: 'quellen', words: t('sabnzbd nzbget'), keys: ['USENET_CLIENT', 'SAB_URL', 'SABNZBD_API_KEY', 'NZBGET_USERNAME', 'NZBGET_PASSWORD', 'SAB_CATEGORY', 'USENET_COMPLETE_ROOT'] },
  { label: t('Torrent-Download'), place: 'laden', anchor: 'quellen', words: t('qbittorrent transmission deluge real-debrid torbox seeden'), keys: ['TORRENT_CLIENT', 'QBIT_URL', 'QBIT_USERNAME', 'QBIT_PASSWORD', 'QBIT_SAVE_ROOT', 'QBIT_CATEGORY', 'DEBRID_API_KEY', 'TORRENT_COMPLETE_ROOT', 'TORRENT_SEED'] },
  { label: t('Reihenfolge der Quellen'), place: 'laden', anchor: 'quellen', words: t('stopp punkte quellen'), keys: ['SOURCE_ORDER', 'SEARCH_STOP_SCORE'] },
  { label: t('Neue Releases abgleichen'), place: 'laden', anchor: 'rss', words: t('rss neueste releases indexer kontingent'), keys: ['rss_mode'] },
  { label: t('Sicherheitsprüfung'), place: 'laden', anchor: 'sicherheit', words: t('exe virus archiv fake sicherheit'), keys: ['preflight_mode'] },
  { label: t('Qualitäts-Upgrade'), place: 'laden', anchor: 'upgrade', words: t('kbit bitrate schwelle tonqualität'), keys: ['auto_upgrade', 'upgrade_kbps'] },
  { label: t('E-Books suchen'), place: 'laden', anchor: 'ebooks', words: t('epub ebook'), keys: ['auto_ebook', 'auto_ebook_listening', 'auto_ebook_upcoming', 'notify_ebook'] },
  { label: t('Download-Reste aufräumen'), place: 'laden', anchor: 'reste', words: t('aufräumen cleanup papierkorb frist endgültig löschen'), keys: ['auto_cleanup', 'trash_keep_days', 'auto_trash_purge', 'auto_sab_history'] },
  { label: t('Eingang automatisch übernehmen'), place: 'laden', anchor: 'eingang', words: t('eingang handimport automatisch import syncthing'), keys: ['auto_manual_import', 'auto_remove_originals'] },
  // Bestand pflegen
  { label: t('MP3 zu M4B umwandeln'), place: 'bestand', anchor: 'umwandeln', words: t('convert umwandlung'), keys: ['auto_convert'] },
  { label: t('Kapitel ergänzen'), place: 'bestand', anchor: 'kapitel', words: t('chapters kapitelmarken'), keys: ['auto_chapters'] },
  { label: t('Kapitelnamen von Audible'), place: 'bestand', anchor: 'kapitelnamen', words: t('chapters kapitelnamen chapter 1'), keys: ['auto_chapter_names'] },
  { label: t('Änderungen rückgängig'), place: 'bestand', anchor: 'rueckgaengig', words: t('rückgängig zurücksetzen journal match stapel') },
  { label: t('Metadaten-Lücken'), place: 'bestand', anchor: 'luecken', words: t('lücken sprecher cover beschreibung erscheinungsjahr ergänzen audible') },
  { label: t('ASIN abgleichen'), place: 'bestand', anchor: 'asin', words: t('audible ausgabe asin'), keys: ['auto_asin'] },
  { label: t('Sammelbände im Bestand aufteilen'), place: 'bestand', anchor: 'sammelbaende', words: t('omnibus sammelband publisher pack aufteilen schneiden'), keys: ['auto_libsplit'] },
  { label: t('Metadaten in die Dateien schreiben'), place: 'bestand', anchor: 'embed', words: t('tags einbetten'), keys: ['auto_embed'] },
  { label: t('Bestand auf Schäden prüfen'), place: 'bestand', anchor: 'schaeden', words: t('beschädigt defekt null-bytes'), keys: ['auto_integrity'] },
  // Bibliothek erweitern
  { label: t('Serien gehörter Autoren aufnehmen'), place: 'erweitern', anchor: 'autoren', words: t('autor serien'), keys: ['auto_author_series'] },
  { label: t('Wunschlisten abgleichen'), place: 'erweitern', anchor: 'wunsch', words: t('goodreads regal wunschliste') },
  { label: t('Weitere Kataloge'), place: 'erweitern', anchor: 'kataloge', words: t('audiosilo audiobook guild hardcover'), keys: ['FALLBACK_GUILD', 'FALLBACK_AUDIOSILO', 'HARDCOVER_TOKEN'] },
  // Benutzer
  { label: t('Zugänge'), place: 'benutzer', anchor: 'zugaenge', words: t('benutzer anlegen rolle administrator passwort löschen'), feature: 'users' },
  { label: t('Anmeldung'), place: 'benutzer', anchor: 'anmeldung', words: t('anmeldung abschalten login'), keys: ['auth_user', 'auth_hash'] },
  { label: t('Einladen'), place: 'benutzer', anchor: 'einladen', words: t('einladung qr'), feature: 'users' },
  { label: t('Weiterempfehlen'), place: 'benutzer', anchor: 'empfehlen', words: t('empfehlung empfehlen rechte wer wem'), keys: ['rec_mode'], feature: 'users' },
  { label: t('Konten aus Audiobookshelf'), place: 'benutzer', anchor: 'abskonten', words: t('abs übernehmen verknüpfen'), feature: 'users' },
  // System
  { label: t('Funktionen'), place: 'system', anchor: 'funktionen', words: t('essential abschalten hören entdecken statistik'), keys: ['feature_*', 'features_hint'] },
  { label: t('Meldungen über ntfy und Webhook'), place: 'system', anchor: 'kanaele', words: t('ntfy webhook discord slack teams testmeldung'), keys: ['notify', 'NTFY_URL', 'NTFY_TOPIC', 'NTFY_TOKEN', 'WEBHOOK_URL', 'PUBLIC_URL', 'notify_lang', 'notify_date'] },
  { label: t('Neue ABW-Version melden'), place: 'system', anchor: 'updates', words: t('update github version übersprungen'), keys: ['update_check', 'update_latest', 'update_checked', 'update_skipped'] },
  { label: t('Standard für Datum und Uhrzeit'), place: 'system', anchor: 'standards', words: t('format datum uhrzeit'), keys: ['date_format', 'time_format'] },
  { label: t('KI und Schnittstellen'), place: 'system', anchor: 'ki', words: t('mcp hermes claude prometheus home assistant kennzahlen'), keys: ['mcp_write', 'mcp_pick', 'mcp_pick_daily'] },
  { label: t('Übersetzen beim Mitlesen'), place: 'system', anchor: 'uebersetzen', words: t('übersetzen deepl libretranslate ki modell openai ollama mitlesen'), keys: ['TRANSLATE_PROVIDER', 'DEEPL_API_KEY', 'LIBRETRANSLATE_URL', 'LIBRETRANSLATE_API_KEY', 'LLM_URL', 'LLM_API_KEY', 'LLM_MODEL'] },
  { label: t('Hilfsdienste'), place: 'system', anchor: 'hilfe', words: t('flaresolverr whisper audible abstand handimport eingang'), keys: ['FLARESOLVERR_URL', 'WHISPER_MODEL', 'WHISPER_CACHE', 'AUDIBLE_DELAY', 'IMPORT_ROOT'] },
  { label: t('Aufgaben und Läufe'), place: 'system', anchor: 'aufgaben', words: t('verlauf hintergrund abgleiche fehler') },
  { label: t('Werte aus .env'), place: 'system', anchor: 'env', words: t('env umgebung datenordner') },
  { label: t('VPN'), place: 'vpn', words: t('gluetun tunnel kill-switch routing ip') },
  { label: t('VPN ein'), place: 'vpn', words: t('vpn an tunnel starten') },
  { label: t('VPN aus'), place: 'vpn', words: t('vpn aus normales internet') },
  { label: t('Neu verbinden'), place: 'vpn', words: t('reconnect tunnel neu') },
  // Mein Konto
  { label: t('Passwort ändern'), place: 'konto', words: t('anmeldung benutzername abmelden') },
  { label: t('Was du bekommst'), place: 'meldungen', words: t('benachrichtigungen glocke push wochen-zusammenfassung') },
  { label: t('Geräte mit Push'), place: 'meldungen', words: t('push handy browser') },
  { label: t('Player'), place: 'hoeren', words: t('springen zurückspulen schlaftimer nächstes buch'), keys: ['player_settings'], feature: 'listen' },
  { label: t('Tagespensum'), place: 'hoeren', anchor: 'tagespensum', words: t('ziel zieldatum minuten pro tag fertig hören'), feature: 'listen' },
  { label: t('Hörstände sichern'), place: 'hoeren', anchor: 'sicherung', words: t('sicherung backup wiederherstellen export hörstand'), feature: 'listen' },
  { label: t('Hinzugefügtes markieren'), place: 'entdecken', words: t('entdecken markieren'), feature: 'discover' },
  { label: t('Design und Sprache'), place: 'darstellung', words: t('hell dunkel sprache englisch französisch') },
  { label: t('Dein Datumsformat'), place: 'darstellung', words: t('datum uhrzeit format') },
  { label: t('Goodreads verknüpfen'), place: 'verknuepfungen', words: t('goodreads regal'), keys: ['goodreads_user', 'goodreads_shelf'] },
  { label: t('API-Schlüssel'), place: 'verknuepfungen', words: t('skript schlüssel mcp') },
]

/** Link zu einer Stelle: Pfad mit Sprungziel. */
export const href = (place: PlaceKey, anchor?: string) => PLACES[place].path + (anchor ? `#${anchor}` : '')

/** Ort in Worten, etwa «Verwaltung › Suchen & Laden». */
export function where(place: PlaceKey): string {
  const p: Place = PLACES[place]
  return `${p.admin ? t('Verwaltung') : t('Einstellungen')} › ${p.label}`
}

/** Treffer der Suche «Wo ist …?» für die Rolle und die eingeschalteten Funktionen. */
export function find(q: string, admin: boolean, features: Record<Feature, boolean>): Entry[] {
  const words = q.trim().toLowerCase().split(/\s+/).filter(Boolean)
  if (!words.length || q.trim().length < 2) return []
  return ENTRIES.filter(e => (admin || !(PLACES[e.place] as Place).admin) && (!e.feature || features[e.feature]))
    .filter(e => { const hay = `${e.label} ${e.words ?? ''} ${PLACES[e.place].label}`.toLowerCase(); return words.every(w => hay.includes(w)) })
    .slice(0, 8)
}
