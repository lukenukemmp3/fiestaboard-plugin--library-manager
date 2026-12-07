# fiestaboard-plugin--library-manager

[English](README.md)

Eine Bibliothek für [FiestaBoard](https://fiestaboard.app): gemeinsame **Listen** (Zitate, Fakten, Sprüche …), **Mappings** (Langname → Kurzname) und **Pixelart** für Seiten, Skripte und andere Plugins wie den [Preset Manager](https://github.com/lukenukemmp3/fiestaboard-plugin--preset-manager). Alles davon kann externe TXT-Dateien einbinden, die automatisch aktuell gehalten werden – zum Beispiel aus [fiestaboard-library](https://github.com/lukenukemmp3/fiestaboard-library).

## Installation

In FiestaBoard ein Plugin per Git-URL installieren:

```
https://github.com/lukenukemmp3/fiestaboard-plugin--library-manager
```

Branch leer lassen für die stabile Version oder `beta` für den neuesten Stand. Plugin aktivieren und Listen und Mappings in den Einstellungen anlegen.

## Listen

Jede Liste hat eine **ID** (Kleinbuchstaben, Ziffern, `-` und `_`), einen **Namen** und **Einträge**: ein Eintrag pro Zeile, `\n` im Eintrag erzwingt einen Absatz. Einträge können Platzhalter `{1}`, `{2}` … enthalten, die andere Plugins füllen. Die IDs `random`, `random_list`, `count`, `pixelart_count`, `sources` und `catalog` sind reserviert.

## Mappings

Jedes Mapping hat eine **ID**, einen **Namen** und **Einträge**: eine Zeile `Schlüssel = Wert` pro Eintrag.

```
Borussia Dortmund = BVB
FC Schalke 04 = Schalke 04
```

Groß-/Kleinschreibung und überflüssige Leerzeichen im Schlüssel spielen keine Rolle. Jeder Schlüssel darf pro Mapping nur einmal vorkommen.

## Pixelart

Pixelart liegt in **Sammlungen**, eine pro Gerät. Jede Sammlung hat ein **Gerät** (Auswahl aus den Geräten deiner installierten Ausgabe-Plugins; derzeit Vestaboard Flagship und Vestaboard Note), einen optionalen **Namen** (sonst der Gerätename) und **Einträge**, eine Pixelart pro Zeile:

```
ID;Name;Kategorien;[[Codes…]]
```

- **ID**: Kleinbuchstaben, Ziffern, `-` und `_`
- **Kategorien**: kommagetrennt, z. B. `heart,love`
- **Codes**: Vestaboard-Character-Codes als JSON-Array in der Größe des Geräts der Sammlung – 6 × 22 für das Flagship, 3 × 15 für das Note.

```
ballons;Ballons;misc;[[0,0,0,0,63,63,63,63,0,…],[…],[…],[…],[…],[…]]
```

Den aktuellen Inhalt des Boards liefert `GET /v1/boards/<board>` unter `characters`. Der Preset Manager zeigt Pixelart per `{"art": "<id>"}` oder `{"art": "random", "category": "…"}` an.

Dieselbe ID darf es in mehreren Sammlungen geben, z. B. `heart` für Flagship und Note. Der Preset Manager zeigt dann die Variante, die zum Board passt. Pro Sammlung darf eine ID nur einmal vorkommen.

## Verlinkte Dateien

Eine Zeile, die nur aus einem Link besteht, bindet eine TXT-Datei im selben Format ein – ein Eintrag pro Zeile bei Listen, `Schlüssel = Wert` bei Mappings, `ID;Name;Kategorien;[[Codes…]]` bei Pixelart. Lokale Zeilen und Links lassen sich kombinieren, ein Block kann mehrere Links enthalten:

```
https://raw.githubusercontent.com/<user>/<repo>/main/bundesliga.txt
FC St. Pauli = St. Pauli
```

- Verlinkte Dateien werden direkt nach dem Speichern geladen und danach alle *n* Stunden (Einstellung **Refresh linked files every … hours**, Standard 24).
- Ist eine Datei nicht erreichbar, bleibt der letzte Stand erhalten; neuer Versuch stündlich.
- Mappings und Pixelart: Lokale Zeilen gehen vor (gleicher Schlüssel bzw. gleiche ID); bei mehreren Links gilt der erste. Ungültige Zeilen in verlinkten Dateien werden übersprungen und gezählt.
- Listen: Lokale und verlinkte Einträge werden zusammengeführt, doppelte fallen weg.
- In verlinkten Dateien sind Zeilen mit `#` am Anfang Kommentare.
- Nur `http`/`https`, höchstens 1 MB pro Datei. Der Inhalt wird als Text gelesen, nichts wird ausgeführt.
- Soll ein Link als normaler Listeneintrag erscheinen: `\` davorsetzen, z. B. `\https://example.org`.

Den Stand jeder verlinkten Datei (Einträge, letzte Aktualisierung, Fehler) zeigt `data.sources` in `GET /v1/plugins/library_manager/data`.

## Template-Variablen

| Variable | Inhalt |
|---|---|
| `{{library_manager.random}}` | Zufälliger Eintrag aus allen Listen |
| `{{library_manager.random_list}}` | ID der Liste dieses Eintrags |
| `{{library_manager.count}}` | Anzahl aller Listeneinträge |
| `{{library_manager.pixelart_count}}` | Anzahl der Pixelarts |
| `{{library_manager.<id>}}` | Zufälliger Eintrag aus Liste `<id>` |

Ist **New random entry on every request** aus, bleiben die Zufallseinträge für das Aktualisierungsintervall gleich. Skripte bekommen dieselben Werte über `GET /v1/plugins/library_manager/data`.

Die Antwort enthält außerdem `catalog` – den gesamten Bibliotheksinhalt für Apps außerhalb von FiestaBoard (z. B. die Homey-App): `{"lists": [{"id", "name", "entries"}], "mappings": [{"id", "name", "entries": [["Schlüssel", "Wert"]]}], "pixelart": [{"id", "name", "categories", "device", "collection"}]}` (Pixelart ohne Codes; Mapping-Schlüssel passen unabhängig von Groß-/Kleinschreibung und überzähligen Leerzeichen).

## Andere Plugins

Beim Speichern und wenn sich eine verlinkte Datei ändert, schreibt das Plugin:

- `<data>/library_manager/lists.json` – `{"version": 1, "updated": "…", "lists": [{"id", "name", "entries": ["…"]}]}`
- `<data>/library_manager/mappings.json` – `{"version": 1, "updated": "…", "mappings": [{"id", "name", "local", "entries": [["Schlüssel", "Wert"]]}]}`

- `<data>/library_manager/pixelart.json` – `{"version": 1, "updated": "…", "pixelart": [{"id", "name", "categories": ["…"], "device", "collection", "codes": [[…]]}]}`

Die Einträge sind dort bereits nach Vorrang zusammengeführt.

## Sprache

**Language of messages** stellt Prüf- und Fehlermeldungen auf Englisch oder Deutsch. Das Einstellungsformular selbst ist englisch.

## Lizenz

MIT
