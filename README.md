# fiestaboard-plugin--library-manager

A library for [FiestaBoard](https://fiestaboard.app). Manages text lists for use in pages, scripts and other plugins. Mappings are planned.

## Install

In FiestaBoard, install a plugin from a git URL:

```
https://github.com/lukenukemmp3/fiestaboard-plugin--library-manager
```

Enable the plugin and add your lists in its settings.

## Lists

Each list has an **ID** (lowercase letters, digits, `-` and `_`), a **name** and its **entries**: one entry per line, `\n` inside an entry forces a paragraph break. The IDs `random`, `random_list` and `count` are reserved.

Entries may contain placeholders `{1}`, `{2}` … which other plugins (e.g. Preset Manager) fill in.

### Template variables

| Variable | Content |
|---|---|
| `{{library_manager.random}}` | Random entry from all lists |
| `{{library_manager.random_list}}` | ID of the list that entry came from |
| `{{library_manager.count}}` | Number of entries across all lists |
| `{{library_manager.<id>}}` | Random entry from list `<id>` |

With **New random entry on every request** turned off, the random entries stay the same for the refresh interval.

### Scripts

```
GET /v1/plugins/library_manager/data
```

returns the same values under `data`.

### Other plugins

The plugin writes its lists to `<data>/library_manager/lists.json` whenever the settings are saved:

```json
{"version": 1, "updated": "…", "lists": [{"id": "quotes", "name": "Quotes", "entries": ["…"]}]}
```

## License

MIT
