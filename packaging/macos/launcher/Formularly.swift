// Native AppKit entry point for Formularly.app. LaunchServices delivers
// formularly:// links and equation documents to this delegate; they are handed
// to the bundled formularly-open helper, which forwards them to the running
// instance. Starting the application without a document starts the bundled
// formularly executable, which serves the web interface. Started from a
// terminal with a command or option (`--version`, `serve --port 8000`), the
// launcher becomes the formularly executable, so output, Ctrl+C and the exit
// code are those of the command.
//
// Build with:
//   swiftc -O -framework AppKit -o Contents/MacOS/Formularly Formularly.swift
import AppKit
import Foundation

final class Launcher: NSObject, NSApplicationDelegate {
    private var forwarded = false
    private let fileManager = FileManager.default

    private func auxiliary(_ name: String) -> URL? {
        if let url = Bundle.main.url(forAuxiliaryExecutable: name) {
            return url
        }
        let fallback = Bundle.main.bundleURL
            .appendingPathComponent("Contents/MacOS")
            .appendingPathComponent(name)
        return fileManager.isExecutableFile(atPath: fallback.path) ? fallback : nil
    }

    private func childEnvironment() -> [String: String] {
        var env = ProcessInfo.processInfo.environment
        if env["FORMULARLY_ROOT"] == nil, let resources = Bundle.main.resourceURL {
            env["FORMULARLY_ROOT"] = resources.path
        }
        return env
    }

    private func run(_ executable: URL, _ arguments: [String]) {
        let process = Process()
        process.executableURL = executable
        process.arguments = arguments
        process.environment = childEnvironment()
        do {
            try process.run()
        } catch {
            NSLog("Formularly could not start %@: %@", executable.path, String(describing: error))
        }
    }

    private func forward(_ url: URL) {
        guard let scheme = url.scheme?.lowercased() else { return }
        forwarded = true
        if scheme == "file" {
            openFile(url.path)
            return
        }
        guard scheme == "formularly" else {
            NSLog("Formularly ignored unsupported URL scheme: %@", url.scheme ?? "(none)")
            return
        }
        guard url.absoluteString.count <= 4096 else { return }
        if let helper = auxiliary("formularly-open") {
            run(helper, ["open", url.absoluteString])
        } else if let binary = auxiliary("formularly-bin") {
            run(binary, ["open", url.absoluteString])
        }
    }

    private func openFile(_ path: String) {
        forwarded = true
        let ext = URL(fileURLWithPath: path).pathExtension.lowercased()
        guard ext == "eqe" || ext == "fqeq" else { return }
        if let helper = auxiliary("formularly-open") {
            run(helper, ["open-file", path])
        } else if let binary = auxiliary("formularly-bin") {
            run(binary, ["open-file", path])
        }
    }

    private func finish() {
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.2) {
            NSApp.terminate(nil)
        }
    }

    func applicationDidFinishLaunching(_ notification: Notification) {
        NSAppleEventManager.shared().setEventHandler(
            self,
            andSelector: #selector(handleGetURL(_:withReplyEvent:)),
            forEventClass: AEEventClass(kInternetEventClass),
            andEventID: AEEventID(kAEGetURL)
        )
        let arguments = launchArguments
        if arguments.isEmpty {
            DispatchQueue.main.asyncAfter(deadline: .now() + 0.3) { [weak self] in
                guard let self = self, !self.forwarded else { return }
                if let binary = self.auxiliary("formularly-bin") {
                    self.run(binary, [])
                }
                self.finish()
            }
            return
        }
        for argument in arguments {
            if argument.lowercased().hasPrefix("formularly:"), let url = URL(string: argument) {
                forward(url)
            } else if fileManager.fileExists(atPath: argument) {
                openFile(argument)
            } else if let helper = auxiliary("formularly-open") {
                forwarded = true
                run(helper, ["open", argument])
            }
        }
        finish()
    }

    @objc func handleGetURL(_ event: NSAppleEventDescriptor, withReplyEvent reply: NSAppleEventDescriptor) {
        guard let value = event.paramDescriptor(forKeyword: keyDirectObject)?.stringValue,
              let url = URL(string: value) else { return }
        forward(url)
    }

    func application(_ application: NSApplication, open urls: [URL]) {
        for url in urls {
            forward(url)
        }
        if forwarded {
            finish()
        }
    }

    func application(_ sender: NSApplication, openFile filename: String) -> Bool {
        openFile(filename)
        if forwarded {
            finish()
        }
        return forwarded
    }
}

/// Command-line arguments without the ones macOS adds for itself
/// (`-psn_…`, and `-NS…`/`-Apple…` settings with their value).
func userArguments(_ all: [String]) -> [String] {
    var kept: [String] = []
    var skipValue = false
    for argument in all {
        if skipValue {
            skipValue = false
        } else if argument.hasPrefix("-NS") || argument.hasPrefix("-Apple") {
            skipValue = true
        } else if !argument.hasPrefix("-psn_") {
            kept.append(argument)
        }
    }
    return kept
}

/// True for everything except a formularly:// link or an equation document,
/// which the delegate forwards.
func isCommand(_ arguments: [String]) -> Bool {
    guard let first = arguments.first else { return false }
    if first.lowercased().hasPrefix("formularly:") { return false }
    let ext = URL(fileURLWithPath: first).pathExtension.lowercased()
    return !((ext == "eqe" || ext == "fqeq") && FileManager.default.fileExists(atPath: first))
}

/// Replace this process with the bundled formularly executable.
func runCommand(_ arguments: [String]) -> Never {
    guard let binary = Bundle.main.url(forAuxiliaryExecutable: "formularly-bin") else {
        FileHandle.standardError.write(Data("Formularly: formularly-bin was not found in the application\n".utf8))
        exit(1)
    }
    if let resources = Bundle.main.resourceURL {
        setenv("FORMULARLY_ROOT", resources.path, 0)
    }
    var argv: [UnsafeMutablePointer<CChar>?] = ([binary.path] + arguments).map { strdup($0) }
    argv.append(nil)
    execv(binary.path, argv)
    FileHandle.standardError.write(Data("Formularly: could not start \(binary.path): \(String(cString: strerror(errno)))\n".utf8))
    exit(1)
}

let launchArguments = userArguments(Array(CommandLine.arguments.dropFirst()))
if isCommand(launchArguments) {
    runCommand(launchArguments)
}

let application = NSApplication.shared
let launcher = Launcher()
application.delegate = launcher
application.setActivationPolicy(.prohibited)
application.run()
