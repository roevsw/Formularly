//! The macOS menu bar of the window host.
//!
//! macOS sends Cmd+V, Cmd+A and the other editing keys to a text field through
//! the application's Edit menu, so without a menu they do nothing. The Edit
//! commands first go to the page, because the equation editor and the
//! calculator have commands of their own; when the page does not take the key,
//! the standard AppKit action runs. Close and Quit use the page's commands,
//! which ask to save unsaved work.

use objc2::rc::Retained;
use objc2::runtime::{AnyObject, Sel};
use objc2::{define_class, msg_send, sel, ClassType, DefinedClass, MainThreadMarker, MainThreadOnly};
use objc2_app_kit::{NSApplication, NSEventModifierFlags, NSMenu, NSMenuItem, NSPanel};
use objc2_foundation::{NSObject, NSObjectProtocol, NSString};

/// A menu command the window host answers.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum MenuCommand {
    Undo,
    Redo,
    Cut,
    Copy,
    Paste,
    SelectAll,
    Close,
    Quit,
}

const COMMANDS: [MenuCommand; 8] = [
    MenuCommand::Undo,
    MenuCommand::Redo,
    MenuCommand::Cut,
    MenuCommand::Copy,
    MenuCommand::Paste,
    MenuCommand::SelectAll,
    MenuCommand::Close,
    MenuCommand::Quit,
];

impl MenuCommand {
    fn from_tag(tag: isize) -> Option<Self> {
        usize::try_from(tag).ok().and_then(|index| COMMANDS.get(index).copied())
    }

    fn tag(self) -> isize {
        COMMANDS.iter().position(|command| *command == self).unwrap_or(0) as isize
    }

    /// Letter and Shift state of the key, always with Cmd.
    fn key(self) -> (char, bool) {
        match self {
            MenuCommand::Undo => ('z', false),
            MenuCommand::Redo => ('z', true),
            MenuCommand::Cut => ('x', false),
            MenuCommand::Copy => ('c', false),
            MenuCommand::Paste => ('v', false),
            MenuCommand::SelectAll => ('a', false),
            MenuCommand::Close => ('w', false),
            MenuCommand::Quit => ('q', false),
        }
    }

    /// The standard action of a text field; none for Close and Quit.
    fn native_action(self) -> Option<Sel> {
        match self {
            MenuCommand::Undo => Some(sel!(undo:)),
            MenuCommand::Redo => Some(sel!(redo:)),
            MenuCommand::Cut => Some(sel!(cut:)),
            MenuCommand::Copy => Some(sel!(copy:)),
            MenuCommand::Paste => Some(sel!(paste:)),
            MenuCommand::SelectAll => Some(sel!(selectAll:)),
            MenuCommand::Close | MenuCommand::Quit => None,
        }
    }

    /// Script that offers the command to the page. Its value is `true` when
    /// the page took the command. With nothing focused and no text selected,
    /// an edit goes to the equation on screen.
    pub fn page_script(self) -> String {
        match self {
            MenuCommand::Close => page_command_script("closeDocument"),
            MenuCommand::Quit => page_command_script("exitApplication"),
            _ => {
                let (letter, shift) = self.key();
                let key = if shift { letter.to_ascii_uppercase() } else { letter };
                let code = letter.to_ascii_uppercase();
                format!(
                    "(function () {{ let target = document.activeElement || document.body; if (!target) return false; \
                     const editor = document.getElementById('equation-editor'); \
                     if (target === document.body && editor && editor.offsetParent && window.getSelection().isCollapsed) {{ \
                     editor.focus(); target = editor; }} \
                     return !target.dispatchEvent(new KeyboardEvent('keydown', {{ key: '{key}', code: 'Key{code}', \
                     metaKey: true, shiftKey: {shift}, bubbles: true, cancelable: true, composed: true }})); }})()"
                )
            }
        }
    }
}

/// Script that runs a command of the page. Its value is `true` when the page
/// has the command, and something else while the page is not loaded.
pub fn page_command_script(name: &str) -> String {
    format!(
        "(function () {{ const app = window.Formularly; \
         if (!app || typeof app.{name} !== 'function') return false; app.{name}(); return true; }})()"
    )
}

/// Run the standard AppKit action in whatever has the keyboard.
pub fn perform_native(command: MenuCommand) {
    let (Some(action), Some(mtm)) = (command.native_action(), MainThreadMarker::new()) else { return };
    let app = NSApplication::sharedApplication(mtm);
    let _: bool = unsafe {
        msg_send![&*app, sendAction: action, to: std::ptr::null::<AnyObject>(), from: std::ptr::null::<AnyObject>()]
    };
}

pub struct MenuTargetIvars {
    send: Box<dyn Fn(MenuCommand)>,
}

define_class!(
    #[unsafe(super(NSObject))]
    #[thread_kind = MainThreadOnly]
    #[ivars = MenuTargetIvars]
    pub struct MenuTarget;

    impl MenuTarget {
        #[unsafe(method(formularlyMenuCommand:))]
        fn menu_command(&self, sender: &NSMenuItem) {
            let Some(command) = MenuCommand::from_tag(sender.tag()) else { return };
            let app = NSApplication::sharedApplication(self.mtm());
            // An open or save dialog owns the keyboard: its own text field
            // gets the edit, and the window behind it stays as it is.
            let in_dialog = app.keyWindow().is_some_and(|window| window.isKindOfClass(NSPanel::class()));
            if in_dialog {
                perform_native(command);
            } else {
                (self.ivars().send)(command);
            }
        }
    }

    unsafe impl NSObjectProtocol for MenuTarget {}
);

impl MenuTarget {
    fn new(mtm: MainThreadMarker, send: Box<dyn Fn(MenuCommand)>) -> Retained<Self> {
        let target = Self::alloc(mtm).set_ivars(MenuTargetIvars { send });
        unsafe { msg_send![super(target), init] }
    }
}

fn submenu(mtm: MainThreadMarker, bar: &NSMenu, title: &str) -> Retained<NSMenu> {
    let title = NSString::from_str(title);
    let menu = NSMenu::initWithTitle(NSMenu::alloc(mtm), &title);
    let item = NSMenuItem::new(mtm);
    item.setTitle(&title);
    item.setSubmenu(Some(&menu));
    bar.addItem(&item);
    menu
}

fn add_item(menu: &NSMenu, title: &str, action: Sel, key: &str, modifiers: NSEventModifierFlags) -> Retained<NSMenuItem> {
    let item = unsafe {
        menu.addItemWithTitle_action_keyEquivalent(&NSString::from_str(title), Some(action), &NSString::from_str(key))
    };
    item.setKeyEquivalentModifierMask(modifiers);
    item
}

fn add_command(menu: &NSMenu, target: &MenuTarget, title: &str, command: MenuCommand) {
    let (letter, shift) = command.key();
    let mut modifiers = NSEventModifierFlags::Command;
    if shift {
        modifiers |= NSEventModifierFlags::Shift;
    }
    let item = add_item(menu, title, sel!(formularlyMenuCommand:), &letter.to_string(), modifiers);
    item.setTag(command.tag());
    unsafe { item.setTarget(Some(target)) };
}

/// Install the menu bar. The menu items do not keep their target alive, so the
/// caller holds the returned object for as long as the program runs.
pub fn install(send: Box<dyn Fn(MenuCommand)>) -> Option<Retained<MenuTarget>> {
    let mtm = MainThreadMarker::new()?;
    let app = NSApplication::sharedApplication(mtm);
    let target = MenuTarget::new(mtm, send);
    let command = NSEventModifierFlags::Command;
    let bar = NSMenu::new(mtm);

    let application = submenu(mtm, &bar, "Formularly");
    add_item(&application, "About Formularly", sel!(orderFrontStandardAboutPanel:), "", command);
    application.addItem(&NSMenuItem::separatorItem(mtm));
    // Cmd+H starts a superscript in the editor, so Hide shows no key.
    add_item(&application, "Hide Formularly", sel!(hide:), "", command);
    add_item(&application, "Hide Others", sel!(hideOtherApplications:), "h", command | NSEventModifierFlags::Option);
    add_item(&application, "Show All", sel!(unhideAllApplications:), "", command);
    application.addItem(&NSMenuItem::separatorItem(mtm));
    add_command(&application, &target, "Quit Formularly", MenuCommand::Quit);

    let edit = submenu(mtm, &bar, "Edit");
    add_command(&edit, &target, "Undo", MenuCommand::Undo);
    add_command(&edit, &target, "Redo", MenuCommand::Redo);
    edit.addItem(&NSMenuItem::separatorItem(mtm));
    add_command(&edit, &target, "Cut", MenuCommand::Cut);
    add_command(&edit, &target, "Copy", MenuCommand::Copy);
    add_command(&edit, &target, "Paste", MenuCommand::Paste);
    add_command(&edit, &target, "Select All", MenuCommand::SelectAll);

    let window = submenu(mtm, &bar, "Window");
    add_item(&window, "Minimize", sel!(performMiniaturize:), "m", command);
    add_item(&window, "Zoom", sel!(performZoom:), "", command);
    window.addItem(&NSMenuItem::separatorItem(mtm));
    add_command(&window, &target, "Close", MenuCommand::Close);
    window.addItem(&NSMenuItem::separatorItem(mtm));
    add_item(&window, "Bring All to Front", sel!(arrangeInFront:), "", command);

    app.setMainMenu(Some(&bar));
    app.setWindowsMenu(Some(&window));
    Some(target)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn every_command_keeps_its_menu_tag() {
        for command in COMMANDS {
            assert_eq!(MenuCommand::from_tag(command.tag()), Some(command));
        }
        assert_eq!(MenuCommand::from_tag(-1), None);
        assert_eq!(MenuCommand::from_tag(COMMANDS.len() as isize), None);
    }

    #[test]
    fn edit_commands_are_offered_to_the_page_as_keys() {
        let paste = MenuCommand::Paste.page_script();
        assert!(paste.contains("key: 'v', code: 'KeyV', metaKey: true, shiftKey: false"), "{paste}");
        let redo = MenuCommand::Redo.page_script();
        assert!(redo.contains("key: 'Z', code: 'KeyZ', metaKey: true, shiftKey: true"), "{redo}");
        assert!(MenuCommand::Undo.native_action().is_some());
    }

    #[test]
    fn close_and_quit_use_the_page_commands_that_ask_to_save() {
        assert!(MenuCommand::Close.page_script().contains("app.closeDocument()"));
        assert!(MenuCommand::Quit.page_script().contains("app.exitApplication()"));
        assert!(MenuCommand::Close.native_action().is_none());
        assert!(MenuCommand::Quit.native_action().is_none());
    }
}
