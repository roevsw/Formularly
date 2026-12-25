# formularly-mcp

Model Context Protocol (MCP) server and tool runtime of the Formularly native
application. JSON-RPC 2.0 over stdio and HTTP, 43 tools, no external runtime.

## Running

```
formularly-mcp --stdio                 # newline or Content-Length framed JSON-RPC
formularly-mcp --http --host 127.0.0.1 --port 8765
formularly-mcp --list-tools
formularly-mcp --call calculate '{"expression":"1/3 + 1/6"}'
formularly-mcp --version
```

HTTP endpoints: `POST /mcp` (also `/` and `/rpc`), `GET /health`, `GET /tools`
(also `/api/tools`), `OPTIONS` preflight. JSON-RPC batches, notifications
(`202 Accepted`, empty body), CORS headers, error codes
`-32700/-32600/-32601/-32602/-32603/-32002`, and protocol versions
`2025-06-18` (default), `2025-03-26`, `2024-11-05`, `2024-10-07` are supported.
The request body cap is 2 MiB. Tool names may carry a `math:`, `tools:`,
`mcp:` or `equation_editor.` prefix.

## Integration

```toml
[dependencies]
formularly-mcp = { path = "../formularly-mcp" }
```

```rust
// CLI (`formularly mcp ...`)
std::process::exit(formularly_mcp::cli::run(&args, formularly_mcp::native_engine()));

// Mounting MCP HTTP inside a larger server
let server = std::sync::Arc::new(formularly_mcp::McpServer::new(formularly_mcp::native_engine()));
let response = formularly_mcp::http::handle_http_request(&server, method, target, body);
// response: status, content_type, body

// Attaching the JavaScript maths engine (formularly_core::MathEngine)
let engine = std::sync::Arc::new(my_math_engine);          // implements formularly_core::MathEngine
let chain = formularly_mcp::composite_with_math_engine(engine);
let server = formularly_mcp::McpServer::new(std::sync::Arc::new(chain));
```

The JavaScript bridge (`bridge::MathEngineTools`) owns `calculate`,
`render_equation`, `latex_to_equation`, `equation_to_latex`,
`convert_equation_format`, `validate_equation` and `normalize_equation`; every
other tool falls back to the native Rust engine. A custom engine only needs to
implement `formularly_mcp::ToolEngine`.

For a host with its own tool-call type, wrap `NativeEngine` (or
`McpServer::engine()`) in a three-line adapter: call
`formularly_mcp::tools::invoke_tool(engine, name, Some(&args))` and map the
returned JSON envelope (`ok`, `tool`, `error.code`, `error_message`) to the
host's type.

## Modules

| Module | Purpose |
|---|---|
| `protocol` | `McpServer::handle_message`: initialize, ping, tools/list, tools/call, resources/list/read, prompts/list/get, notifications, batches, error responses. |
| `tools` | Embedded 43-tool catalogue (`data/tools.json`), name normalisation, `invoke_tool` result envelope, `mcp_call_tool` CallToolResult envelope (graph resources/images), formatting helpers. |
| `engine` | `ToolEngine` boundary, `ToolError`, `FnEngine`, `CompositeEngine`. |
| `bridge` | `formularly_core::MathEngine` adapter and engine chain. |
| `stdio` | Newline and `Content-Length` framed stdio loop. |
| `http` | Transport-free `handle_http_request` plus threaded `McpHttpServer`. |
| `cli` | Argument parser shared by the binary and `formularly mcp`. |
| `native::cas` | Expression parser, exact rationals, simplify, expand, factor, differentiate, integrate, solve (polynomial and linear systems), limit, series, check, suggest. |
| `native::calc` | Exact calculator (rationals, complex, angle modes, statistics, distributions), arbitrary-precision base conversion, CODATA constants. |
| `native::latex` | LaTeX/MathML/OpenMath conversion and natural-language tools. |
| `native::chemistry_core` | Molar mass, percent composition, empirical formula, oxidation states, element info. |
| `native::chemistry_reactions` | Balancing (RREF nullspace with charge rows), stoichiometry, net ionic equations, product prediction rules. |
| `native::chemistry_phys` | pH, gas laws, solutions, electrochemistry (Nernst, Faraday), thermochemistry, equilibrium. |
| `native::matrix` | Exact matrix operations: determinant, inverse, transpose, rank, RREF, eigenvalues, eigenvectors, multiply, add/subtract, trace, adjugate, solve, nullspace, charpoly, power. |
| `native::units` | Dimensional-analysis unit conversion (SI, imperial, compound units, affine temperatures, data, angles). |
| `native::graph`, `native::render` | SVG graph output with numeric analysis; SVG equation layout. |
| `native::misc` | Symbol search, handwriting/OCR provider surface. |

## Embedded data

`data/` holds compact JSON copies of the application's data tables: periodic
table (`elements.json`), CODATA constants (`codata.json`), thermodynamic and
electrochemical data (`thermo.json`), reaction rules (`reaction.json`),
oxidation-state tables (`oxidation.json`), acid/base constants
(`acids_bases.json`), Unicode symbol database (`symbols.json`), LaTeX symbol
maps (`latex_symbols.json`) and the 43 tool schemas (`tools.json`). All tables
ship with the binary, so every tool runs offline.

## Tests

```
cargo test -p formularly-mcp
```

Integration suites: `tests/protocol.rs`, `tests/tools.rs`, `tests/stdio.rs`,
`tests/http.rs`, `tests/cli.rs`.
