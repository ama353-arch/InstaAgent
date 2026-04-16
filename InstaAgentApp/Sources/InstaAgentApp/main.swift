import AppKit
import SwiftUI

// MARK: - App Delegate
class AppDelegate: NSObject, NSApplicationDelegate {
    var statusItem: NSStatusItem!
    var popover: NSPopover!

    func applicationWillFinishLaunching(_ notification: Notification) {
        dbg("[InstaAgent] applicationWillFinishLaunching")
        NSApp.setActivationPolicy(.accessory)
    }

    func applicationDidFinishLaunching(_ notification: Notification) {
        dbg("[InstaAgent] applicationDidFinishLaunching — bundle: \(Bundle.main.bundlePath)")

        // Build the popover
        popover = NSPopover()
        popover.contentSize = NSSize(width: 350, height: 500)
        popover.behavior = .transient
        popover.animates = true
        popover.contentViewController = NSHostingController(rootView: PopoverView())

        // Build the status bar item on next run loop tick
        DispatchQueue.main.async {
            dbg("[InstaAgent] creating status item")
            self.statusItem = NSStatusBar.system.statusItem(withLength: NSStatusItem.squareLength)
            dbg("[InstaAgent] status item created: \(String(describing: self.statusItem))")

            guard let button = self.statusItem.button else {
                dbg("[InstaAgent] ERROR: no button on status item")
                return
            }

            if let img = NSImage(systemSymbolName: "brain.head.profile",
                                 accessibilityDescription: "InstaAgent") {
                img.isTemplate = true
                button.image = img
                dbg("[InstaAgent] SF Symbol image set")
            } else {
                button.title = "IA"
                dbg("[InstaAgent] SF Symbol unavailable, using title fallback")
            }

            button.action = #selector(self.togglePopover(_:))
            button.target = self
            dbg("[InstaAgent] status item fully configured")
        }
    }

    @objc func togglePopover(_ sender: AnyObject?) {
        guard let button = statusItem.button else { return }
        if popover.isShown {
            popover.performClose(sender)
        } else {
            popover.show(relativeTo: button.bounds, of: button, preferredEdge: .minY)
            popover.contentViewController?.view.window?.makeKey()
        }
    }
}

// MARK: - Recent Item Model
struct RecentItem: Identifiable {
    let id = UUID()
    let url: String
    let status: String
    let timestamp: String
}

// MARK: - Popover SwiftUI View
struct PopoverView: View {
    @State private var urlText: String = ""
    @State private var isProcessing: Bool = false
    @State private var statusMessage: String = ""
    @State private var recentItems: [RecentItem] = [
        RecentItem(url: "instagram.com/p/ABC123", status: "Done", timestamp: "2m ago"),
        RecentItem(url: "instagram.com/reel/XYZ789", status: "Done", timestamp: "15m ago"),
        RecentItem(url: "instagram.com/p/DEF456", status: "Failed", timestamp: "1h ago"),
    ]

    var body: some View {
        ZStack {
            VisualEffectView(material: .hudWindow, blendingMode: .behindWindow)
                .ignoresSafeArea()

            VStack(alignment: .leading, spacing: 0) {
                // Header
                HStack {
                    Image(systemName: "brain.head.profile")
                        .font(.system(size: 18, weight: .semibold))
                        .foregroundColor(.accentColor)
                    Text("InstaAgent")
                        .font(.system(size: 16, weight: .bold))
                    Spacer()
                    Button(action: openDashboard) {
                        Label("Dashboard", systemImage: "rectangle.on.rectangle")
                            .font(.system(size: 11))
                    }
                    .buttonStyle(.bordered)
                    .controlSize(.small)
                }
                .padding(.horizontal, 16)
                .padding(.top, 16)
                .padding(.bottom, 12)

                Divider()

                // URL Input Section
                VStack(alignment: .leading, spacing: 8) {
                    Text("Instagram URL")
                        .font(.system(size: 11, weight: .semibold))
                        .foregroundColor(.secondary)
                        .padding(.horizontal, 16)

                    HStack(spacing: 8) {
                        TextField("https://instagram.com/p/...", text: $urlText)
                            .textFieldStyle(.roundedBorder)
                            .font(.system(size: 12))

                        Button(action: processURL) {
                            if isProcessing {
                                ProgressView()
                                    .controlSize(.small)
                                    .frame(width: 16, height: 16)
                            } else {
                                Text("Run")
                                    .font(.system(size: 12, weight: .semibold))
                            }
                        }
                        .buttonStyle(.borderedProminent)
                        .disabled(urlText.trimmingCharacters(in: .whitespaces).isEmpty || isProcessing)
                        .frame(width: 48)
                    }
                    .padding(.horizontal, 16)

                    if !statusMessage.isEmpty {
                        Text(statusMessage)
                            .font(.system(size: 11))
                            .foregroundColor(statusMessage.contains("Error") ? .red : .green)
                            .padding(.horizontal, 16)
                            .transition(.opacity)
                    }
                }
                .padding(.vertical, 12)

                Divider()

                // Recent Items
                VStack(alignment: .leading, spacing: 6) {
                    HStack {
                        Text("Recent")
                            .font(.system(size: 11, weight: .semibold))
                            .foregroundColor(.secondary)
                        Spacer()
                        Text("\(recentItems.count) items")
                            .font(.system(size: 10))
                            .foregroundColor(.secondary.opacity(0.7))
                    }
                    .padding(.horizontal, 16)
                    .padding(.top, 10)

                    ScrollView {
                        LazyVStack(spacing: 4) {
                            ForEach(recentItems) { item in
                                RecentItemRow(item: item)
                            }
                        }
                        .padding(.horizontal, 12)
                        .padding(.bottom, 8)
                    }
                }

                Spacer(minLength: 0)

                Divider()

                // Footer
                HStack {
                    Circle()
                        .fill(Color.green)
                        .frame(width: 6, height: 6)
                    Text("InstaAgent v0.2")
                        .font(.system(size: 10))
                        .foregroundColor(.secondary)
                    Spacer()
                    Button("Quit") { NSApp.terminate(nil) }
                        .font(.system(size: 10))
                        .buttonStyle(.plain)
                        .foregroundColor(.secondary)
                }
                .padding(.horizontal, 16)
                .padding(.vertical, 8)
            }
        }
        .frame(width: 350, height: 500)
    }

    func processURL() {
        let url = urlText.trimmingCharacters(in: .whitespaces)
        guard !url.isEmpty else { return }
        isProcessing = true
        statusMessage = ""

        let process = Process()
        process.executableURL = URL(fileURLWithPath: "/usr/bin/python3")
        process.arguments = [
            NSString(string: "~/InstaAgent/instaagent/process_url.py").expandingTildeInPath,
            url
        ]
        let pipe = Pipe()
        process.standardOutput = pipe
        process.standardError = pipe
        process.terminationHandler = { proc in
            DispatchQueue.main.async {
                isProcessing = false
                if proc.terminationStatus == 0 {
                    statusMessage = "Processed successfully"
                    recentItems.insert(RecentItem(url: url, status: "Done", timestamp: "just now"), at: 0)
                    urlText = ""
                } else {
                    statusMessage = "Error: process failed (exit \(proc.terminationStatus))"
                }
            }
        }
        do { try process.run() } catch {
            isProcessing = false
            statusMessage = "Error: \(error.localizedDescription)"
        }
    }

    func openDashboard() {
        if let url = URL(string: "http://localhost:5757") {
            NSWorkspace.shared.open(url)
        }
    }
}

// MARK: - Recent Item Row
struct RecentItemRow: View {
    let item: RecentItem

    var body: some View {
        HStack(spacing: 8) {
            Image(systemName: item.status == "Done" ? "checkmark.circle.fill" : "xmark.circle.fill")
                .font(.system(size: 12))
                .foregroundColor(item.status == "Done" ? .green : .red)

            VStack(alignment: .leading, spacing: 1) {
                Text(item.url)
                    .font(.system(size: 11, weight: .medium))
                    .lineLimit(1)
                    .truncationMode(.middle)
                Text(item.timestamp)
                    .font(.system(size: 10))
                    .foregroundColor(.secondary)
            }

            Spacer()

            Text(item.status)
                .font(.system(size: 10, weight: .semibold))
                .foregroundColor(item.status == "Done" ? .green : .red)
                .padding(.horizontal, 6)
                .padding(.vertical, 2)
                .background(
                    RoundedRectangle(cornerRadius: 4)
                        .fill(item.status == "Done" ? Color.green.opacity(0.12) : Color.red.opacity(0.12))
                )
        }
        .padding(.horizontal, 8)
        .padding(.vertical, 6)
        .background(RoundedRectangle(cornerRadius: 8).fill(Color.primary.opacity(0.04)))
    }
}

// MARK: - Visual Effect View
struct VisualEffectView: NSViewRepresentable {
    let material: NSVisualEffectView.Material
    let blendingMode: NSVisualEffectView.BlendingMode

    func makeNSView(context: Context) -> NSVisualEffectView {
        let v = NSVisualEffectView()
        v.material = material
        v.blendingMode = blendingMode
        v.state = .active
        return v
    }

    func updateNSView(_ nsView: NSVisualEffectView, context: Context) {
        nsView.material = material
        nsView.blendingMode = blendingMode
    }
}

// MARK: - Debug logger (bypasses Swift stdout buffering)
func dbg(_ msg: String) {
    let line = msg + "\n"
    FileHandle.standardError.write(Data(line.utf8))
    if let data = line.data(using: .utf8) {
        let url = URL(fileURLWithPath: "/tmp/instaagent_debug.log")
        if FileManager.default.fileExists(atPath: url.path) {
            if let fh = try? FileHandle(forWritingTo: url) {
                fh.seekToEndOfFile()
                fh.write(data)
                fh.closeFile()
            }
        } else {
            try? data.write(to: url)
        }
    }
}

// MARK: - Entry Point
try? "".write(toFile: "/tmp/instaagent_debug.log", atomically: true, encoding: .utf8)  // reset log
dbg("[InstaAgent] process started, pid=\(ProcessInfo.processInfo.processIdentifier)")
dbg("[InstaAgent] calling NSApplication.shared...")
let app = NSApplication.shared
dbg("[InstaAgent] NSApplication.shared OK")
let delegate = AppDelegate()
app.delegate = delegate
dbg("[InstaAgent] delegate set, calling app.run()...")
app.run()
dbg("[InstaAgent] app.run() returned")
