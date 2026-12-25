//! Standalone MCP server binary of the Formularly native application.

fn main() {
    let args: Vec<String> = std::env::args().skip(1).collect();
    let engine = formularly_mcp::native_engine();
    std::process::exit(formularly_mcp::cli::run(&args, engine));
}
