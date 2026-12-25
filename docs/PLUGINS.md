# Plugin system

Plugins extend Formularly at runtime through `window.EquationEditor.registerPlugin(plugin)` or by loading a plugin URL from the **Plugins** dialog (sparkle icon in the top bar). A plugin can add templates, symbols (`registerSymbol`), translators through the public API, and input methods or render styles via its `install` hook.

## Trust and isolation

Formularly treats plugins in two groups:

- **Bundled plugins** (for example `./plugins/physics-pack.js`) are part of the application and run in the page like the rest of the application code. They are registered with `window.EquationEditor.registerPlugin(plugin)`.
- **Plugins loaded by URL** are fetched by the plugin host and executed in an isolated sandbox. The sandbox is a dedicated Web Worker created from a `blob:` URL; when workers are unavailable it falls back to a sandboxed `<iframe sandbox="allow-scripts">` with an opaque origin. In both cases the plugin cannot reach the editor DOM, `window` properties of the page, cookies, `localStorage`, `sessionStorage` or `IndexedDB`.

The host applies the following rules to URL plugins:

1. **URL policy.** Only `https:` URLs ending in `.js`, `.mjs` or `.json` are accepted; plain `http:` is limited to `localhost`/`127.0.0.1`, credentials in URLs are rejected, and redirects are re-checked against the policy. A deployment can restrict remote origins further with the `allowedOrigins` policy option (a non-empty list allows only those origins plus the page origin).
2. **Size and time limits.** Plugin source is limited to 256 KiB and must finish loading, approval and installation within 6 seconds. The isolate is terminated when loading finishes, fails or times out.
3. **Permission manifest.** Every API call from the sandbox goes through a permission check on the host. Permissions must be declared in `manifest.permissions`; missing permissions fall back to the least-privilege defaults `templates`, `symbols` and `notifications`. Unknown permission names are rejected, and each plugin is shown with its requested permissions for approval before its `install` hook runs.
4. **Source checks.** Imports in plugin modules must resolve to the plugin's own origin; cross-origin imports are rejected. Dynamic `import()` must use a literal URL. `importScripts`, `XMLHttpRequest`, `WebSocket`, `EventSource`, `RTCPeerConnection`, `SharedWorker`, `Worker`, `indexedDB` and `sendBeacon` are unavailable inside the sandbox. `fetch` requires the `network` permission and is restricted at runtime to the origins listed in `manifest.allowedOrigins`.
5. **Data-only plugins.** A `.json` plugin containing `{ "manifest": ..., "templates": [...], "symbols": [...] }` never executes code and is registered after validation and approval.

The sandbox prevents plugin code from reading or changing page state outside the permissions it was granted. It is not a process-level security boundary: install plugins only from sources you trust with the permissions you approve, and remember that a plugin approved for `document:write` can edit the current equation.

## Plugin shape

```js
export default {
  manifest: {
    id: 'my-pack',
    name: 'My Pack',
    version: '0.4.1.0',
    description: 'Adds custom equations and symbols.',
    author: 'You'
  },
  install(api) {
    // api.doc, api.latex, api.insertLatex(src), api.insertTemplate(spec),
    // api.registerTemplate(spec), api.registerSymbol(sym), api.translate(fmt, doc),
    // api.render(doc), api.toast(message)
  },
  templates: [
    {
      id: 'my-equation',
      name: 'My Equation',
      category: 'plugins',
      categoryName: 'My Pack',
      latex: 'a^2 + b^2 = c^2'
    }
  ],
  symbols: [
    { char: '★', name: 'BLACK STAR', codePoint: 'U+2605', block: 'Miscellaneous Symbols',
      category: 'So', latex: ['\\bigstar'], tags: ['plugins'], description: 'Custom star symbol' }
  ]
};
```

Template entries with `plugin: true`/`latex` are parsed with the core LaTeX parser and inserted at the cursor; entries that carry a builder (`build()`) are evaluated inside the sandbox once and converted to plain AST data. Standard template definitions (`template`, `props`, `slots`) use `createTemplateFromSpec` as before.

## Permissions

| Permission | Allows |
|---|---|
| `templates` | Add templates to the template palette |
| `symbols` | Add symbols to the symbol palette |
| `notifications` | Show status notifications |
| `document:read` | Read the current equation (`api.doc`, `api.latex`, `getDoc()`, `getLatex()`) |
| `document:write` | Insert into the current equation (`insertLatex`, `insertTemplate`) |
| `render` | Render and translate equations (`render`, `translate`) |
| `storage` | Private key/value storage namespaced per plugin, limited to 64 KiB |
| `network` | `fetch` from origins listed in `manifest.allowedOrigins` |

```json
{
  "manifest": {
    "id": "weather-symbols",
    "name": "Weather Symbols",
    "version": "1.0.0",
    "permissions": ["templates", "symbols"],
    "allowedOrigins": []
  },
  "templates": [
    { "id": "weather-cloud", "name": "Cloud", "latex": "\\mathrm{H_2O}" }
  ],
  "symbols": []
}
```

`manifest.allowedOrigins` entries must be `https://` origins (or `http://localhost`) and are required when `network` is listed.

## Loading plugins

Open **Plugins** (sparkle icon in the top bar), enter a relative/absolute URL or `.js`/`.json` file path, and click **Load plugin**. Bundled example:

```text
./plugins/physics-pack.js
```

The dialog lists loaded plugins with their source kind, version, description and permissions. A URL plugin opens a permission summary first; approving it runs the isolated installation, adds its templates and symbols, and records its id in `localStorage` (`eqe.plugins`). Programmatic loading is available through `window.EquationEditor.loadPlugin(url)` (returns a promise for the registered plugin record).

Bundled plugins register automatically while the application starts and stay quiet. The `Plugin loaded: <name>` notice appears once per page session when the user loads a plugin, through the **Plugins** dialog, `loadPlugin(url)` or an explicit `registerPlugin(plugin)` call.

## Built-in plugin API

The in-page API used by bundled plugins (and exposed as a compatibility layer for sandboxed plugins):

```js
window.EquationEditor.api.getDoc()             // current AST
window.EquationEditor.api.latex                // current LaTeX
window.EquationEditor.api.insertLatex('\\pi r^2')
window.EquationEditor.api.insertTemplate({ ... })
window.EquationEditor.api.registerTemplate(template)
window.EquationEditor.api.registerSymbol(symbol)
window.EquationEditor.api.translate('mathml', doc)
window.EquationEditor.api.render(doc)          // SVG string
```

Inside the sandbox every method returns a Promise (calls cross the isolate boundary), `api.doc`/`api.latex` return the snapshot captured when the plugin was approved, and `api.storage` provides asynchronous `getItem`, `setItem`, `removeItem`, `keys` and `clear` methods. Permission failures reject with an error whose `code` is `E_PERMISSION`.

## Notes

- Third-party templates appear under their `categoryName` tab in the template palette.
- Loaded plugin records are available from `window.EquationEditor.plugins`; records from URL plugins have `sandboxed: true` and list their `permissions` and any load `warnings`.
- Python-side extras (MCP tools, document exporters) are added by extending `equation_editor.tools.HANDLERS`/`TOOLS`; the MCP server automatically lists them.
