//! Small command-line option reader shared by the subcommands.
//!
//! Subcommands declare the options they accept; the reader reports unknown
//! options and missing values as usage errors with exit code 2, matching the
//! behaviour of the historical Python entry point.

use std::fmt;

#[derive(Debug, Clone)]
pub struct CliError {
    pub code: i32,
    pub message: String,
}

impl CliError {
    pub fn usage(message: impl Into<String>) -> Self {
        CliError { code: 2, message: message.into() }
    }

    pub fn failure(message: impl Into<String>) -> Self {
        CliError { code: 1, message: message.into() }
    }

    pub fn with_code(code: i32, message: impl Into<String>) -> Self {
        CliError { code, message: message.into() }
    }
}

impl fmt::Display for CliError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.write_str(&self.message)
    }
}

impl std::error::Error for CliError {}

pub type CliResult<T> = Result<T, CliError>;

/// Reads flags and values from a subcommand argument list without consuming
/// the original vector, so callers can inspect leftovers after parsing.
pub struct ArgReader<'a> {
    command: &'a str,
    args: &'a [String],
    used: Vec<bool>,
}

impl<'a> ArgReader<'a> {
    pub fn new(command: &'a str, args: &'a [String]) -> Self {
        ArgReader { command, args, used: vec![false; args.len()] }
    }

    pub fn command(&self) -> &'a str {
        self.command
    }

    fn mark(&mut self, index: usize) {
        self.used[index] = true;
    }

    /// Consume a boolean flag. `--flag=value` is rejected for boolean flags.
    pub fn flag(&mut self, names: &[&str]) -> CliResult<bool> {
        let mut found = false;
        for index in 0..self.args.len() {
            if self.used[index] {
                continue;
            }
            let arg = &self.args[index];
            if names.iter().any(|name| arg == name) {
                self.mark(index);
                found = true;
            } else if let Some((name, _)) = arg.split_once('=') {
                if names.iter().any(|candidate| *candidate == name) {
                    return Err(CliError::usage(format!(
                        "{}: option {name} does not take a value",
                        self.command
                    )));
                }
            }
        }
        Ok(found)
    }

    /// Consume an option that takes a single value. Accepts `--name value`
    /// and `--name=value`.
    pub fn value(&mut self, names: &[&str]) -> CliResult<Option<String>> {
        let mut found: Option<String> = None;
        for index in 0..self.args.len() {
            if self.used[index] {
                continue;
            }
            let arg = self.args[index].clone();
            if names.iter().any(|name| arg == *name) {
                self.mark(index);
                let next = index + 1;
                if next >= self.args.len() || self.used[next] {
                    return Err(CliError::usage(format!(
                        "{}: option {arg} needs a value",
                        self.command
                    )));
                }
                self.mark(next);
                found = Some(self.args[next].clone());
            } else if let Some((name, value)) = arg.split_once('=') {
                if names.iter().any(|candidate| *candidate == name) {
                    self.mark(index);
                    found = Some(value.to_string());
                }
            }
        }
        Ok(found)
    }

    /// Consume an option that may be repeated; returns every value in order.
    pub fn values(&mut self, names: &[&str]) -> CliResult<Vec<String>> {
        let mut found = Vec::new();
        for index in 0..self.args.len() {
            if self.used[index] {
                continue;
            }
            let arg = self.args[index].clone();
            if names.iter().any(|name| arg == *name) {
                self.mark(index);
                let next = index + 1;
                if next >= self.args.len() || self.used[next] {
                    return Err(CliError::usage(format!(
                        "{}: option {arg} needs a value",
                        self.command
                    )));
                }
                self.mark(next);
                found.push(self.args[next].clone());
            } else if let Some((name, value)) = arg.split_once('=') {
                if names.iter().any(|candidate| *candidate == name) {
                    self.mark(index);
                    found.push(value.to_string());
                }
            }
        }
        Ok(found)
    }

    /// Return every unconsumed argument, rejecting unknown `--options`.
    pub fn positionals(&mut self) -> CliResult<Vec<String>> {
        let mut out = Vec::new();
        for index in 0..self.args.len() {
            if self.used[index] {
                continue;
            }
            let arg = self.args[index].clone();
            if arg == "--" {
                self.mark(index);
                for rest in index + 1..self.args.len() {
                    if !self.used[rest] {
                        self.mark(rest);
                        out.push(self.args[rest].clone());
                    }
                }
                break;
            }
            if arg.starts_with('-') && arg != "-" {
                return Err(CliError::usage(format!(
                    "{}: unknown option: {arg}",
                    self.command
                )));
            }
            self.mark(index);
            out.push(arg);
        }
        Ok(out)
    }

    /// Reject any argument that was not consumed by an option or positional.
    pub fn finish(&self) -> CliResult<()> {
        for (index, arg) in self.args.iter().enumerate() {
            if !self.used[index] {
                return Err(CliError::usage(format!(
                    "{}: unexpected argument: {arg}",
                    self.command
                )));
            }
        }
        Ok(())
    }
}

/// True when the argument list asks for command help.
pub fn wants_help(args: &[String]) -> bool {
    args.iter().any(|argument| argument == "--help" || argument == "-h")
}

#[cfg(test)]
mod tests {
    use super::*;

    fn list(items: &[&str]) -> Vec<String> {
        items.iter().map(|item| item.to_string()).collect()
    }

    #[test]
    fn parses_flags_values_and_positionals() {
        let args = list(&["--out", "a.docx", "--numbered", "--latex=x^2", "--latex", "y", "file.docx"]);
        let mut reader = ArgReader::new("export", &args);
        assert!(reader.flag(&["--numbered"]).unwrap());
        assert_eq!(reader.value(&["--out"]).unwrap().as_deref(), Some("a.docx"));
        assert_eq!(reader.values(&["--latex"]).unwrap(), vec!["x^2".to_string(), "y".to_string()]);
        assert_eq!(reader.positionals().unwrap(), vec!["file.docx".to_string()]);
        reader.finish().unwrap();
    }

    #[test]
    fn rejects_unknown_options_and_missing_values() {
        let args = list(&["--nope"]);
        let mut reader = ArgReader::new("export", &args);
        assert_eq!(reader.positionals().unwrap_err().code, 2);
        let args = list(&["--out"]);
        let mut reader = ArgReader::new("export", &args);
        assert_eq!(reader.value(&["--out"]).unwrap_err().code, 2);
        let args = list(&["--flag=1"]);
        let mut reader = ArgReader::new("export", &args);
        assert!(reader.flag(&["--flag"]).is_err());
        assert!(wants_help(&list(&["--help"])));
        assert!(!wants_help(&list(&["--quiet"])));
    }
}
