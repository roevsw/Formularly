//! Class registration for `Formularly.Equation`.
//!
//! Windows COM reads `LocalServer32`, `ProgID`, `InProcHandler32`, `Verb\0`
//! and the other class values as **subkeys whose default value holds the
//! data** — not as named values on the CLSID key. The table here builds that
//! layout under `HKEY_CURRENT_USER\Software\Classes` for a per-user
//! installation, or under `HKEY_LOCAL_MACHINE\Software\Classes` for a
//! machine-wide installation. Every scope writes both the native 64-bit view
//! and its `WOW6432Node` 32-bit view so that 64-bit and 32-bit clients find
//! the same class and ProgID.

use crate::protocol::{CLSID_STR, PROGID};

/// Root under which the per-user class entries live.
pub const CLASSES_ROOT: &str = r"HKEY_CURRENT_USER\Software\Classes";
/// 32-bit view of the per-user classes, used by 32-bit COM clients.
pub const USER_WOW6432_CLASSES_ROOT: &str = r"HKEY_CURRENT_USER\Software\Classes\WOW6432Node";
/// `Formularly.Equation` programmatic identifier key.
pub const PROGID_KEY: &str = r"HKEY_CURRENT_USER\Software\Classes\Formularly.Equation";
/// Versioned programmatic identifier key.
pub const VERSIONED_PROGID_KEY: &str = r"HKEY_CURRENT_USER\Software\Classes\Formularly.Equation.1";
/// Class identifier key.
pub const CLSID_KEY: &str =
    r"HKEY_CURRENT_USER\Software\Classes\CLSID\{14209B92-0A1B-571E-AF61-84383679BB38}";
/// 32-bit view of the per-user class identifier key.
pub const USER_WOW6432_CLSID_KEY: &str =
    r"HKEY_CURRENT_USER\Software\Classes\WOW6432Node\CLSID\{14209B92-0A1B-571E-AF61-84383679BB38}";
/// 32-bit view of the per-user programmatic identifier key.
pub const USER_WOW6432_PROGID_KEY: &str =
    r"HKEY_CURRENT_USER\Software\Classes\WOW6432Node\Formularly.Equation";
/// 32-bit view of the per-user versioned programmatic identifier key.
pub const USER_WOW6432_VERSIONED_PROGID_KEY: &str =
    r"HKEY_CURRENT_USER\Software\Classes\WOW6432Node\Formularly.Equation.1";
/// `formularly://` URL protocol key.
pub const PROTOCOL_KEY: &str = r"HKEY_CURRENT_USER\Software\Classes\formularly";
/// `.eqe` file extension key.
pub const EQE_EXT_KEY: &str = r"HKEY_CURRENT_USER\Software\Classes\.eqe";
/// File association programmatic identifier key.
pub const EQE_PROGID_KEY: &str = r"HKEY_CURRENT_USER\Software\Classes\Formularly.EquationFile";
/// `RegisteredApplications` key (one named value is added and removed).
pub const REGISTERED_APPS_KEY: &str = r"HKEY_CURRENT_USER\Software\RegisteredApplications";
/// Name of the value added under `RegisteredApplications`.
pub const REGISTERED_APPS_NAME: &str = "Formularly";
/// Data of the value added under `RegisteredApplications`.
pub const REGISTERED_APPS_DATA: &str = r"Software\Formularly\Capabilities";

/// Root under which the machine-wide class entries live.
pub const MACHINE_CLASSES_ROOT: &str = r"HKEY_LOCAL_MACHINE\Software\Classes";
/// 32-bit view of the machine-wide classes, used by 32-bit COM clients.
pub const MACHINE_WOW6432_CLASSES_ROOT: &str =
    r"HKEY_LOCAL_MACHINE\Software\Classes\WOW6432Node";
/// Machine-wide `formularly://` URL protocol key.
pub const MACHINE_PROTOCOL_KEY: &str = r"HKEY_LOCAL_MACHINE\Software\Classes\formularly";
/// Machine-wide `.eqe` file extension key.
pub const MACHINE_EQE_EXT_KEY: &str = r"HKEY_LOCAL_MACHINE\Software\Classes\.eqe";
/// Machine-wide file association programmatic identifier key.
pub const MACHINE_EQE_PROGID_KEY: &str =
    r"HKEY_LOCAL_MACHINE\Software\Classes\Formularly.EquationFile";
/// Machine-wide `RegisteredApplications` key.
pub const MACHINE_REGISTERED_APPS_KEY: &str =
    r"HKEY_LOCAL_MACHINE\Software\RegisteredApplications";

/// Where the COM class registration is written.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum RegistryScope {
    /// The current user's classes (`HKEY_CURRENT_USER\Software\Classes`); no
    /// administrator rights are needed.
    User,
    /// Every account (`HKEY_LOCAL_MACHINE\Software\Classes` and its
    /// `WOW6432Node` view); requires administrator rights.
    Machine,
}

impl RegistryScope {
    /// Parse a command-line scope word.
    pub fn parse(text: &str) -> Option<Self> {
        match text.trim().to_ascii_lowercase().as_str() {
            "user" | "current" | "per-user" | "peruser" => Some(Self::User),
            "machine" | "system" | "all-users" | "allusers" => Some(Self::Machine),
            _ => None,
        }
    }

    /// The `HKEY_...` prefix used by this scope.
    pub fn hive_prefix(self) -> &'static str {
        match self {
            Self::User => "HKEY_CURRENT_USER",
            Self::Machine => "HKEY_LOCAL_MACHINE",
        }
    }
}

/// One string value in the registry layout. `name` is empty for the default
/// value of the key.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct RegValue {
    pub key: String,
    pub name: String,
    pub data: String,
}

impl RegValue {
    pub fn new(key: &str, name: &str, data: &str) -> Self {
        Self { key: key.to_string(), name: name.to_string(), data: data.to_string() }
    }
}

/// Quote an executable path for a command line.
pub fn quote_exe(exe_path: &str) -> String {
    let trimmed = exe_path.trim();
    if trimmed.starts_with('"') && trimmed.ends_with('"') && trimmed.len() >= 2 {
        trimmed.to_string()
    } else {
        format!("\"{trimmed}\"")
    }
}

/// Programmatic identifier and class identifier entries rooted at `classes_root`.
fn push_class_values(values: &mut Vec<RegValue>, classes_root: &str, exe: &str, icon: &str) {
    let progid_key = format!(r"{classes_root}\{PROGID}");
    let versioned_key = format!(r"{classes_root}\{PROGID}.1");
    let clsid_key = format!(r"{classes_root}\CLSID\{CLSID_STR}");

    // Programmatic identifier.
    values.push(RegValue::new(&progid_key, "", "Formularly Equation"));
    values.push(RegValue::new(&format!(r"{progid_key}\CLSID"), "", CLSID_STR));
    values.push(RegValue::new(&format!(r"{progid_key}\Insertable"), "", ""));
    values.push(RegValue::new(&format!(r"{progid_key}\DefaultIcon"), "", icon));
    values.push(RegValue::new(
        &format!(r"{progid_key}\Protocol\StdFileEditing\Server"),
        "",
        exe,
    ));
    values.push(RegValue::new(
        &format!(r"{progid_key}\Protocol\StdFileEditing\Verb\0"),
        "",
        "&Open",
    ));
    values.push(RegValue::new(
        &format!(r"{progid_key}\Protocol\StdFileEditing\RequestDataFormats"),
        "",
        "Formularly Equation Data,Formularly Equation,CF_METAFILEPICT,CF_ENHMETAFILE,CF_UNICODETEXT",
    ));
    values.push(RegValue::new(
        &format!(r"{progid_key}\Protocol\StdFileEditing\SetDataFormats"),
        "",
        "Formularly Equation Data,Formularly Equation,CF_METAFILEPICT,CF_ENHMETAFILE,CF_UNICODETEXT",
    ));
    values.push(RegValue::new(
        &format!(r"{progid_key}\shell\open\command"),
        "",
        &format!("{exe} --open-object \"%1\""),
    ));

    // Versioned programmatic identifier.
    values.push(RegValue::new(&versioned_key, "", "Formularly Equation"));
    values.push(RegValue::new(&format!(r"{versioned_key}\CLSID"), "", CLSID_STR));

    // Class identifier: subkeys with default values, as COM expects.
    values.push(RegValue::new(&clsid_key, "", "Formularly Equation"));
    values.push(RegValue::new(&format!(r"{clsid_key}\DefaultIcon"), "", icon));
    values.push(RegValue::new(&format!(r"{clsid_key}\ProgID"), "", PROGID));
    values.push(RegValue::new(
        &format!(r"{clsid_key}\VersionIndependentProgID"),
        "",
        PROGID,
    ));
    values.push(RegValue::new(&format!(r"{clsid_key}\LocalServer32"), "", exe));
    values.push(RegValue::new(
        &format!(r"{clsid_key}\InProcHandler32"),
        "",
        "ole32.dll",
    ));
    values.push(RegValue::new(&format!(r"{clsid_key}\Verb\0"), "", "&Open,0,2"));
    values.push(RegValue::new(&format!(r"{clsid_key}\Verb\1"), "", "&Edit,0,2"));
    values.push(RegValue::new(&format!(r"{clsid_key}\AuxUserType\2"), "", "Equation"));
    values.push(RegValue::new(
        &format!(r"{clsid_key}\AuxUserType\3"),
        "",
        "Formularly Equation",
    ));
    values.push(RegValue::new(&format!(r"{clsid_key}\MiscStatus"), "", "0"));
    for (index, format_name) in [
        "Formularly Equation Data",
        "Formularly Equation",
        "CF_METAFILEPICT",
        "CF_ENHMETAFILE",
        "CF_UNICODETEXT",
        "LaTeX",
    ]
    .iter()
    .enumerate()
    {
        values.push(RegValue::new(
            &format!(r"{clsid_key}\DataFormats\GetSet\{index}"),
            "",
            format_name,
        ));
    }
}

/// Every value the class registration writes for `scope`, in a stable order.
pub fn install_values_for(scope: RegistryScope, exe_path: &str) -> Vec<RegValue> {
    let raw_exe = exe_path.trim().trim_matches('"');
    let exe = quote_exe(raw_exe);
    let icon = format!("\"{raw_exe}\",0");
    let mut values = Vec::new();

    match scope {
        RegistryScope::User => {
            push_class_values(&mut values, CLASSES_ROOT, &exe, &icon);
            push_class_values(&mut values, USER_WOW6432_CLASSES_ROOT, &exe, &icon);
        }
        RegistryScope::Machine => {
            push_class_values(&mut values, MACHINE_CLASSES_ROOT, &exe, &icon);
            push_class_values(&mut values, MACHINE_WOW6432_CLASSES_ROOT, &exe, &icon);
        }
    }

    let (protocol_key, eqe_ext_key, eqe_progid_key, registered_apps_key) = match scope {
        RegistryScope::User => (PROTOCOL_KEY, EQE_EXT_KEY, EQE_PROGID_KEY, REGISTERED_APPS_KEY),
        RegistryScope::Machine => (
            MACHINE_PROTOCOL_KEY,
            MACHINE_EQE_EXT_KEY,
            MACHINE_EQE_PROGID_KEY,
            MACHINE_REGISTERED_APPS_KEY,
        ),
    };

    // formularly:// URL protocol.
    values.push(RegValue::new(protocol_key, "", "URL:Formularly Equation Protocol"));
    values.push(RegValue::new(&format!(r"{protocol_key}\URL Protocol"), "", ""));
    values.push(RegValue::new(&format!(r"{protocol_key}\DefaultIcon"), "", &icon));
    values.push(RegValue::new(
        &format!(r"{protocol_key}\shell\open\command"),
        "",
        &format!("{exe} --open-url \"%1\""),
    ));

    // .eqe files.
    values.push(RegValue::new(eqe_ext_key, "", "Formularly.EquationFile"));
    values.push(RegValue::new(eqe_progid_key, "", "Formularly Equation"));
    values.push(RegValue::new(
        &format!(r"{eqe_progid_key}\FriendlyTypeName"),
        "",
        "Formularly Equation",
    ));
    values.push(RegValue::new(&format!(r"{eqe_progid_key}\DefaultIcon"), "", &icon));
    values.push(RegValue::new(
        &format!(r"{eqe_progid_key}\shell\open\command"),
        "",
        &format!("{exe} --open-object \"%1\""),
    ));
    values.push(RegValue::new(registered_apps_key, REGISTERED_APPS_NAME, REGISTERED_APPS_DATA));
    values
}

/// Every value the per-user class registration writes, in a stable order.
pub fn install_values(exe_path: &str) -> Vec<RegValue> {
    install_values_for(RegistryScope::User, exe_path)
}

/// Keys removed by an unregister run for `scope`.
pub fn keys_to_remove_for(scope: RegistryScope) -> Vec<String> {
    let mut keys = Vec::new();
    let roots: &[&str] = match scope {
        RegistryScope::User => &[CLASSES_ROOT, USER_WOW6432_CLASSES_ROOT],
        RegistryScope::Machine => &[MACHINE_CLASSES_ROOT, MACHINE_WOW6432_CLASSES_ROOT],
    };
    for classes_root in roots {
        keys.push(format!(r"{classes_root}\{PROGID}.1"));
        keys.push(format!(r"{classes_root}\{PROGID}"));
        keys.push(format!(r"{classes_root}\CLSID\{CLSID_STR}"));
    }
    match scope {
        RegistryScope::User => {
            keys.push(PROTOCOL_KEY.to_string());
            keys.push(EQE_EXT_KEY.to_string());
            keys.push(EQE_PROGID_KEY.to_string());
        }
        RegistryScope::Machine => {
            keys.push(MACHINE_PROTOCOL_KEY.to_string());
            keys.push(MACHINE_EQE_EXT_KEY.to_string());
            keys.push(MACHINE_EQE_PROGID_KEY.to_string());
        }
    }
    keys
}

/// Keys removed by a per-user unregister run.
pub fn keys_to_remove() -> Vec<&'static str> {
    vec![
        VERSIONED_PROGID_KEY,
        PROGID_KEY,
        CLSID_KEY,
        USER_WOW6432_VERSIONED_PROGID_KEY,
        USER_WOW6432_PROGID_KEY,
        USER_WOW6432_CLSID_KEY,
        PROTOCOL_KEY,
        EQE_EXT_KEY,
        EQE_PROGID_KEY,
    ]
}

/// The named value removed from `RegisteredApplications` for `scope`.
pub fn registered_apps_value_for(scope: RegistryScope) -> RegValue {
    let key = match scope {
        RegistryScope::User => REGISTERED_APPS_KEY,
        RegistryScope::Machine => MACHINE_REGISTERED_APPS_KEY,
    };
    RegValue::new(key, REGISTERED_APPS_NAME, "")
}

/// The named value removed from the per-user `RegisteredApplications` key.
pub fn registered_apps_value() -> RegValue {
    registered_apps_value_for(RegistryScope::User)
}

/// Look up one value in a generated table (used by tests and diagnostics).
pub fn find_value<'a>(values: &'a [RegValue], key: &str, name: &str) -> Option<&'a str> {
    values
        .iter()
        .find(|v| v.key == key && v.name == name)
        .map(|v| v.data.as_str())
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::collections::BTreeSet;

    const EXE: &str = r"C:\Program Files\Formularly\Formularly.exe";

    #[test]
    fn class_values_are_subkeys_with_default_values() {
        let values = install_values(EXE);
        // ProgID names the CLSID through its CLSID subkey.
        assert_eq!(
            find_value(&values, PROGID_KEY, ""),
            Some("Formularly Equation")
        );
        assert_eq!(
            find_value(&values, &format!(r"{PROGID_KEY}\CLSID"), ""),
            Some(CLSID_STR)
        );
        // The CLSID key itself carries the display name as its default value,
        // and every COM value is a subkey of its own with a default value.
        assert_eq!(find_value(&values, CLSID_KEY, ""), Some("Formularly Equation"));
        assert_eq!(
            find_value(&values, &format!(r"{CLSID_KEY}\ProgID"), ""),
            Some(PROGID)
        );
        assert_eq!(
            find_value(&values, &format!(r"{CLSID_KEY}\LocalServer32"), ""),
            Some(&format!("\"{EXE}\"")[..])
        );
        assert_eq!(
            find_value(&values, &format!(r"{CLSID_KEY}\InProcHandler32"), ""),
            Some("ole32.dll")
        );
        assert_eq!(
            find_value(&values, &format!(r"{CLSID_KEY}\Verb\0"), ""),
            Some("&Open,0,2")
        );
        assert_eq!(
            find_value(&values, &format!(r"{CLSID_KEY}\Verb\1"), ""),
            Some("&Edit,0,2")
        );
        assert_eq!(
            find_value(&values, &format!(r"{CLSID_KEY}\AuxUserType\2"), ""),
            Some("Equation")
        );
        // No value is stored as a named value on a CLSID or ProgID subkey
        // other than that subkey's default value.
        for entry in &values {
            if entry.key.starts_with(CLSID_KEY) || entry.key.starts_with(PROGID_KEY) {
                assert_eq!(entry.name, "", "named value on {}", entry.key);
            }
        }
    }

    #[test]
    fn insertable_icon_protocol_and_shell_open_are_registered() {
        let values = install_values(EXE);
        assert_eq!(find_value(&values, &format!(r"{PROGID_KEY}\Insertable"), ""), Some(""));
        assert_eq!(
            find_value(&values, &format!(r"{PROGID_KEY}\DefaultIcon"), ""),
            Some(&format!("\"{EXE}\",0")[..])
        );
        assert_eq!(
            find_value(&values, &format!(r"{PROGID_KEY}\Protocol\StdFileEditing\Server"), ""),
            Some(&format!("\"{EXE}\"")[..])
        );
        assert_eq!(
            find_value(&values, &format!(r"{PROGID_KEY}\Protocol\StdFileEditing\Verb\0"), ""),
            Some("&Open")
        );
        assert_eq!(
            find_value(&values, &format!(r"{PROGID_KEY}\shell\open\command"), ""),
            Some(&format!("\"{EXE}\" --open-object \"%1\"")[..])
        );
        assert_eq!(
            find_value(&values, &format!(r"{PROTOCOL_KEY}\URL Protocol"), ""),
            Some("")
        );
        assert_eq!(
            find_value(&values, &format!(r"{PROTOCOL_KEY}\shell\open\command"), ""),
            Some(&format!("\"{EXE}\" --open-url \"%1\"")[..])
        );
        assert_eq!(find_value(&values, EQE_EXT_KEY, ""), Some("Formularly.EquationFile"));
        assert_eq!(
            find_value(&values, &format!(r"{EQE_PROGID_KEY}\shell\open\command"), ""),
            Some(&format!("\"{EXE}\" --open-object \"%1\"")[..])
        );
        assert_eq!(
            find_value(&values, REGISTERED_APPS_KEY, REGISTERED_APPS_NAME),
            Some(REGISTERED_APPS_DATA)
        );
    }

    #[test]
    fn data_formats_are_listed_in_order() {
        let values = install_values(EXE);
        let formats: Vec<&str> = (0..6)
            .map(|i| {
                find_value(&values, &format!(r"{CLSID_KEY}\DataFormats\GetSet\{i}"), "")
                    .unwrap_or("")
            })
            .collect();
        assert_eq!(
            formats,
            vec![
                "Formularly Equation Data",
                "Formularly Equation",
                "CF_METAFILEPICT",
                "CF_ENHMETAFILE",
                "CF_UNICODETEXT",
                "LaTeX"
            ]
        );
    }

    #[test]
    fn unregister_covers_every_key_that_install_creates() {
        let values = install_values(EXE);
        let roots: BTreeSet<String> = values
            .iter()
            .map(|v| v.key.split('\\').take(6).collect::<Vec<_>>().join("\\"))
            .collect();
        // Every created key sits under one of the keys the unregister run removes.
        let removable = keys_to_remove();
        for entry in &values {
            if entry.key == REGISTERED_APPS_KEY {
                continue;
            }
            assert!(
                removable
                    .iter()
                    .any(|key| entry.key == *key || entry.key.starts_with(&format!("{key}\\"))),
                "key not covered by unregister: {}",
                entry.key
            );
        }
        assert!(roots.contains(CLSID_KEY));
        assert!(removable.contains(&CLSID_KEY));
        assert!(removable.contains(&PROGID_KEY));
        assert!(removable.contains(&VERSIONED_PROGID_KEY));
        assert_eq!(registered_apps_value().name, REGISTERED_APPS_NAME);
    }

    #[test]
    fn user_scope_registers_both_registry_views() {
        let values = install_values(EXE);
        let clsid = format!(r"{CLASSES_ROOT}\CLSID\{CLSID_STR}");
        let wow_clsid = format!(r"{USER_WOW6432_CLASSES_ROOT}\CLSID\{CLSID_STR}");
        for key in [&clsid, &wow_clsid] {
            assert_eq!(
                find_value(&values, &format!(r"{key}\LocalServer32"), ""),
                Some(&format!("\"{EXE}\"")[..]),
                "missing LocalServer32 under {key}"
            );
            assert_eq!(find_value(&values, &format!(r"{key}\ProgID"), ""), Some(PROGID));
            assert_eq!(find_value(&values, &format!(r"{key}\InProcHandler32"), ""), Some("ole32.dll"));
            assert_eq!(find_value(&values, &format!(r"{key}\Verb\0"), ""), Some("&Open,0,2"));
            assert_eq!(find_value(&values, &format!(r"{key}\Verb\1"), ""), Some("&Edit,0,2"));
            assert_eq!(find_value(&values, &format!(r"{key}\DataFormats\GetSet\0"), ""), Some("Formularly Equation Data"));
        }
        let progid = format!(r"{CLASSES_ROOT}\{PROGID}");
        let wow_progid = format!(r"{USER_WOW6432_CLASSES_ROOT}\{PROGID}");
        for key in [&progid, &wow_progid] {
            assert_eq!(find_value(&values, key, ""), Some("Formularly Equation"));
            assert_eq!(find_value(&values, &format!(r"{key}\CLSID"), ""), Some(CLSID_STR));
        }
        assert!(values.iter().all(|v| v.key.starts_with("HKEY_CURRENT_USER\\")));
        let removable = keys_to_remove_for(RegistryScope::User);
        for entry in &values {
            if entry.key == REGISTERED_APPS_KEY {
                continue;
            }
            assert!(
                removable.iter().any(|key| entry.key == *key || entry.key.starts_with(&format!("{key}\\"))),
                "user key not covered by unregister: {}",
                entry.key
            );
        }
        assert_eq!(keys_to_remove_for(RegistryScope::User), keys_to_remove());
        assert!(removable.contains(&clsid));
        assert!(removable.contains(&wow_clsid));
        assert!(removable.contains(&progid));
        assert!(removable.contains(&wow_progid));
    }

    #[test]
    fn machine_scope_registers_hklm_and_wow6432node_views() {
        let values = install_values_for(RegistryScope::Machine, EXE);
        let machine_clsid = format!(r"{MACHINE_CLASSES_ROOT}\CLSID\{CLSID_STR}");
        let wow_clsid = format!(r"{MACHINE_WOW6432_CLASSES_ROOT}\CLSID\{CLSID_STR}");
        assert_eq!(
            find_value(&values, &format!(r"{machine_clsid}\LocalServer32"), ""),
            Some(&format!("\"{EXE}\"")[..])
        );
        assert_eq!(
            find_value(&values, &format!(r"{wow_clsid}\LocalServer32"), ""),
            Some(&format!("\"{EXE}\"")[..])
        );
        for clsid in [&machine_clsid, &wow_clsid] {
            assert_eq!(find_value(&values, &format!(r"{clsid}\ProgID"), ""), Some(PROGID));
            assert_eq!(
                find_value(&values, &format!(r"{clsid}\VersionIndependentProgID"), ""),
                Some(PROGID)
            );
            assert_eq!(
                find_value(&values, &format!(r"{clsid}\InProcHandler32"), ""),
                Some("ole32.dll")
            );
            assert_eq!(
                find_value(&values, &format!(r"{clsid}\Verb\0"), ""),
                Some("&Open,0,2")
            );
            assert_eq!(
                find_value(&values, &format!(r"{clsid}\Verb\1"), ""),
                Some("&Edit,0,2")
            );
        }
        let machine_progid = format!(r"{MACHINE_CLASSES_ROOT}\{PROGID}");
        let wow_progid = format!(r"{MACHINE_WOW6432_CLASSES_ROOT}\{PROGID}");
        for progid in [&machine_progid, &wow_progid] {
            assert_eq!(find_value(&values, progid, ""), Some("Formularly Equation"));
            assert_eq!(find_value(&values, &format!(r"{progid}\CLSID"), ""), Some(CLSID_STR));
        }
        assert_eq!(
            find_value(&values, MACHINE_EQE_EXT_KEY, ""),
            Some("Formularly.EquationFile")
        );
        assert_eq!(
            find_value(&values, &format!(r"{MACHINE_PROTOCOL_KEY}\URL Protocol"), ""),
            Some("")
        );
        assert_eq!(
            find_value(&values, MACHINE_REGISTERED_APPS_KEY, REGISTERED_APPS_NAME),
            Some(REGISTERED_APPS_DATA)
        );
        assert!(values.iter().all(|v| v.key.starts_with("HKEY_LOCAL_MACHINE\\")));
        assert!(values.iter().all(|v| v.name.is_empty() || v.key == MACHINE_REGISTERED_APPS_KEY));

        let removable = keys_to_remove_for(RegistryScope::Machine);
        for entry in &values {
            if entry.key == MACHINE_REGISTERED_APPS_KEY {
                continue;
            }
            assert!(
                removable
                    .iter()
                    .any(|key| entry.key == *key || entry.key.starts_with(&format!("{key}\\"))),
                "machine key not covered by unregister: {}",
                entry.key
            );
        }
        assert!(removable.contains(&machine_clsid));
        assert!(removable.contains(&wow_clsid));
        assert!(removable.contains(&machine_progid));
        assert!(removable.contains(&wow_progid));
        assert_eq!(
            registered_apps_value_for(RegistryScope::Machine).key,
            MACHINE_REGISTERED_APPS_KEY
        );
    }

    #[test]
    fn registry_scope_words_parse() {
        assert_eq!(RegistryScope::parse("machine"), Some(RegistryScope::Machine));
        assert_eq!(RegistryScope::parse("ALL-USERS"), Some(RegistryScope::Machine));
        assert_eq!(RegistryScope::parse("user"), Some(RegistryScope::User));
        assert_eq!(RegistryScope::parse("per-user"), Some(RegistryScope::User));
        assert_eq!(RegistryScope::parse("nonsense"), None);
        assert_eq!(RegistryScope::User.hive_prefix(), "HKEY_CURRENT_USER");
        assert_eq!(RegistryScope::Machine.hive_prefix(), "HKEY_LOCAL_MACHINE");
    }

    #[test]
    fn quoted_paths_are_not_doubled() {
        assert_eq!(quote_exe(EXE), format!("\"{EXE}\""));
        assert_eq!(quote_exe(&format!("\"{EXE}\"")), format!("\"{EXE}\""));
        let values = install_values(&format!("\"{EXE}\""));
        assert_eq!(
            find_value(&values, &format!(r"{CLSID_KEY}\LocalServer32"), ""),
            Some(&format!("\"{EXE}\"")[..])
        );
        assert_eq!(
            find_value(&values, &format!(r"{PROGID_KEY}\DefaultIcon"), ""),
            Some(&format!("\"{EXE}\",0")[..])
        );
    }
}
