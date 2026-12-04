# fiestaboard-plugin--library-manager

[Deutsch](README.de.md)

A library for [FiestaBoard](https://fiestaboard.app): shared **lists** (quotes, facts, sayings …) and **mappings** (long name → short name) for pages, scripts and other plugins such as [Preset Manager](https://github.com/lukenukemmp3/fiestaboard-plugin--preset-manager). Lists and mappings can import remote TXT files that are kept up to date automatically.

## Install

In FiestaBoard, install a plugin from a git URL:

```
https://github.com/lukenukemmp3/fiestaboard-plugin--library-manager
```

Leave the branch empty for the stable version, or use `beta` for the latest changes. Enable the plugin and add your lists and mappings in its settings.

## Lists

Each list has an **ID** (lowercase letters, digits, `-` and `_`), a **name** and its **entries**: one entry per line, `\n` inside an entry forces a paragraph break. Entries may contain placeholders `{1}`, `{2}` … which other plugins fill in. The IDs `random`, `random_list`, `count` and `sources` are reserved.

## Mappings

Each mapping has an **ID**, a **name** and its **entries**: one `key = value` per line.

```
Borussia Dortmund = BVB
FC Schalke 04 = Schalke 04
```

Keys match case-insensitively and ignore surplus spaces. A key may appear only once per mapping.

## Linked files

A line that contains only a link imports a TXT file in the same format – one entry per line for lists, `key = value` for mappings. Local lines and links can be combined, and a block can hold several links:

```
https://raw.githubusercontent.com/<user>/<repo>/main/bundesliga.txt
FC St. Pauli = St. Pauli
```

- Linked files are loaded right after saving and then every *n* hours (setting **Refresh linked files every … hours**, default 24).
- If a file cannot be loaded, the last good copy is kept and the download is retried hourly.
- Mappings: local lines win over linked files; between linked files, the first link wins.
- Lists: local and linked entries are merged, duplicates are dropped.
- In linked files, lines starting with `#` are comments.
- Only `http`/`https`, at most 1 MB per file. Content is read as text, nothing is executed.
- To keep a link as a plain list entry, put `\` in front of it: `\https://example.org`.

The state of every linked file (entries, last update, error) is reported under `data.sources` of `GET /v1/plugins/library_manager/data`.

## Template variables

| Variable | Content |
|---|---|
| `{{library_manager.random}}` | Random entry from all lists |
| `{{library_manager.random_list}}` | ID of the list that entry came from |
| `{{library_manager.count}}` | Number of entries across all lists |
| `{{library_manager.<id>}}` | Random entry from list `<id>` |

With **New random entry on every request** turned off, the random entries stay the same for the refresh interval. Scripts get the same values from `GET /v1/plugins/library_manager/data`.

## Other plugins

Whenever the settings are saved or a linked file changes, the plugin writes:

- `<data>/library_manager/lists.json` – `{"version": 1, "updated": "…", "lists": [{"id", "name", "entries": ["…"]}]}`
- `<data>/library_manager/mappings.json` – `{"version": 1, "updated": "…", "mappings": [{"id", "name", "local", "entries": [["key", "value"]]}]}`

Mapping entries are already merged in order of precedence.

## Language

**Language of messages** switches validation and error messages between English and German. The settings form itself is English.

## License

MIT
