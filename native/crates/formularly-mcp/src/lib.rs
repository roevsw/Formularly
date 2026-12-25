//! Model Context Protocol server and tool runtime of the Formularly native application.
//!
//! The crate is independent of any transport: [`protocol::McpServer`] turns a
//! JSON-RPC 2.0 message into a response, [`stdio`] and [`http`] carry those
//! messages over stdin/stdout and HTTP, [`tools`] holds the registry of the 43
//! tools with their JSON schemas, and [`engine`] defines the [`engine::ToolEngine`]
//! boundary that tool execution runs behind.
//!
//! The default engine is [`native::NativeEngine`], a self-contained Rust
//! implementation of all 43 tools. A JavaScript engine can be attached through
//! [`engine::CompositeEngine`] without changing the protocol layer.

pub mod bridge;
pub mod cli;
pub mod engine;
pub mod http;
pub mod native;
pub mod protocol;
pub mod stdio;
pub mod tools;

pub use bridge::{composite_with_math_engine, MathEngineTools};
pub use engine::{CompositeEngine, FnEngine, ToolEngine, ToolError};
pub use native::NativeEngine;
pub use protocol::{McpServer, DEFAULT_PROTOCOL, SERVER_NAME, SUPPORTED_PROTOCOLS};
pub use tools::{normalize_tool_name, tool_count, tool_names, tools_list};

/// Version returned by `initialize` and `--version`.
pub fn server_version() -> &'static str {
    formularly_core::PRODUCT_VERSION
}

/// Engine used when no JavaScript engine has been attached.
pub fn native_engine() -> std::sync::Arc<dyn ToolEngine> {
    std::sync::Arc::new(NativeEngine::new())
}

/// A server backed by the native Rust engine.
pub fn server() -> McpServer {
    McpServer::new(native_engine())
}
