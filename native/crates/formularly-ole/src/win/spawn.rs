//! Starting a background process with an explicit handle list, so it inherits
//! only its own standard handles and never the caller's pipes or files.

use std::ffi::{OsStr, OsString};
use std::io;
use std::os::windows::ffi::OsStrExt;
use std::path::Path;

use windows::core::PCWSTR;
use windows::Win32::Foundation::{CloseHandle, HANDLE};
use windows::Win32::Security::SECURITY_ATTRIBUTES;
use windows::Win32::Storage::FileSystem::{
    CreateFileW, FILE_APPEND_DATA, FILE_ATTRIBUTE_NORMAL, FILE_GENERIC_READ, FILE_GENERIC_WRITE,
    FILE_SHARE_DELETE, FILE_SHARE_READ, FILE_SHARE_WRITE, OPEN_ALWAYS, OPEN_EXISTING,
};
use windows::Win32::System::Threading::{
    CreateProcessW, DeleteProcThreadAttributeList, GetExitCodeProcess, InitializeProcThreadAttributeList,
    TerminateProcess, UpdateProcThreadAttribute, CREATE_NO_WINDOW, CREATE_UNICODE_ENVIRONMENT,
    EXTENDED_STARTUPINFO_PRESENT, LPPROC_THREAD_ATTRIBUTE_LIST, PROC_THREAD_ATTRIBUTE_HANDLE_LIST,
    PROCESS_INFORMATION, STARTF_USESTDHANDLES, STARTUPINFOEXW, STARTUPINFOW,
};

/// A process started with [`spawn`].
pub struct Child {
    process: HANDLE,
}

impl Drop for Child {
    fn drop(&mut self) {
        unsafe {
            let _ = CloseHandle(self.process);
        }
    }
}

impl Child {
    pub fn pid(&self) -> u32 {
        unsafe {
            windows::Win32::System::Threading::GetProcessId(self.process)
        }
    }

    pub fn exit_code(&mut self) -> Option<u32> {
        let mut code = 0u32;
        unsafe {
            GetExitCodeProcess(self.process, &mut code).ok()?;
        }
        if code == 259 {
            // STILL_ACTIVE
            None
        } else {
            Some(code)
        }
    }

    pub fn terminate(&mut self) {
        unsafe {
            let _ = TerminateProcess(self.process, 1);
        }
    }
}

fn wide(text: &OsStr) -> Vec<u16> {
    text.encode_wide().chain(std::iter::once(0)).collect()
}

fn quote_argument(argument: &str) -> String {
    if !argument.is_empty() && !argument.contains([' ', '\t', '"']) {
        return argument.to_string();
    }
    let mut out = String::from("\"");
    let mut backslashes = 0usize;
    for ch in argument.chars() {
        match ch {
            '\\' => backslashes += 1,
            '"' => {
                out.extend(std::iter::repeat('\\').take(backslashes * 2 + 1));
                out.push('"');
                backslashes = 0;
            }
            other => {
                if backslashes > 0 {
                    out.extend(std::iter::repeat('\\').take(backslashes));
                    backslashes = 0;
                }
                out.push(other);
            }
        }
    }
    out.extend(std::iter::repeat('\\').take(backslashes * 2));
    out.push('"');
    out
}

fn command_line(program: &Path, args: &[String]) -> String {
    let mut line = quote_argument(&program.to_string_lossy());
    for arg in args {
        line.push(' ');
        line.push_str(&quote_argument(arg));
    }
    line
}

fn environment_block(envs: &[(&str, &str)]) -> Vec<u16> {
    let mut entries: Vec<(OsString, OsString)> = std::env::vars_os()
        .map(|(key, value)| (key, value))
        .collect();
    for (name, value) in envs {
        let key = OsString::from(name);
        entries.retain(|(existing, _)| {
            let left = existing.to_string_lossy().to_ascii_uppercase();
            left != name.to_ascii_uppercase()
        });
        entries.push((key, OsString::from(value)));
    }
    entries.sort_by(|a, b| {
        a.0.to_string_lossy()
            .to_ascii_uppercase()
            .cmp(&b.0.to_string_lossy().to_ascii_uppercase())
    });
    let mut block: Vec<u16> = Vec::new();
    for (key, value) in entries {
        block.extend(key.encode_wide());
        block.push(u16::from(b'='));
        block.extend(value.encode_wide());
        block.push(0);
    }
    block.push(0);
    block
}

fn open_inheritable(path: Option<&Path>) -> io::Result<HANDLE> {
    let attributes = SECURITY_ATTRIBUTES {
        nLength: std::mem::size_of::<SECURITY_ATTRIBUTES>() as u32,
        lpSecurityDescriptor: std::ptr::null_mut(),
        bInheritHandle: windows::Win32::Foundation::BOOL(1),
    };
    let name = match path {
        Some(path) => wide(path.as_os_str()),
        None => wide(OsStr::new("NUL")),
    };
    let (access, disposition) = match path {
        Some(_) => (
            FILE_APPEND_DATA.0 | FILE_GENERIC_WRITE.0,
            OPEN_ALWAYS,
        ),
        None => (FILE_GENERIC_READ.0 | FILE_GENERIC_WRITE.0, OPEN_EXISTING),
    };
    let handle = unsafe {
        CreateFileW(
            PCWSTR(name.as_ptr()),
            access,
            FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE,
            Some(&attributes),
            disposition,
            FILE_ATTRIBUTE_NORMAL,
            None,
        )
    }
    .map_err(|error| io::Error::from_raw_os_error(error.code().0))?;
    Ok(handle)
}

pub fn spawn(
    program: &Path,
    args: &[String],
    envs: &[(&str, &str)],
    log_path: Option<&Path>,
    hide_window: bool,
) -> io::Result<Child> {
    let stdin = open_inheritable(None)?;
    let output = match log_path {
        Some(path) => open_inheritable(Some(path))?,
        None => open_inheritable(None)?,
    };
    let result = unsafe { spawn_with_handles(program, args, envs, stdin, output, hide_window) };
    unsafe {
        let _ = CloseHandle(stdin);
        let _ = CloseHandle(output);
    }
    result
}

unsafe fn spawn_with_handles(
    program: &Path,
    args: &[String],
    envs: &[(&str, &str)],
    stdin: HANDLE,
    output: HANDLE,
    hide_window: bool,
) -> io::Result<Child> {
    // The handle list must not contain duplicates.
    let mut handles: Vec<HANDLE> = Vec::new();
    for handle in [stdin, output] {
        if !handles.iter().any(|existing| existing.0 == handle.0) {
            handles.push(handle);
        }
    }
    let mut attribute_size = 0usize;
    let _ = InitializeProcThreadAttributeList(
        LPPROC_THREAD_ATTRIBUTE_LIST(std::ptr::null_mut()),
        1,
        0,
        &mut attribute_size,
    );
    if attribute_size == 0 {
        return Err(io::Error::last_os_error());
    }
    let mut attribute_buffer = vec![0u8; attribute_size];
    let attribute_list = LPPROC_THREAD_ATTRIBUTE_LIST(attribute_buffer.as_mut_ptr() as *mut _);
    if let Err(error) = InitializeProcThreadAttributeList(attribute_list, 1, 0, &mut attribute_size) {
        return Err(io::Error::from_raw_os_error(error.code().0));
    }
    let updated = UpdateProcThreadAttribute(
        attribute_list,
        0,
        PROC_THREAD_ATTRIBUTE_HANDLE_LIST as usize,
        Some(handles.as_ptr() as *const _),
        handles.len() * std::mem::size_of::<HANDLE>(),
        None,
        None,
    );
    if let Err(error) = updated {
        let code = error.code().0;
        DeleteProcThreadAttributeList(attribute_list);
        return Err(io::Error::from_raw_os_error(code));
    }
    let mut startup = STARTUPINFOEXW::default();
    startup.StartupInfo = STARTUPINFOW {
        cb: std::mem::size_of::<STARTUPINFOEXW>() as u32,
        dwFlags: STARTF_USESTDHANDLES,
        hStdInput: stdin,
        hStdOutput: output,
        hStdError: output,
        ..Default::default()
    };
    startup.lpAttributeList = attribute_list;

    let program_wide = wide(program.as_os_str());
    let mut line_wide: Vec<u16> = command_line(program, args)
        .encode_utf16()
        .chain(std::iter::once(0))
        .collect();
    let env_block = if envs.is_empty() { Vec::new() } else { environment_block(envs) };
    let mut flags = EXTENDED_STARTUPINFO_PRESENT;
    if hide_window {
        flags |= CREATE_NO_WINDOW;
    }
    let environment = if env_block.is_empty() {
        None
    } else {
        flags |= CREATE_UNICODE_ENVIRONMENT;
        Some(env_block.as_ptr() as *const core::ffi::c_void)
    };
    let mut info = PROCESS_INFORMATION::default();
    let created = CreateProcessW(
        PCWSTR(program_wide.as_ptr()),
        windows::core::PWSTR(line_wide.as_mut_ptr()),
        None,
        None,
        true,
        flags,
        environment,
        PCWSTR(std::ptr::null()),
        &startup.StartupInfo,
        &mut info,
    );
    DeleteProcThreadAttributeList(attribute_list);
    created.map_err(|error| io::Error::from_raw_os_error(error.code().0))?;
    let _ = CloseHandle(info.hThread);
    Ok(Child { process: info.hProcess })
}
