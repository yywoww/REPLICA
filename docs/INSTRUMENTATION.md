# Instrumentation Map

REPLICA constructs interactions from Input events followed by a business-level Action.

The shared SDK represents only Input events, business-level Action events, and non-feature metadata.

The public adapter excerpts retain edit lengths and nonlexical key classes, but do not emit entered text or character-level key values.

| Application | Input collection | Action collection | Catalog |
|---|---|---|---|
| Element | `instrumentation/element/preload.cts` and `telemetry-main.ts` | renderer recognition and IPC forwarding | `instrumentation/element/action-catalog.json` |
| OpenIM | `instrumentation/openim/electron/preload/index.ts` and `renderer/telemetry.ts` | messaging and conversation operation boundaries | `instrumentation/openim/action-catalog.json` |
| Litemall | `instrumentation/litemall/preload.js` | commerce operation boundaries | `instrumentation/litemall/action-catalog.json` |
| Store-POS | `instrumentation/store-pos/preload.cjs` and `telemetry.cjs` | POS operation boundaries | `instrumentation/store-pos/action-catalog.json` |
| Tokodon | `instrumentation/tokodon/TelemetryFilter.cpp` | Qt events and application signals | `instrumentation/tokodon/action-catalog.json` |

The files are excerpts from adapters applied to the corresponding open-source applications. Build products and full upstream source trees are not redistributed here. Paths in the adapter code are resolved relative to the repository or supplied through environment variables.

The public sample applies an additional privacy projection: text values are removed, keys are converted to non-lexical classes, target identifiers are converted to generic categories, pointer positions are normalized to the application view, and time is expressed relative to the interaction origin.
