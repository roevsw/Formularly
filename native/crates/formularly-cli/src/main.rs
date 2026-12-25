//! Command line entry point of the Formularly native application.
#![cfg_attr(windows, windows_subsystem = "windows")]

/// True when the command line asks for the OLE server or its class registration.
fn is_ole_invocation(args: &[String]) -> bool {
    args.iter().any(|arg| {
        let name = arg
            .trim()
            .trim_start_matches("--")
            .trim_start_matches('-')
            .trim_start_matches('/')
            .to_ascii_lowercase();
        matches!(
            name.as_str(),
            "embedding"
                | "embed"
                | "ole-server"
                | "oleserver"
                | "ole_server"
                | "automation"
                | "automate"
                | "regserver"
                | "register"
                | "register-server"
                | "registerserver"
                | "unregserver"
                | "unregister"
                | "unregister-server"
                | "unregisterserver"
        )
    })
}

fn main() {
    #[cfg(windows)]
    formularly_core::windows_console::attach_parent_console();
    let args: Vec<String> = std::env::args().skip(1).collect();
    if is_ole_invocation(&args) {
        if let Some(code) = formularly_ole::win::try_run_from_command_line() {
            let _ = std::io::Write::flush(&mut std::io::stdout());
            let _ = std::io::Write::flush(&mut std::io::stderr());
            std::process::exit(code);
        }
    }
    let code = formularly_cli::run(&args);
    let _ = std::io::Write::flush(&mut std::io::stdout());
    let _ = std::io::Write::flush(&mut std::io::stderr());
    std::process::exit(code);
}
