# RoomFlow Light

Raumbasierte Lichtsteuerung für Home Assistant mit grafischem Editor.

## Installation

### Über HACS (empfohlen)

1. HACS → oben rechts Menü → **Benutzerdefinierte Repositories**.
2. Repository-URL `https://github.com/Nero8Eye/roomflow-light` eintragen, Kategorie **Integration**.
3. **RoomFlow Light** installieren und Home Assistant neu starten.
4. Einstellungen → Geräte & Dienste → Integration hinzufügen → **RoomFlow Light**.
5. Im Seitenmenü **RoomFlow Light** öffnen (nur für Administratoren sichtbar).

### Manuell

Ordner `custom_components/roomflow_light` nach `/config/custom_components/roomflow_light` kopieren, Home Assistant neu starten und weiter wie oben ab Schritt 4.

Beim ersten Öffnen schlägt der Editor unter «Erste Schritte» alle Räume vor, die ein Licht und einen Bewegungssensor haben.

## Editor

- **Etagen-Auswahl** oben rechts: zeigt immer nur die Räume der gewählten Etage. Die letzte Etage wird im Browser gemerkt.
  Beziehungen zu Räumen anderer Etagen erscheinen als Pfeil mit Namensschild unter dem Raum und lassen sich anklicken.
- **Schön anreihen**: ordnet die Räume der Etage in Spalten entlang der Beziehungen an (Quelle links, Ziele rechts),
  Räume ohne Beziehung folgen als Raster darunter.
- **Zoom und Bewegen**: Mausrad zoomt um den Mauszeiger, Ziehen auf dem Hintergrund verschiebt, zwei Finger zoomen und
  verschieben auf dem Smartphone; dazu die Knöpfe +, − und «Alles einpassen».
- **Smartphone**: Unter 800 px Breite steht die Karte oben und die Einstellungen darunter; Bedienelemente und Anfasser
  sind grösser. Beziehungen lassen sich auch ohne Ziehen über die Auswahlfelder «Anderen Raum aufwärmen…» und
  «Aufgewärmt von anderem Raum…» anlegen.
- **Räume vorbereiten**: Auch Räume, die noch nicht aktiv sind, lassen sich vollständig einrichten: Beziehungen ziehen,
  Tageszeiten, Szenen und Optionen einstellen. Das alles wirkt erst, wenn du den Raum mit «RoomFlow Light steuert diesen Raum»
  aktivierst (und bei Beziehungen: wenn beide Räume aktiv sind). Szenen-Entitäten und Sensoren gibt es nur für aktive Räume, Szenen zusätzlich nur für Räume mit Lampen.
- **Warnhinweise** pro Raum (kein Licht, kein Sensor, Tageslicht-Aus ohne Helligkeitssensor, unbekannte Entität,
  gleiche Startzeiten); betroffene Räume zeigen ein «!».
- **Ungespeicherte Änderungen**: Der Speichern-Knopf zeigt einen Punkt, der Browser warnt beim Schliessen oder Neuladen,
  und beim Wechsel in einen anderen Bereich von Home Assistant bleiben die Änderungen für die Rückkehr erhalten.
- **Protokoll** pro Raum: die letzten 40 Entscheidungen, z. B. «Nicht eingeschaltet: zu hell (180 lx, Schwelle 50 lx)».
- **Sicherung**: Export und Import der Konfiguration als JSON-Datei (nach dem Import speichern).

## Funktionsweise

- **Räume** sind die Bereiche (Areas) von Home Assistant, gruppiert nach Etage. Lichter, Bewegungs-/Präsenzsensoren
  (`motion`, `occupancy`, `presence`) und Helligkeitssensoren werden automatisch zugeordnet, auch über das Gerät.
  Im Editor lassen sich Entitäten ausschliessen und eigene hinzufügen.
- **Tageszeiten pro Raum**: Jeder Raum hat seine eigene Liste von Tageszeiten, die du im Editor mit «+» hinzufügst
  und löschst (mindestens eine). Eine einzelne gilt den ganzen Tag. Pro Tageszeit stellst du Name, Beginn,
  **Nachlauf nach Abwesenheit**, Aufwärm-Helligkeit und optional einen eigenen **Übergang** ein.
  Der Beginn ist eine feste Uhrzeit oder relativ zu **Sonnenaufgang bzw. Sonnenuntergang** (Versatz −360…+360 Minuten).
  Es gilt die zuletzt gestartete Tageszeit; Zeiten nach Mitternacht gehören noch zur letzten Tageszeit des Vortags.
  Eine Zeitleiste zeigt die Tageszeiten des Raums über 24 Stunden.
- **Eigene Szenen**: In jeder Tageszeit legst du für jede Lampe fest, ob sie verändert wird, ob sie an oder aus ist,
  die Helligkeit sowie Farbe, Farbtemperatur oder Effekt. Angeboten wird nur, was die Lampe laut Home Assistant kann.
  Lampen ohne gespeicherte Einstellung schalten mit 100 % ein. Ein gewählter Effekt hat Vorrang vor Farbe und Temperatur.
  - **Aktuellen Zustand übernehmen** liest Helligkeit, Farbe und Effekt der Lampen, wie sie gerade sind.
  - **Vorschau** wendet die Szene sofort an, auch ohne zu speichern.
  - **In andere Räume kopieren** legt die Tageszeit samt Szene in beliebigen aktivierten Räumen an.
- **Auslösen**: Jede Tageszeit eines aktivierten Raums ist als Szenen-Entität verfügbar (Gerät «RoomFlow Light <Raum>») und
  lässt sich in Automationen mit `scene.turn_on` (auch mit `transition`) oder per Knopfdruck im Dashboard auslösen.
  Eine von Hand ausgelöste Szene übergibt den Raum an die manuelle Steuerung. Bleibt das Licht nach einer Abwesenheit an,
  schaltet die Option «Manuell eingeschaltete Lichter nach Abwesenheit ausschalten» es später aus (pro Raum abschaltbar).
- **Entitäten bleiben aktuell**: Szenen, Zustands-Sensor und Pausen-Schalter folgen jeder Änderung automatisch. Neue oder
  geänderte Tageszeiten (auch globale Phasen und Sonnenstufen) erscheinen als Szenen im richtigen Raum, umbenannte Räume
  benennen ihr Gerät um, und Entitäten gelöschter oder deaktivierter Räume werden samt leerem Gerät entfernt, auch wenn
  der Raum gelöscht wurde, während Home Assistant nicht lief. Ein vom Benutzer vergebener Gerätename bleibt erhalten.
  Das Gerät eines Raums wird dem gleichnamigen Home-Assistant-Bereich zugeordnet (nur solange es noch keinen hat), damit
  Szenen, Sensor und Schalter im Bereich erscheinen.
  Alle Szenen der Integration liegen in der Szenen-Kategorie «RoomFlow Light» (wird automatisch angelegt; eine von
  dir gewählte andere Kategorie bleibt erhalten).
- **Sperre nach manuellem Ausschalten**: Schaltest du das Licht eines Raums von Hand aus, schaltet die Automatik es
  für die eingestellte Zeit (Standard 2 Minuten) nicht wieder ein, auch wenn noch Bewegung erkannt wird.
- **Beziehungen** sind gerichtete Pfeile. Bewegung in Raum A versetzt Raum B in den Aufwärm-Modus, wenn die
  Einschaltbedingungen von B (ausser Bewegung) erfüllt sind: B ist aktiv, kein Licht an, Helligkeit unter der Schwelle,
  keine Sperre. Aufwärmen löst nie selbst weiteres Aufwärmen aus; es gibt daher weder Kaskaden noch Ping-Pong.
  - **Aufwärm-Helligkeit**: Standard ist der Wert der aktuellen Tageszeit des Zielraums (Prozent der Szenenhelligkeit,
    `0` = kein Aufwärmen). Eine Beziehung kann ihn mit einer eigenen Zahl überschreiben.
  - **«Immer in normaler Helligkeit auslösen»** gilt nur für die Richtung dieser Beziehung: Der Zielraum bekommt die Szene
    ohne Dimmung, bleibt aber im Aufwärm-Modus und schaltet nach der Aufwärm-Dauer wieder aus, falls dort keine Bewegung folgt.
  - **Zielraum folgt (einschalten und anbehalten)**: Pro Beziehung und nur in ihrer Richtung. Bewegung im Quellraum schaltet den
    Zielraum mit der vollen Szene ein (nicht gedimmt) und hält ihn an, solange der Quellraum Bewegung sieht, auch wenn im
    Zielraum selbst keine ist. Endet die Bewegung im Quellraum und gibt es im Zielraum keine eigene, beginnt dessen normaler
    Nachlauf. Geeignet z. B. für offene Wohn-/Essbereiche. Bedingungen wie beim normalen Einschalten: keine Sperre nach
    manuellem Ausschalten, nicht zu hell, Raum aktiv. Das Aufwärmen und seine Einstellungen gelten für diese Beziehung dann nicht.
    Zwei Richtungen können sich gegenseitig anbehalten, solange in einem der Räume jemand ist; es entsteht keine Endlosschleife.
  - **Tageszeiten verwenden**: Mit dieser Option lässt sich eine Beziehung auf bestimmte Tageszeiten des Zielraums beschränken,
    z. B. tagsüber den Gang aufwärmen, nachts nicht. Es zählt die Tageszeit des Zielraums zum Zeitpunkt der Bewegung; gilt für
    Aufwärmen und «folgt». Ohne die Option reagiert die Beziehung immer; die Auswahl bleibt beim Ausschalten erhalten.
    Das Protokoll nennt übersprungene Auslöser.
  - **Richtung erkennen**: Eine Beziehung kann auf bestimmte Bewegungssensoren des Quellraums beschränkt werden.
    So wärmt z. B. nur der Sensor an der Treppe den Gang auf. Ohne Auswahl zählt jeder Sensor des Raums.
- **Tageslicht-Aus**: Liegt die Helligkeit länger als die eingestellte Dauer über dem Grenzwert, wird das Licht
  ausgeschaltet, auch bei Anwesenheit. Eingeschaltet wird erst wieder, wenn die Helligkeit unter die Einschaltschwelle fällt.
- **Sperr-Entität**: Solange sie `on` ist, pausiert die gesamte Automatik.
- **Halte-Entitäten**: Pro Raum Entitäten, die den Raum eingeschaltet halten, solange sie im gewählten Zustand sind
  (Mediaplayer spielt, Fernseher an, Bettsensor belegt, Badezimmertür geschlossen). Sie schalten einen Raum nie von
  selbst ein; läuft die Nachlaufzeit schon, setzen sie den Raum wieder auf «aktiv».
- **Manuelle Helligkeit**: Dimmst du ein Licht eines aktiven Raums von Hand, bleibt die Helligkeit, bis der Raum
  verlassen wird. Szenenwechsel, Tageslicht-Anpassung und Überblendung lassen es in Ruhe. Erkannt wird nur die Helligkeit,
  nicht Farbe oder Farbtemperatur. Pro Raum abschaltbar.
- **Schutz vor hängenden Sensoren**: Optional pro Raum eine maximale Einschaltdauer und eine Zeit, nach der ein
  dauerhaft aktiver Sensor ignoriert wird, bis er sich wieder ändert. Nicht verfügbare Bewegungs- und Halte-Entitäten
  gelten als ruhig und werden im Protokoll vermerkt. Beides ist standardmässig aus, weil Präsenzsensoren legitim lange an sein können.
- **Tageslicht-Ausgleich**: Die Szenenhelligkeit sinkt linear von 100 % (bis «volle Helligkeit bis» in lx) auf die
  niedrigste Helligkeit (ab «niedrigste Helligkeit ab» in lx). Braucht einen Helligkeitssensor im Raum. Angepasst wird
  höchstens einmal pro Minute und erst ab einer Änderung von 3 %.
- **Fliessende Übergänge**: In den letzten N Minuten vor Beginn der nächsten Tageszeit gleiten Helligkeit und
  Farbtemperatur zur nächsten Szene. Das gilt nur, wenn beide Szenen denselben Farbmodus für das Licht verwenden.
- **Taster und Wandschalter**: `event`-Entitäten (kurzer und langer Druck über den Ereignistyp), `button` und
  `input_button` (nur kurz) sowie `binary_sensor` und `switch` (ab 1 s Druckdauer lang). Kurz schaltet die Szene des
  Raums ein (und läuft nach der Nachlaufzeit aus, wenn niemand erkannt wird) oder das Licht aus; lang schaltet alle
  Räume oder nur diesen Raum aus. Nach dem Ausschalten gilt die Sperrzeit.
- **Vorwarnung**: Kurz vor dem Ausschalten (einstellbar, höchstens die Hälfte der Nachlaufzeit) werden eingeschaltete
  Lichter auf die Warnhelligkeit gedimmt. Bewegung stellt die Szene wieder her.
- **Live-Übersicht** in den globalen Einstellungen: alle gesteuerten Räume mit Zustand, Tageszeit, Helligkeit, Symbolen
  (Licht, Bewegung, gehalten, gesperrt, von Hand eingestellt, pausiert) und der letzten Entscheidung.
- **Globale Tageszeiten**: Phasen des Tages (Beginn, Nachlauf, Aufwärmen, Helligkeit, Farbe oder Farbtemperatur,
  Licht an/aus), die alle Räume im globalen Modus gemeinsam nutzen. Sie sind die Vorgabe für neu eingerichtete Räume.
  Die Werte wechseln in einem Schritt, wenn die nächste Phase beginnt. Pro Phase lässt sich auch «Helligkeit nicht
  verändern» und «Aktuelle Farbe beibehalten» wählen.
- **Beleuchtung pro Raum**: «Globale Tageszeiten», «Sonnensimulation» oder «Eigene Tageszeiten» für Räume, die anders
  gesteuert werden sollen. Bereits gespeicherte Räume behalten ihre eigenen Tageszeiten; die eigenen Tageszeiten bleiben
  auch gespeichert, wenn ein Raum auf einen anderen Modus wechselt.
- **Lampen einzeln**: Im Raum unter «Lampen einzeln» kann jede Lampe einer anderen Quelle folgen als der Raum
  (Globale Tageszeiten, Sonnensimulation oder eigene Tageszeiten) und pro Zeitabschnitt Ein oder Aus sein. So folgt
  z. B. eine Lampe den globalen Tageszeiten, bleibt in der Nacht aber aus. Nachlauf und Aufwärmen bestimmt weiterhin
  die Quelle des Raums. Lampen mit anderer Quelle werden etwa einmal pro Minute nachgeführt. Für Lampen mit eigenen
  Tageszeiten stellt man Ein/Aus in der Szene des Raums ein.
- **Eigene Helligkeit und Farbe pro Zeitabschnitt**: Bei jeder Lampe lässt sich pro Zeitabschnitt «Eigene Helligkeit
  und Farbe» aktivieren. Der Zeitplan der Quelle bleibt, nur Helligkeit, Farbe oder «Helligkeit nicht verändern» dieser
  Lampe werden für den Abschnitt überschrieben.
- **Übersichtliche Raumseite (0.8.0)**: Die Raumeinstellungen sind in einklappbare Gruppen gegliedert (Lampen & Zeit,
  Auslöser, Helligkeit, Nachlauf & Schutz, Beziehungen, Protokoll). Der Schalter «Einfach/Erweitert» blendet
  Spezialfunktionen wie Halten, Taster und Komfort aus oder ein.
- **Vorschau nach Tageszeit**: Ein Zeitregler zeigt pro Lampe, welche Helligkeit und Farbe zu einer gewählten Uhrzeit
  gelten würden, auch für noch nicht gespeicherte Änderungen (ohne Tageslicht-Ausgleich).
- **Sonnensimulation**: In den globalen Einstellungen gibt es einen gemeinsamen Verlauf aus Stufen, die auf
  Sonnenaufgang, Sonnenuntergang oder eine feste Uhrzeit bezogen sind (Name, Beginn, Nachlauf, Aufwärm-Helligkeit,
  Helligkeit und Farbtemperatur oder Farbe). Zwischen zwei Stufen gleiten Helligkeit und Farbe von der einen zur
  nächsten; die Standardstufen reichen von einem roten Morgenrot (10 %) über weisses Tageslicht bis zu einem
  gleichbleibenden Nachtlicht (5 %). Pro Raum wählt man unter «Beleuchtung» zwischen «Eigene Tageszeiten» und
  «Sonnensimulation». Die eigenen Tageszeiten bleiben im Hintergrund gespeichert. Raumbeziehungen mit Tageszeit-Auswahl
  beziehen sich im Sonnenmodus auf die Stufen. Brennende Lichter werden etwa einmal pro Minute nachgeführt. Pro Stufe legt man ausserdem fest, ob Lampen, die nur ein- und ausgeschaltet werden können, an oder aus sind; dimmbare Lampen folgen immer dem Verlauf.
- **Nur ein/aus**: Bei jedem Licht einer Szene lässt sich «Helligkeit nicht verändern» wählen; zusammen mit «Aktuelle
  Farbe beibehalten» schaltet RoomFlow Light das Licht nur ein und aus. Die Schaltfläche «Nur ein/aus» setzt das für alle
  Lichter der Tageszeit. Das Licht stellt seine zuletzt eingestellte Helligkeit selbst wieder her, was von der Lampe
  abhängt. Nach einer Vorwarnung merkt sich die Integration die Helligkeit vor dem Dimmen und stellt sie wieder her.
- **Hilfe und Prüfung**: Das ⓘ an Feldern erklärt Sperrzeit, Aufwärmen, Folgen und die neuen Optionen. Vor dem Speichern
  prüft der Editor die Konfiguration; Fehler müssen behoben werden, Hinweise kann man mit «Trotzdem speichern» übergehen.

## Entitäten in Home Assistant

- Schalter **Automatik aktiv** (global) und pro Raum **Automatik** (Pause nur für diesen Raum).
- Pro Raum ein **Status-Sensor** mit den Werten `idle`, `warmup`, `active`, `hold` und den Attributen `daytime`, `motion`
  und `locked_after_manual_off`.
- Pro Raum und Tageszeit eine **Szene**.

Alle erscheinen unter dem Gerät «RoomFlow Light <Raum>» und folgen Änderungen im Editor automatisch.

## Bekannte Grenzen

- Wochentage sind nicht umgesetzt; Tageszeiten gelten an allen Tagen.
- Die manuelle Erkennung kennt nur Helligkeit; ein Licht, das am Schalter von Hand eingeschaltet wurde, wird vom Tageslicht-Ausgleich nicht angefasst.
- Die Richtungserkennung beruht auf der Sensor-Auswahl pro Beziehung, nicht auf der zeitlichen Reihenfolge von Sensoren.
- Der Teil der Integration, der mit Home Assistant spricht (Registries, Panel, Entitäten), wurde ohne eine laufende
  Home-Assistant-Instanz entwickelt und nur gegen Attrappen getestet. Fehler dort sind möglich; Logs unter
  `custom_components.roomflow_light` helfen bei der Suche.

## Tests

```
pip install pytest
pytest
node --test tests/js/model.test.mjs
```

Die Python-Tests decken Konfiguration, Engine und die Umsetzung der Szenen in Service-Aufrufe ab, die JavaScript-Tests
die reinen Hilfsfunktionen des Editors (Layout, Zeitleiste, Kopieren, Import). Beide benötigen kein Home Assistant.
