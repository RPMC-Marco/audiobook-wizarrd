import { t } from './i18n'

/** Ein Punkt im Popup «Was ist neu». admin: nur für Administratoren (Einstellungen, Werkzeuge, Werkstatt). */
export interface NewsItem { text: string; admin?: boolean }
/** Neuerungen einer Server-Version («version») oder einer App-Version («app»). */
export interface NewsRelease { version?: string; app?: string; items: NewsItem[] }

/** Neueste zuerst. Bei jeder Version mit sichtbaren Änderungen ergänzen; kurze Sätze aus Sicht der Benutzer.
 *  Als Funktion, damit die Texte in der gerade gewählten Sprache kommen. */
export function releases(): NewsRelease[] {
  return [
    { app: '2.26', items: [
      { text: t('Fehlermeldungen der App erscheinen auf Englisch und Französisch nicht mehr teilweise auf Deutsch.') },
    ] },
    { version: '0.39.0', items: [
      { text: t('Serie verwalten: «Serie entfernen» geht jetzt auch mit vorhandenen Büchern, je Sprache wählbar. Die Ordner kommen in den Papierkorb der Bibliothek.'), admin: true },
    ] },
    { version: '0.38.1', items: [
      { text: t('Eine durch einen Neustart unterbrochene Umwandlung in M4B wird beim nächsten Start aufgeräumt und wiederholt.'), admin: true },
    ] },
    { version: '0.38.0', items: [
      { text: t('«Entdecken», Toplisten: Bestseller und Meistgehörtes kommen jetzt aus Audibles eigenen Verkaufslisten, wählbar nach Genre.') },
      { text: t('Neu unter den Toplisten für englische Titel: Beste des Jahres, Audie Awards und Goodreads Choice Awards, nach Jahr und Kategorie.') },
      { text: t('Handimport: Eine andere Lesung kann ein vorhandenes Buch ersetzen. ABW fragt unter «Prüfen» und übernimmt den neuen Sprecher.'), admin: true },
      { text: t('Handimport: Nach einem abgelehnten Versuch lässt sich der Ordner gleich wieder zuordnen, der Grund steht dabei.'), admin: true },
      { text: t('Serie verwalten: «Mit Audiobookshelf abgleichen» übernimmt sofort, was du selbst in die Bibliothek gelegt hast.'), admin: true },
      { text: t('Ausgaben, die Audible in einer Serie unter der falschen Bandnummer führt, verdrängen nicht mehr das richtige Buch.'), admin: true },
    ] },
    { version: '0.37.1', items: [
      { text: t('Die Serienansicht zeigt den Sprecher jetzt bei jedem Band.') },
      { text: t('«Entdecken»: Beim Sortieren nach Wertung stehen Titel mit weniger als 20 Stimmen nicht mehr zuoberst.') },
      { text: t('Auf Englisch und Französisch erscheinen weitere Meldungen nicht mehr auf Deutsch, zum Beispiel beim Aufteilen von Sammelbänden und beim Handimport.') },
      { text: t('Bände lassen sich auf breiten Bildschirmen wieder mit einem Klick in der Serie ignorieren.'), admin: true },
      { text: t('Handimport: MP3-Dateien mit Titeln wie «part 1», «part 2» gelten nicht mehr als falscher Band.'), admin: true },
      { text: t('Sammelbände, die ihre Bände nur mit Untertiteln nennen, stehen zur Auswahl von Hand und werden nach den Untertiteln aufgeteilt.'), admin: true },
    ] },
    { version: '0.37.0', items: [
      { text: t('Einzelne Bücher hinzufügen geht jetzt über «Buch hinzufügen» unter «Serien» und «Fehlend».') },
      { text: t('App: Unter «Als Nächstes» und im Blatt jedes Buchs wählst du selbst, was offline aufs Gerät kommt, zum Beispiel vor einer Reise.') },
      { text: t('Fehlend: Ein Knopf kopiert Titel und Autor, um anderswo zu suchen.') },
      { text: t('Fehlende Einzelbücher lassen sich im Blatt des Buchs ganz aus ABW entfernen.'), admin: true },
      { text: t('Metadaten-Lücken führen direkt zum Buch und nach Audiobookshelf.'), admin: true },
      { text: t('Fehlende E-Books: «Audible Originals» zeigt Hörbücher, zu denen es oft kein E-Book gibt, und markiert sie gesammelt.'), admin: true },
    ] },
    { version: '0.36.2', items: [
      { text: t('Der Papierkorb der Bibliothek hat eine eigene Frist und lässt sich automatisch leeren (Verwaltung › Bibliothek, zuerst aus).'), admin: true },
      { text: t('Bände einer Serie, die alle gleich heissen und fast gleich lang sind, gelten nicht mehr als dasselbe Hörbuch und werden wieder gesucht.'), admin: true },
      { text: t('Von Hand dazugelegte E-Books verschwinden schneller aus der Liste der fehlenden, und der Goodreads-Abgleich sagt, wenn nur ein anderer Audible-Store das Buch führt.'), admin: true },
      { text: t('Meldungen der Glocke gehen auch an ntfy und den Webhook, ausser persönliche. Etiketten aufgeteilter Sammelbände bleiben nicht mehr in qBittorrent liegen.'), admin: true },
    ] },
    { version: '0.36.1', items: [
      { text: t('E-Books werden nicht mehr verworfen, nur weil ein anderer Band denselben Untertitel trägt oder das EPUB bloss den Untertitel nennt.'), admin: true },
      { text: t('Hörbücher mit einer eigenen Nummer im Titel, etwa «Part 2» als Band 7, gelten nicht mehr als falscher Band.'), admin: true },
    ] },
    { version: '0.36.0', items: [
      { text: t('Handimport: E-Books werden auch dann ihrem Hörbuch zugeordnet, wenn Untertitel oder Serienname fehlen. Bei einzelnen Dateien zählt auch der Dateiname.'), admin: true },
      { text: t('Übernommene E-Books stehen im Handimport unter «Schon im Bestand» statt erneut zur Auswahl.'), admin: true },
      { text: t('Fehlender Band mit dem falschen Sprecher? Tippe am Band auf den Sprecher und wähle die Lesung, die ABW suchen soll.'), admin: true },
    ] },
    { version: '0.35.0', items: [
      { text: t('«Entdecken» richtet sich nur noch nach dem, was du selbst hörst: Was nur über eine andere Liste lief, etwa «Zum Einschlafen», zählt dort nicht mehr. Die Vorschläge dieser Liste berücksichtigen es weiterhin.') },
      { text: t('Rund 50 englische und französische Kurztexte sagen jetzt das Richtige, zum Beispiel in der Statistik, im Hörverlauf und bei den Benutzern.') },
    ] },
    { version: '0.34.1', items: [
      { text: t('Übersetzungen ergänzt: Einige Hinweise erschienen auch auf Englisch oder Französisch noch auf Deutsch, zum Beispiel beim Vormerken neuer Titel und in der E-Book-Suche.') },
    ] },
    { version: '0.34.0', items: [
      { text: t('Jede eigene Wiedergabeliste hat jetzt eigene Vorschläge unter «Empfohlen und Vorschläge»: passend zu dem, was auf ihr steht oder von ihr gehört wurde, aus deiner Bibliothek und neu von Audible. «Entdecken» und deine Standardliste bleiben, wie sie waren.') },
    ] },
    { version: '0.33.0', items: [
      { text: t('«Hören»: Zieh eine Serie an den Punkten links nach oben oder unten, um die Reihenfolge zu ändern. Steht die Liste auch in Audiobookshelf, wird sie dort gleich angepasst.') },
      { text: t('«Prüfen» öffnet schneller: Der letzte Stand steht sofort da und wird im Hintergrund aufgefrischt.'), admin: true },
    ] },
    { version: '0.32.1', items: [
      { text: t('«Hören»: Die Fenster für neue Listen und Einstellungen öffnen sich jetzt immer im sichtbaren Bereich und lassen sich ganz scrollen.') },
      { text: t('Serien nimmst du direkt beim aktuellen Buch oder unter «Bearbeiten» von der Liste, mit «Rückgängig» kommen sie an ihren Platz zurück.') },
    ] },
    { version: '0.32.0', items: [
      { text: t('Die Seite «Hören» ist neu: oben deine Listen, darunter das aktuelle Buch und was danach kommt. Tippe auf eine Serie, um ihre Bände zu sehen.') },
      { text: t('Du kannst mehrere Wiedergabelisten anlegen, zum Beispiel «Zum Einschlafen». Beim Hinzufügen fragt ABW, auf welche Liste. Aus «To Read» wird «Meine Wiedergabeliste».') },
      { text: t('Deine Listen können auch in Audiobookshelf als Playlists erscheinen, das wählst du in den Einstellungen der Liste. Ändere sie immer in ABW: Änderungen in Audiobookshelf setzt ABW zurück.') },
      { text: t('Unter Bibliothek & Ablage lässt sich abschalten, dass ABW die Wiedergabelisten nach Audiobookshelf überträgt.'), admin: true },
    ] },
    { app: '2.25', items: [
      { text: t('Die App holt die Serienübersicht einmal in der Nacht, damit sie am Morgen sofort dasteht. Je nach Energiesparen verschiebt Android das auf später.') },
    ] },
    { version: '0.31.0', items: [
      { text: t('Die Serienübersicht steht sofort da und die Suche findet Serien, Autoren und einzelne Bände ohne Wartezeit. Der neuste Stand lädt im Hintergrund nach.') },
      { text: t('Serienseiten öffnen schneller: Cover und Titel erscheinen gleich, zuletzt geöffnete Serien samt allen Bänden.') },
    ] },
    { version: '0.30.0', items: [
      { text: t('Die Serienseite ist neu gestaltet: grosse Cover, ein Knopf zum Weiterhören und eine schlanke Liste der Bände. Bei mehreren Lesungen wählst du oben Sprache und Sprecher und siehst nur diese Fassung.') },
      { text: t('Tippe auf einen Band für alles Weitere: gehört, Bewertung, Zieldatum und E-Book. Das kleine Buch zeigt, ob ein EPUB da ist (grün) oder fehlt (rot).') },
      { text: t('Suche, Automatik, Überwachung, Lesungen und Trennen liegen jetzt gesammelt unter «Serie verwalten».'), admin: true },
    ] },
    { version: '0.29.1', items: [
      { text: t('Serien: Sammelbände wie «1-2» stehen jetzt an der richtigen Stelle statt am Ende, und nach einem Sammelband geht es mit dem nächsten Band weiter.') },
    ] },
    { version: '0.29.0', items: [
      { text: t('Neu unter «Fehlend»: «E-Books» listet Hörbücher ohne E-Book. Dort suchst du sie einzeln oder markierst mit «Gibt es nicht», dass kein E-Book vorhanden ist; ABW sucht dann nicht mehr danach.'), admin: true },
      { text: t('Handimport: ABW vergleicht Spielzeit und Sprecher des Ordners mit den Vorschlägen und erkennt, wenn der Band mit einer anderen Lesung geführt wird.'), admin: true },
      { text: t('Handimport: vorhandene E-Books ersetzen, Ordner im Eingang löschen (Papierkorb), «Schon im Bestand» trotzdem zuordnen und Ausgeblendetes wieder zeigen.'), admin: true },
    ] },
    { version: '0.28.1', items: [
      { text: t('Handimport: ABW hält ein anderes Buch mit ähnlichem Titel und gleicher Grösse nicht mehr für eine Kopie. Schon übernommene Ordner und E-Books stehen jetzt unter «Schon im Bestand».'), admin: true },
      { text: t('Hörbücher, deren Teile in Ordnern mit gleichen Dateinamen liegen, lassen sich jetzt ablegen; die Reihenfolge der Teile bleibt.'), admin: true },
      { text: t('«Änderungen rückgängig» zeigt die Überschriften jetzt in der gewählten Sprache.'), admin: true },
    ] },
    { version: '0.28.0', items: [
      { text: t('«Sprecher» unter «Ich» zeigt jetzt, welche Serien du mit einer Stimme gehört hast. Mit «Hörprobe» hörst du 30 Sekunden ab Kapitel 2, ohne dass es im Hörverlauf erscheint.') },
      { text: t('Serienseite: «Lesungen» zeigt je Band, welche Sprecher Audible führt. Du wählst einen Sprecher für die ganze Serie oder für einen Band; ohne Wahl gilt der Sprecher, der die meisten vorhandenen Bände liest.'), admin: true },
      { text: t('Neu: «Sprecher korrigieren» (Stift am Band), wenn ABW ein Buch mit dem falschen Sprecher führt. Die Spielzeit der Dateien zeigt, welche Ausgabe passt.'), admin: true },
      { text: t('Handimport: Führt ABW den Band schon mit einem anderen Sprecher, fragt es jetzt nach, statt mit einer Fehlermeldung abzubrechen. Die Suche zeigt auch Lesungen aus anderen Regionen.'), admin: true },
    ] },
    { version: '0.27.0', items: [
      { text: t('Sprecher bewertest du jetzt unabhängig vom Buch, mit einem Pegel statt Sternen. ABW fragt nur noch selten: in der ersten Serie mit einer Stimme beim ersten und letzten Band, in weiteren Serien beim ersten Buch, höchstens viermal je Stimme.') },
      { text: t('Neu unter «Ich»: «Sprecher» zeigt deine liebsten Stimmen. Dort kannst du ihnen folgen oder die Fragen abstellen.') },
      { text: t('Neu unter «Entdecken»: «Beliebte Sprecher» mit Titeln deiner Lieblingsstimmen, auch Hörspielen, in denen sie mitmachen. Mit Hörprobe.') },
    ] },
    { version: '0.26.0', items: [
      { text: t('Handimport: Einzelne M4B-, M4A- und EPUB-Dateien direkt im Eingangs- oder Download-Ordner erscheinen jetzt als eigenes Buch, eine MP3 nur, wenn sie dort allein liegt.'), admin: true },
      { text: t('Neuer Schalter «Originale im Eingang nach dem Import entfernen» (aus): Ist das Buch in Audiobookshelf, wandert der Quellordner in den Papierkorb des Eingangs. Braucht einen beschreibbar eingebundenen Eingang.'), admin: true },
    ] },
    { version: '0.25.0', items: [
      { text: t('E-Books: Liegt im Hörbuch-Download ein EPUB, kommt es beim Ablegen mit in den Buchordner. Beim Ersetzen bleibt das E-Book des alten Ordners erhalten.'), admin: true },
      { text: t('Handimport: Ordner, in denen nur ein E-Book liegt, erscheinen jetzt auch. Das EPUB kommt in den Ordner des Hörbuchs im Bestand.'), admin: true },
      { text: t('Neue Schalter unter Suchen & Laden: den Verlauf von SABnzbd oder NZBGet nach abgeschlossenen Aufträgen leeren und Ordner aus dem Eingang mit eindeutiger Zuordnung automatisch übernehmen. Beide sind aus.'), admin: true },
      { text: t('SABnzbd bekommt das NZB unter dem Buchtitel, Warnungen dort zeigen so, welches Buch gemeint ist.'), admin: true },
    ] },
    { version: '0.24.0', items: [
      { text: t('Ablage: Einzeldateien, die das Usenet-Programm nach dem Auftrag benannt hat («abw-…»), heissen jetzt nach dem Buch. Die Ordnerprüfung findet solche Dateien im Bestand und benennt sie um.'), admin: true },
      { text: t('Handimport: Die Kopie im Download-Ordner verschwindet, sobald das Buch in Audiobookshelf angekommen ist.'), admin: true },
    ] },
    { version: '0.23.1', items: [
      { text: t('Hörbücher aus mehreren CD-Ordnern behalten beim Ablegen ihre Reihenfolge, auch wenn die Dateinamen in jedem Ordner neu zählen.'), admin: true },
    ] },
    { version: '0.23.0', items: [
      { text: t('Neue Schalter für metadata.json, das Matchen nach der Ablage und das Aufteilen von Sammelbänden. Ordner verschiebt ABW nur mit freigeschalteter Ablage und wartet dabei nicht mehr auf Audiobookshelf.'), admin: true },
      { text: t('Sammelbände: «Nicht aufteilen» blendet einen unsicheren Fall dauerhaft aus, der Titel führt zur Serie. Die Seriensuche findet auch Buchtitel.') },
      { text: t('Ordner mit Umlauten, die das NAS zerlegt speichert, lassen sich wieder verschieben.'), admin: true },
    ] },
    { version: '0.22.2', items: [
      { text: t('Unraid und Freigaben: ABW beachtet jetzt die Variable UMASK. Mit UMASK=000 lassen sich neue Ordner in der Bibliothek auch über das Netzwerk umbenennen und verschieben.'), admin: true },
    ] },
    { version: '0.22.1', items: [
      { text: t('Besser lesbar: Nebentexte haben mehr Kontrast, kleine Texte wachsen mit der Schriftgrösse des Geräts mit, und auf «Hören» behalten Titel bei grosser Schrift ihren Platz.') },
      { text: t('Verwaltung › VPN: optionaler Status und Ein/Aus/Neu verbinden für den bestehenden Tunnel, nur für Administratoren.'), admin: true },
    ] },
    { version: '0.22.0', items: [
      { text: t('Serien- und Buchkarten zeigen neben den Sternen in ABW die Wertung bei Audible. Unter Entdecken lässt sich nach der Audible-Wertung filtern und sortieren.') },
      { text: t('Eigene Regale auf «Hören»: Reihen nach Regeln wie «unter 6 h, nicht angefangen, Deutsch» oder «nächste ungehörte Hörspielfolge».') },
      { text: t('Tagespensum (unter Einstellungen › Hören einschalten): Zieldatum für ein Buch oder eine Serie, «Hören» zeigt die Minuten pro Tag.') },
      { text: t('Der Markdown-Export der Notizen nennt das Kapitel und verlinkt jede Stelle zum Weiterhören in ABW.') },
      { text: t('Goodreads-Abgleich je Titel: übernommen, übersprungen, unklar (mit «Zuordnen») und fehlgeschlagen.') },
      { text: t('Bestand pflegen: Metadaten-Lücken mit «Von Audible ergänzen», Rückgängig für Stapeländerungen in Audiobookshelf und eine genauere Schadensdiagnose (Datei, Zeit, Kapitel); bei gleichen Dateinamen ersetzt ABW nur beschädigte Dateien.'), admin: true },
    ] },
    { version: '0.21.1', items: [
      { text: t('Fällt eine Quelle länger aus, sucht die Automatik nicht mehr jede Stunde neu, sondern wartet bei jedem weiteren Fehler doppelt so lang, höchstens einen Tag.'), admin: true },
    ] },
    { version: '0.21.0', items: [
      { text: t('Übersetzen beim Mitlesen: Satz antippen und «Übersetzen» wählen, er erscheint in der Sprache der Oberfläche. Dienst wählbar unter Verwaltung › System: DeepL, LibreTranslate oder ein KI-Modell.') },
    ] },
    { version: '0.20.5', items: [
      { text: t('Die Ankunftsprüfung verwirft Teilband 5.1 nicht mehr, wenn die Tags nur «Teil 1» nennen.') },
    ] },
    { version: '0.20.4', items: [
      { text: t('Downloads mit Unterordnern je CD und gleichen Dateinamen («CD 1/01 Track 1.mp3», «CD 2/01 Track 1.mp3») lassen sich ablegen; die Dateien bekommen die Nummer der CD vorangestellt.') },
    ] },
    { version: '0.20.3', items: [
      { text: t('Die Suche erkennt Teilbände, deren Release Band und Teil getrennt nennt («Black Witch 05 - Offenbarung - Teil 1» für Band 5.1).') },
    ] },
    { version: '0.20.2', items: [
      { text: t('Liegt im Buchordner schon ein vorab geladenes E-Book mit Cover, kommt das Hörbuch trotzdem dazu; das vorhandene Cover bleibt.') },
      { text: t('E-Books, deren Titel den Seriennamen weglässt («Last Light» statt «Halo: Last Light») oder nur Serie und Band nennt, werden nicht mehr fälschlich abgelehnt.') },
    ] },
    { version: '0.20.1', items: [
      { text: t('Fehlermeldungen der Suche (etwa ein in Prowlarr gesperrter Indexer) erscheinen jetzt ganz in der gewählten Sprache.') },
    ] },
    { app: '2.24', items: [
      { text: t('Ein zweiter Tipp auf Play während des Ladens startet das Buch nicht mehr neu, und eine Pause beim Puffern bleibt eine Pause.') },
      { text: t('Offline und anderswo getrennt weitergehört? Die App fragt beim Öffnen, wo es weitergehen soll, mit Kapitel, Zeit und wann.') },
      { text: t('Downloads werden nach dem Laden geprüft: Ist eine Datei unvollständig oder hat sich das Buch auf dem Server geändert, lädt die App es neu.') },
      { text: t('Im Mitlesen einen Satz antippen und «Notiz» wählen: Satz, eigene Notiz und Stelle landen unter «Lesezeichen & Notizen».') },
      { text: t('Hörstände sichern nimmt offline Gehörtes mit, das noch nicht übertragen ist. Die Datei liegt im Ordner «Downloads».') },
    ] },
    { version: '0.20.0', items: [
      { text: t('Neue Seite «Lesezeichen & Notizen» unter «Ich»: alle Lesezeichen und Notizen aller Bücher, mit Suche, Filter nach Buch oder Serie und Export als Markdown. Antippen spielt ab der Stelle.') },
      { text: t('Hörstände sichern und wiederherstellen (Einstellungen › Hören & Player): Die Vorschau zeigt, was sich ändert, und übernimmt nur Stände, die neuer sind als in Audiobookshelf.') },
    ] },
    { version: '0.19.0', items: [
      { text: t('Problem melden: Im Player unter «Mehr» meldest du, was an einem Buch nicht stimmt (Ton bricht ab, falscher Band, Kapitel …). Die Stelle geht mit, und du bekommst Bescheid, sobald es erledigt ist.') },
      { text: t('Bestand pflegen zeigt gemeldete Probleme mit Hörprobe ab der Stelle, Suche nach Ersatz und Abschluss mit Antwort an die meldende Person.'), admin: true },
      { text: t('Sicherheitsprüfung der Downloads: ausführbare Dateien, Archive in Torrents, wenig Audio und eine Grösse, die nicht zur Laufzeit passt. Läuft zuerst nur meldend (Suchen & Laden).'), admin: true },
      { text: t('Neue Releases abgleichen: ABW liest alle 30 Minuten die neuesten Einträge der Indexer und prüft sie gegen fehlende Bände. Zuerst nur protokolliert (Suchen & Laden).'), admin: true },
      { text: t('Kapitelnamen von Audible: Bücher mit «Chapter 1, 2, 3» bekommen auf Freigabe die echten Namen, wenn die Kapitel zu Audible passen (Bestand pflegen).'), admin: true },
    ] },
    { version: '0.18.0', items: [
      { text: t('Monatsrückblick: Im Rückblick lässt sich jetzt auch ein einzelner Monat wählen. Am Monatsanfang kommt eine Meldung zum vergangenen Monat (abschaltbar unter Meldungen).') },
      { text: t('Als Bild teilen: Der Rückblick erzeugt eine Collage aus den Covern deiner Bücher, quadratisch oder im Hochformat, auf Wunsch nur fertig gehörte oder gut bewertete.') },
      { text: t('Sprecher getrennt bewerten: Nach dem Hören und unter «Meine Bewertungen» bekommt der Sprecher eigene Sterne. Sie zählen bei den Sprechern in der Statistik und bei «Für dich».') },
      { text: t('Die Prüfung liest eine beiliegende metadata.opf: Nennt sie die gesuchte ASIN, gilt das als Beleg für das richtige Buch, nennt sie einen anderen Band der Serie, fällt der Download durch.'), admin: true },
    ] },
    { version: '0.17.5', items: [
      { text: t('Die Prüfung verwirft Teilbände wie «Band 5.1» nicht mehr, wenn die Datei Band und Teil getrennt nennt («Teil 1 (Serie 5)»).'), admin: true },
    ] },
    { version: '0.17.4', items: [
      { text: t('KI-Assistenten (MCP) sehen jetzt auch deinen Hörfortschritt, deine Hörstunden, deinen Geschmack, Serienlücken und liegengebliebene Bücher, jeweils nur für dein eigenes Konto.') },
      { text: t('MCP für Administratoren: Hördaten eines genannten Mitglieds und eine Übersicht über alle. Erweiterungen können mit plugins.add_mcp_tool eigene lesende Werkzeuge anmelden.'), admin: true },
    ] },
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
