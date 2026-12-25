# MCP server & tools

Formularly exposes its computational and translation capabilities through a **Model Context Protocol** server speaking JSON-RPC 2.0 over stdio and HTTP. The server is part of the native application: the `formularly` binary embeds the JavaScript maths engine through QuickJS and the Rust data tables, so every tool runs offline inside the application with no Python, no optional packages and no network access.

## Running

```bash
formularly mcp --stdio                      # stdio (newline or Content-Length framing)
formularly mcp --http --host 127.0.0.1 --port 8765
formularly mcp --list-tools                 # print the 43 tool definitions as JSON
formularly mcp --call calculate '{"expression":"1/3 + 1/6"}'
formularly mcp --version
```

`formularly serve --mcp-port 8765` serves the same MCP HTTP endpoint alongside the app and its API; `formularly mcp --stdio` is the standalone transport used by MCP clients. The embedded MCP server is also available as the `formularly-mcp` binary of the workspace.

HTTP endpoints: `POST /mcp` (also `/`, `/rpc`), `GET /health`, `GET /tools`. The server supports JSON-RPC batches and notifications (HTTP 202), error codes `-32700` (parse error), `-32600` (invalid request), `-32601` (method not found), `-32602` (invalid params) and `-32603` (internal error), and protocol versions `2025-06-18` (default), `2025-03-26`, `2024-11-05` and `2024-10-07`. `initialize` echoes the requested version when it is supported and otherwise answers with the default.

Supported methods: `initialize`, `notifications/initialized`, `ping`, `tools/list`, `tools/call`, `resources/list`, `resources/read`, `prompts/list`, `prompts/get`, and `notifications/cancelled`.

The app's own API wraps the same handlers: `POST /api/tools/call` with `{"name": "...", "arguments": {...}}` returns `{"ok": true, "result": {...}}`; `GET /api/tools/list` (also `/api/tools`) lists the schemas. Tool names may carry a `math:` prefix (`math:calculate`); the prefix is stripped before dispatch.

## MCP client config

```json
{
  "mcpServers": {
    "formularly": {
      "command": "formularly",
      "args": ["mcp", "--stdio"]
    }
  }
}
```

On Windows use the full path to `formularly.exe` or the installed `formularly.cmd` shim if `formularly` is not on `PATH`.

## Tool catalogue (43)

Every tool takes a JSON object of arguments and returns plain JSON inside the MCP envelope described below. `tools/list` returns the schemas with `inputSchema.type = "object"`, property types/descriptions and a `required` list.

### Algebra, calculus and matrices (12)

| Tool | Inputs (common) | Returns |
|---|---|---|
| `solve_equation` | `equation` (or `latex`), `variable?`, `equations?` | `solutions` (strings), `solutions_latex`, `result_latex`, `steps`, `verified`, `summary`; systems return a list of solution objects. Linear and quadratic equations include the full step derivation; higher-degree polynomial, rational, radical and transcendental equations are solved symbolically where closed forms exist, with numeric fallback otherwise. |
| `simplify_expression` | `expression` (or `latex`) | `result`, `result_latex`, `steps`, `summary`. |
| `expand_expression` | `expression` (or `latex`) | expanded `result`, `result_latex`, `steps`. |
| `factor_expression` | `expression` (or `latex`) | factored `result`, `result_latex`, `steps`; polynomials over the rationals, common factors, special products. |
| `differentiate` | `expression` (or `latex`), `variable?`, `order?` | rule-by-rule `steps`, `derivative`, `derivative_latex`, verification. |
| `integrate` | `expression` (or `latex`), `variable?`, `lower?`, `upper?` | `antiderivative_latex`/`result_latex`, `result`, `numeric`, `converges`, `steps`, `verified`; linearity, table, substitution, partial fractions, trigonometric forms, integration by parts, improper integrals and divergence detection. |
| `limit` | `expression` (or `latex`), `variable?`, `point?`, `direction?` (`left`/`right`/`both`) | `limit`, `limit_latex`, `direction`, `exists`, `steps`; finite points, `∞`/`-∞` and one-sided limits, with series-based handling of indeterminate forms. |
| `series` | `expression` (or `latex`), `variable?`, `point?`, `order?` | `series`, `series_latex`, `terms` (coefficients), `order`, `point`, `radius`, `steps`; Taylor and Laurent expansions around a point. |
| `check_equation` | `equation` (or `latex`) | `is_true`, `verdict`, `difference_latex`, `explanation`; symbolic identity check plus deterministic numeric probes. |
| `suggest_next_step` | `equation` (or `latex`), `variable?` | `next_step`, `suggestions` (titles, LaTeX, details), `steps`. |
| `matrix_operations` | `operation`, `matrix`/`a`, `b?`, `exponent?` | Exact results + LaTeX + steps for `determinant`, `inverse`, `transpose`, `rank`, `rref`, `eigenvalues`, `eigenvectors`, `multiply`, `add`, `subtract`, `trace`, `adjugate`, `solve`, `nullspace`, `charpoly`, `power`. |
| `convert_units` | `query` or `value` + `from_unit` + `to_unit` | `result`, `formatted`, `dimensions`, `dimension_label`, `steps`; SI and imperial units, compound units, binary prefixes and affine temperatures. |

### Conversion, language, input and rendering (12)

| Tool | Inputs (common) | Returns |
|---|---|---|
| `latex_to_equation` | `latex`, `output_format?` (`all`/`ast`/`latex`/`mathml`/`openmath_json`/`openmath_xml`), `display?` | `ast`, canonical `latex`, `mathml`, OpenMath, warnings. |
| `equation_to_latex` | `equation` (AST/MathML/OpenMath/LaTeX) or `ast`/`latex`, `input_format?`, `wrap?` | canonical `latex`, warnings/errors. |
| `natural_language_to_equation` | `text` | `latex`, `pattern`, `normalized`; spoken and typed phrases (word numbers, fractions, powers, roots, integrals, derivatives, functions). |
| `equation_to_natural_language` | `latex`/`equation`/`ast` | `natural_language`, `description`, `spoken`. |
| `handwriting_to_equation` | `strokes` (list of point lists), `image_base64`, `image_data_url`, `svg`, `latex` | `latex`, `confidence`, `candidates`, `ast`, `provider`; offline recognizer for clean glyphs and common multi-stroke forms. |
| `ocr_equation` | `image_base64`, `image_data_url`, `svg` | `latex`, `confidence`, `candidates`, `lines`, `preprocessing`; offline pipeline with lighting, skew and noise handling. |
| `search_symbols` | `query`, `limit?` | Matching symbols with name, LaTeX command, code point, category and tags from the bundled symbol table. |
| `validate_equation` | `latex` | `valid`, `errors`, `warnings`, `ast_stats`. |
| `normalize_equation` | `latex` | Canonical `latex`, `ast`, `changed`. |
| `convert_equation_format` | `latex`, `output_format` | The converted text/JSON for any of the 43 translator formats. |
| `render_equation` | `latex` or `ast`, `color?`, `font_size?` | Glyph-outline SVG plus measurements; content blocks carry the SVG. |
| `list_handwriting_providers` | — | The available recognisers (offline engine always; external providers only when configured). |

### Chemistry and graphing (2)

| Tool | Inputs (common) | Returns |
|---|---|---|
| `balance_chemical_equation` | `equation` (or `input`) | `equation`, `latex`, `coefficients`, `matrix`, `elements`, `charged`, `verified`, `steps` (RREF nullspace including the charge row). |
| `graph_equation` | `equation` (string/list/object), `equation_type?`, `xmin?`, `xmax?`, `ymin?`, `ymax?`, `format?`, `width?`, `height?`, `theme?` | MCP content blocks: JSON summary, SVG resource (`eqgraph://graph/<hash>.svg`), optional PNG image; `structuredContent` metadata including roots, extrema, intersections, asymptotes and integral. |

### Calculator & chemistry tools (17)

These tools implement the scientific calculator's and chemistry workspace's service surface. They are deterministic, offline and return plain JSON. Chemistry tools validate formulas and return structured errors instead of guessing.

| Tool | Inputs (common) | Returns |
|---|---|---|
| `calculate` | `expression` (or `expressions[]`), `angle_mode?` (`rad`/`deg`/`grad`), `complex_mode?`, `precision?` (1–50 significant digits), `number_format?` (`auto`/`scientific`/`engineering`), `variables?`, `ans?`, `seed?` | `result`, `exact`, `decimal`, `result_latex`, `decimal_latex`, `numeric`, `is_exact`, `complex`, `angle_mode`, `steps`, `summary`. Exact rational arithmetic (`0.1 + 0.2` → `0.3`, `1/3 + 1/6` → `1/2`, decimal `0.5`); powers/roots, factorials, `nCr`/`nPr`, `gcd`/`lcm`/`mod`, trig/inverse/hyperbolic, logs (`log(x)` base 10, `log(x, b)`, `ln`), complex numbers (`(1+2i)(3−i)` → `5+5i`, `√(−4)` → `2i`), base literals (`0xFF` → `255`), statistics (`mean`, `median`, `mode`, `stdev`, `stdevp`, `variance`, `varp`), distributions (`normalpdf`, `normalcdf`, `binompdf`, `binomcdf`, `poissonpdf`, `poissoncdf`), `rand`/`randint`. |
| `base_convert` | `value`, `from_base?`, `to_base?` | `result`, `prefixed`, `binary`, `octal`, `decimal`, `hexadecimal`. |
| `physical_constants` | `query?` | Matching CODATA 2018 / SI constants with `symbol`, `value`, `unit`, `exact`. |
| `molar_mass` | `formula` or `formulas[]` | `molar_mass`, `formatted` (e.g. `18.015 g/mol`), `elements`, `charge`, `percent_composition`, `percent_composition_display`, `element_breakdown`. Handles hydrates (`CuSO4·5H2O`), parentheses, brackets and charges. |
| `percent_composition` | `formula` | Per-element mass percentages sorted by abundance (`H2O` → H 11.19 %, O 88.81 %). |
| `empirical_formula` | `composition` (object, list or text), `molar_mass?`, `masses?` | `empirical_formula` (`40.0 % C, 6.7 % H, 53.3 % O` → `CH2O`), `ratios`, `mole_ratios`, optional `molecular_formula`. |
| `predict_products` | `reactants`/`equation`, `conditions?` | `reaction_type`, `predicted`, `no_reaction`/`cannot_predict`, `products[]` (coefficient, formula, display, state, name), `equation` (balanced, `(s)` on new precipitates), `equation_with_states`, `latex`, `net_ionic`, `certainty`, `explanation`, `rules`, `verified`. Covers combustion (hydrocarbons, alcohols, elements), synthesis, decomposition (carbonates, hydrogen carbonates, chlorates, peroxides, hydroxides, oxides), single replacement with the activity series (including “no reaction”), double replacement with solubility rules (precipitation, gas formation, neutralisation), common redox systems (permanganate, dichromate, halogens, disproportionation, metals with acids) and common coordination-complex formation. Reactions outside the rules return `predicted: false, cannot_predict: true` with a reason — products are never invented. |
| `stoichiometry` | `equation`, `given` (object or list) or `species` + amount, `target?`, `actual_yield_g?`, `temperature_k?`, `pressure_atm?` | Balanced equation, per-species moles/grams, `limiting_reagent`, `excess`, `target` (moles, grams, particles, gas volume), `theoretical_yield_g`, `percent_yield`, `answer`, `steps`. Converts grams ↔ moles ↔ particles ↔ litres of gas. |
| `ph` | `substance`/`formula`, `concentration_m`, `ka`/`kb`/`pka`/`pkb?`, `type?`, buffer fields (`acid_concentration_m`, `base_concentration_m`, `ratio`), or `ph` | `ph`, `ph_display`, `poh`, `hydrogen_ion_concentration`, `hydroxide_ion_concentration`, `percent_dissociation`, `method`, `approximation_ph`/`approximation_valid` (weak acids/bases use the exact quadratic; the √(Ka·C) value is reported separately and labelled), `warnings`, `steps`. Buffers use Henderson–Hasselbalch. |
| `gas_law` | `pressure`/`volume`/`moles`/`temperature`, `*_unit`, `solve_for?`; or `p1`/`v1`/`t1`/`p2`/`v2`/`t2`; or `total_pressure` + `mole_fractions`; or `density`/`molar_mass` + T, P | `value`, `unit`, `formatted` (`22.4 L` for 1 mol at 273.15 K and 1 atm), canonical `pressure_atm`/`volume_l`/`moles`/`temperature_k`, `steps`. Accepts atm/Pa/kPa/MPa/bar/mmHg/torr/psi, L/mL/cm³/m³, K/°C/°F. |
| `oxidation_states` | `formula`/`species`, `element?`; or `equation` for redox analysis | `oxidation_states` (e.g. `KMnO4` → K +1, Mn +7, O −2), `oxidation_states_display`, `oxidation_state`/`value` when `element` is given, `notes`, `sum_check`; reaction mode adds `changes`, `oxidized`, `reduced`, `is_redox` and per-species states. Handles peroxides, hydrides, `OF2`, oxoanions and mixed-valence averages. |
| `solution` | `mode?` (`dilution`, `molarity`, `molality`, `mass_percent`, `ppm`), `c1`/`v1`/`c2`/`v2`, `mass_g`, `molar_mass`, `moles`, `volume`, `solvent_mass_kg`, `solute_mass_g`, `solution_mass_g` | Solved value with units (`dilute 50 mL of 2.0 M to 0.50 M` → `200 mL`), `formatted`, `steps`. |
| `net_ionic_equation` | `equation` | `molecular`, `complete_ionic`, `net_ionic` (`Ag⁺ + Cl⁻ → AgCl(s)`), `net_ionic_ascii`, `net_ionic_latex`, `spectator_ions`, `no_net_reaction`. |
| `electrochemistry` | `cell` (`Zn \| Zn²⁺ ‖ Cu²⁺ \| Cu`), or `anode`/`cathode`, or `half_reaction`; Nernst `concentrations`/`q` + `temperature_k?`; Faraday `current_a`/`time_s`/`charge_c` + `electrons`/`molar_mass` | `e0_cell` (`1.10 V` for Zn/Cu), `e_cell` with Nernst, `electrons`, `delta_g_kj_per_mol`, `spontaneous`, `steps`; Faraday returns `charge_c`, `moles_electrons`, `moles_substance`, optional `mass_g`. |
| `element_info` | `query` (symbol, name or atomic number) or `all: true` | `symbol`, `name`, `atomic_number`, `atomic_weight`, `group`, `period`, `block`, `electron_configuration`, `electronegativity`, `oxidation_states`, `phase_at_stp`, `radioactive`. |
| `thermochemistry` | `equation` (+ `formation_enthalpies?`); or `delta_h`/`delta_s`/`delta_g` + `temperature_k`; or `mass_g`/`specific_heat`/`delta_t` | `delta_h_kj_per_mol`, `exothermic`; `delta_g_kj_per_mol`, `equilibrium_constant`; or `heat_j`/`heat_kj` from q = mcΔT. |
| `equilibrium` | `equation` (+ `concentrations?`, `kc?`/`kp?`); or `kc`/`kp` with `delta_n` and `temperature_k`; or `initial`/`equilibria` for coupled systems | `k_expression`, `k_expression_latex`, `reaction_quotient`, `direction` (forward/reverse/at equilibrium), or `kp`/`kc` via Kp = Kc(RT)^Δn; coupled systems return the solved composition. |

### Worked examples

```json
{"jsonrpc":"2.0","id":1,"method":"tools/call","params":{"name":"calculate","arguments":{"expression":"sin(30)","angle_mode":"deg"}}}
{"jsonrpc":"2.0","id":2,"method":"tools/call","params":{"name":"molar_mass","arguments":{"formula":"H2O"}}}
{"jsonrpc":"2.0","id":3,"method":"tools/call","params":{"name":"predict_products","arguments":{"reactants":"CH4 + O2"}}}
{"jsonrpc":"2.0","id":4,"method":"tools/call","params":{"name":"predict_products","arguments":{"reactants":"AgNO3 + NaCl"}}}
{"jsonrpc":"2.0","id":5,"method":"tools/call","params":{"name":"stoichiometry","arguments":{"equation":"2H2 + O2 -> 2H2O","given":[{"species":"H2","grams":10.0},{"species":"O2","grams":32.0}],"target":"H2O"}}}
{"jsonrpc":"2.0","id":6,"method":"tools/call","params":{"name":"ph","arguments":{"substance":"CH3COOH","concentration_m":0.10,"ka":1.8e-5}}}
{"jsonrpc":"2.0","id":7,"method":"tools/call","params":{"name":"gas_law","arguments":{"moles":1.0,"temperature":273.15,"pressure":1.0,"solve_for":"V"}}}
{"jsonrpc":"2.0","id":8,"method":"tools/call","params":{"name":"oxidation_states","arguments":{"formula":"KMnO4","element":"Mn"}}}
```

Expected highlights:

- `sin(30)` in degrees: exact `1/2`, decimal `0.5`.
- `H2O`: `18.015 g/mol`, H 11.19 %, O 88.81 %.
- `CH4 + O2`: `CH4 + 2O2 → CO2 + 2H2O`, combustion.
- `AgNO3 + NaCl`: `AgNO3 + NaCl → AgCl(s) + NaNO3`, net ionic `Ag⁺ + Cl⁻ → AgCl(s)`.
- `10.0 g H2 + 32.0 g O2`: limiting reagent O2, theoretical yield 36.0 g H2O.
- `0.10 M CH3COOH, Ka = 1.8×10⁻⁵`: pH 2.88 (exact quadratic); approximation 2.87 reported separately.
- `1.00 mol at 273.15 K, 1 atm`: 22.4 L.
- Mn in KMnO4: +7.

## MCP response envelope

`tools/call` returns `{content:[{type:"text", text:<JSON summary>}, ...blocks], structuredContent:<full result>, isError:<bool>}`. `graph_equation` adds an embedded `resource` block for SVG and an `image` block for PNG. Tool failures return `isError: true` with `error: {code, message}` inside `structuredContent`; protocol/validation failures return JSON-RPC errors.

## Error contract

Every tool result has `ok: true` on success. Failures use a stable envelope (both through `formularly mcp --call`/`/api/tools/call` and MCP `isError`):

```json
{"ok": false, "tool": "molar_mass", "error": {"code": "unknown_element", "message": "Unknown element symbol(s): X"}, "error_message": "Unknown element symbol(s): X"}
```

`/api/tools/call` additionally mirrors the message in its top-level `error` field. Error codes:

| Code | Meaning |
|---|---|
| `invalid_arguments` | Missing or malformed argument (wrong type, empty formula, bad base, missing target, …). |
| `parse_error` | Calculator expression or equation could not be parsed. |
| `unknown_function` | Calculator expression called an unknown function name. |
| `division_by_zero` | Division/modulo by zero. |
| `complex_result` | Complex result with `complex_mode: false`. |
| `math_error` | Undefined or non-finite arithmetic result. |
| `formula_error` | Unbalanced brackets or unparseable chemical formula. |
| `unknown_element` | Element symbol not in the periodic table. |
| `balance_error` | Reaction could not be balanced or failed conservation check. |
| `missing_variable` / `missing_data` / `missing_products` | A required variable, physical constant, Ka/Kb, formation enthalpy or reaction product list was not supplied. |
| `species_not_in_equation` | Stoichiometry species/target is absent from the reaction. |
| `not_found` | Unknown element or half-cell potential. |
| `input_too_long` / `result_too_large` | Safety limits on input length or integer size. |
| `unknown_tool` | Tool name is not registered. |
| `internal_error` | Unexpected failure, with the underlying message for diagnosis. |

## Offline behaviour & security

- Every tool runs in-process in the embedded engine and Rust code; nothing contacts the network and no optional dependency can be missing.
- No `eval`/`new Function`; expression parsing is hand-written.
- Text input cap 12,000 characters; HTTP bodies are bounded; solve/integrate/limit/series run with step and recursion limits and report `no_closed_form` or a timeout-style diagnostic instead of hanging.
- `search_symbols` reads the bundled symbol table only; document export uses the fixed blank templates of `formularly-ooxml`.
- Console output from `--list-tools`/`--call` uses UTF-8 with an ASCII-escape fallback when the terminal encoding cannot represent Unicode, so chemistry arrows and superscripts never crash a Windows console.
