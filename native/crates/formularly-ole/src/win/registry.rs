//! `/RegServer` and `/UnregServer`: write and remove the class registration
//! described by [`crate::registry`].

use crate::registry::{
    install_values_for, keys_to_remove_for, registered_apps_value_for, RegistryScope,
};
use windows::core::PCWSTR;
use windows::Win32::Foundation::WIN32_ERROR;
use windows::Win32::System::Registry::{
    RegCloseKey, RegCreateKeyExW, RegDeleteKeyValueW, RegDeleteTreeW, RegSetValueExW, HKEY,
    HKEY_CURRENT_USER, HKEY_LOCAL_MACHINE, KEY_WRITE, REG_OPTION_NON_VOLATILE, REG_SZ,
};

fn wide(text: &str) -> Vec<u16> {
    text.encode_utf16().chain(std::iter::once(0)).collect()
}

fn win32_error(operation: &str, status: WIN32_ERROR) -> String {
    // ERROR_ACCESS_DENIED (5) is the usual result when a machine-wide write
    // is attempted from a process without administrator rights.
    if status.0 == 5 {
        return format!(
            "{operation} failed with Windows error 5 (access denied; administrator rights are required for a machine-wide registration)"
        );
    }
    format!("{operation} failed with Windows error {}", status.0)
}

/// The root hive named by a full key path, and the path below it.
fn split_root(key: &str) -> (HKEY, String) {
    for prefix in ["HKEY_CURRENT_USER\\", "HKCU\\"] {
        if let Some(rest) = key.strip_prefix(prefix) {
            return (HKEY_CURRENT_USER, rest.to_string());
        }
    }
    for prefix in ["HKEY_LOCAL_MACHINE\\", "HKLM\\"] {
        if let Some(rest) = key.strip_prefix(prefix) {
            return (HKEY_LOCAL_MACHINE, rest.to_string());
        }
    }
    (HKEY_CURRENT_USER, key.to_string())
}

fn write_value(key: &str, name: &str, data: &str) -> Result<(), String> {
    let (root, relative) = split_root(key);
    let subkey = wide(&relative);
    let value_name = wide(name);
    let data_wide = wide(data);
    let mut bytes = Vec::with_capacity(data_wide.len() * 2);
    for unit in &data_wide {
        bytes.extend_from_slice(&unit.to_le_bytes());
    }
    unsafe {
        let mut handle = HKEY::default();
        let status = RegCreateKeyExW(
            root,
            PCWSTR(subkey.as_ptr()),
            0,
            PCWSTR::null(),
            REG_OPTION_NON_VOLATILE,
            KEY_WRITE,
            None,
            &mut handle,
            None,
        );
        if status.0 != 0 {
            return Err(win32_error(&format!("creating {key}"), status));
        }
        let status = RegSetValueExW(
            handle,
            PCWSTR(value_name.as_ptr()),
            0,
            REG_SZ,
            Some(&bytes),
        );
        let _ = RegCloseKey(handle);
        if status.0 != 0 {
            return Err(win32_error(&format!("writing {key}\\{name}"), status));
        }
    }
    Ok(())
}

fn delete_tree(key: &str) -> Result<(), String> {
    let (root, relative) = split_root(key);
    let subkey = wide(&relative);
    unsafe {
        let status = RegDeleteTreeW(root, PCWSTR(subkey.as_ptr()));
        // ERROR_FILE_NOT_FOUND (2) means the key is already absent.
        if status.0 != 0 && status.0 != 2 {
            return Err(win32_error(&format!("removing {key}"), status));
        }
    }
    Ok(())
}

fn delete_value(key: &str, name: &str) -> Result<(), String> {
    let (root, relative) = split_root(key);
    let subkey = wide(&relative);
    let value_name = wide(name);
    unsafe {
        let status = RegDeleteKeyValueW(
            root,
            PCWSTR(subkey.as_ptr()),
            PCWSTR(value_name.as_ptr()),
        );
        if status.0 != 0 && status.0 != 2 {
            return Err(win32_error(&format!("removing {key}\\{name}"), status));
        }
    }
    Ok(())
}

/// Write the class registration for `exe_path`; returns the number of values
/// written.
pub fn register_server(exe_path: &str, scope: RegistryScope) -> Result<usize, String> {
    let values = install_values_for(scope, exe_path);
    for value in &values {
        write_value(&value.key, &value.name, &value.data)?;
    }
    Ok(values.len())
}

/// Remove the class registration; returns the number of keys removed.
pub fn unregister_server(scope: RegistryScope) -> Result<usize, String> {
    let mut removed = 0usize;
    for key in keys_to_remove_for(scope) {
        delete_tree(&key)?;
        removed += 1;
    }
    let value = registered_apps_value_for(scope);
    delete_value(&value.key, &value.name)?;
    Ok(removed)
}
