// The menu bar app of RAM Queue. It draws what `ramq --json` prints and changes nothing in the queue.
//   RAMQueue                      run in the menu bar
//   RAMQueue --render out.png     draw one line of JSON from the standard input as a picture, for tests
import AppKit
import SwiftUI
import UserNotifications

struct Snapshot: Decodable {
    struct Part: Decodable { let name, text: String; let share: Double }
    struct Warning: Decodable { let name, repo, note, place: String }
    struct Running: Decodable, Identifiable { let id, name, repo, note: String; let gb: Double; let share: Double? }
    struct Waiting: Decodable, Identifiable { let id, name, repo, note, place: String }
    struct Recent: Decodable, Identifiable { let id, kind, name, repo, note, ago: String; let at: Double }
    let state, title, free: String
    let parts: [Part]
    let warning: Warning?
    let running: [Running]
    let waiting: [Waiting]
    let recent: [Recent]
    let `guard`: Bool
}

// MARK: - The list under the icon

struct Row<Below: View>: View {
    let icon: String, color: Color, name: String, repo: String, right: String
    @ViewBuilder let below: Below

    var body: some View {
        HStack(alignment: .firstTextBaseline, spacing: 9) {
            Image(systemName: icon).foregroundStyle(color).frame(width: 16).accessibilityHidden(true)
            VStack(alignment: .leading, spacing: 3) {
                HStack(alignment: .firstTextBaseline, spacing: 5) {
                    Text(name).layoutPriority(1)
                    Text(repo).foregroundStyle(.secondary).truncationMode(.middle)
                    Spacer(minLength: 8)
                    Text(right).font(.caption).foregroundStyle(.secondary).monospacedDigit().layoutPriority(1)
                }
                below.font(.caption).foregroundStyle(.secondary).monospacedDigit()
            }
        }
        .lineLimit(1)
        .padding(.vertical, 8)
        .accessibilityElement(children: .combine)
        Divider()
    }
}

struct QueueView: View {
    let snapshot: Snapshot?
    let close: () -> Void
    private let colors: [Color] = [.gray, .blue, .purple]
    private let most = 6

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            if let s = snapshot { content(s) } else {
                Text("No data from the queue. Trying again.").foregroundStyle(.secondary).padding(.bottom, 10)
                Divider()
            }
            HStack {
                if let s = snapshot {
                    Label(s.guard ? "Dev server guard is on" : "Dev server guard is off",
                          systemImage: s.guard ? "checkmark.shield" : "shield.slash")
                        .foregroundStyle(.secondary)
                }
                Spacer()
                Button("Quit", action: close).controlSize(.small)
            }
            .font(.caption)
            .padding(.top, 10)
        }
        .font(.system(size: 13))
        .padding(14)
        .frame(width: 360)
        .fixedSize(horizontal: false, vertical: true)
    }

    @ViewBuilder private func content(_ s: Snapshot) -> some View {
        HStack(alignment: .firstTextBaseline) {
            Text("Memory").fontWeight(.semibold)
            Spacer()
            Text(s.free).foregroundStyle(.secondary).monospacedDigit()
        }
        GeometryReader { box in
            HStack(spacing: 0) {
                ForEach(s.parts.indices, id: \.self) { i in
                    colors[i % colors.count].frame(width: box.size.width * min(1, max(0, s.parts[i].share)))
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
        }
        .frame(height: 12)
        .background(Color.primary.opacity(0.1))
        .clipShape(RoundedRectangle(cornerRadius: 4))
        .padding(.vertical, 9)
        .accessibilityHidden(true)
        HStack(alignment: .top) {
            ForEach(s.parts.indices, id: \.self) { i in
                HStack(alignment: .firstTextBaseline, spacing: 5) {
                    RoundedRectangle(cornerRadius: 2).fill(colors[i % colors.count]).frame(width: 8, height: 8)
                    VStack(alignment: .leading, spacing: 1) {
                        Text(s.parts[i].name).foregroundStyle(.secondary)
                        Text(s.parts[i].text).monospacedDigit()
                    }
                }
                .frame(maxWidth: .infinity, alignment: .leading)
                .accessibilityElement(children: .combine)
            }
        }
        .font(.caption)
        .padding(.bottom, 11)
        Divider()
        if let w = s.warning {
            Row(icon: "exclamationmark.triangle.fill", color: .red, name: w.name, repo: w.repo, right: w.place) { Text(w.note) }
        }
        ForEach(s.running) { r in
            Row(icon: "play.fill", color: .blue, name: r.name, repo: r.repo, right: r.note) {
                if let share = r.share {
                    GeometryReader { box in
                        Capsule().fill(Color.primary.opacity(0.12))
                        Capsule().fill(Color.blue).frame(width: box.size.width * share)
                    }
                    .frame(height: 4)
                    .accessibilityHidden(true)
                }
            }
        }
        ForEach(s.waiting.prefix(most)) { r in
            Row(icon: "clock", color: .orange, name: r.name, repo: r.repo, right: r.place) { Text(r.note) }
        }
        if s.waiting.count > most {
            Text("\(s.waiting.count - most) more waiting").foregroundStyle(.secondary).padding(.vertical, 8)
            Divider()
        }
        if s.warning == nil && s.running.isEmpty && s.waiting.isEmpty {
            if s.recent.isEmpty {
                Text("Nothing is running or waiting.").foregroundStyle(.secondary).padding(.vertical, 10)
                Divider()
            }
            ForEach(s.recent.prefix(3)) { r in
                Row(icon: ["ok": "checkmark", "error": "exclamationmark.circle"][r.kind] ?? "xmark.octagon.fill",
                    color: ["ok": .green, "error": .orange][r.kind] ?? .red,
                    name: r.name, repo: r.repo, right: r.ago) { Text(r.note) }
            }
        }
    }
}

// MARK: - The icon

/// Yellow and red states are drawn as a filled label, because the menu bar takes the color of the wallpaper.
func pill(_ title: String, state: String) -> NSImage {
    let back: NSColor = state == "critical" ? .systemRed : .systemYellow
    let front: NSColor = state == "critical" ? .white : .black
    let text = NSAttributedString(string: title, attributes: [
        .font: NSFont.monospacedDigitSystemFont(ofSize: 12, weight: .semibold), .foregroundColor: front])
    let symbol = NSImage(systemSymbolName: state == "critical" ? "exclamationmark.triangle.fill" : "clock.fill",
                         accessibilityDescription: nil)?
        .withSymbolConfiguration(.init(pointSize: 11, weight: .semibold).applying(.init(paletteColors: [front])))
    let icon = symbol?.size ?? .zero, words = text.size()
    let size = NSSize(width: ceil(8 + icon.width + 4 + words.width + 8), height: 18)
    let image = NSImage(size: size, flipped: false) { box in
        back.setFill()
        NSBezierPath(roundedRect: box, xRadius: 5, yRadius: 5).fill()
        symbol?.draw(in: NSRect(x: 8, y: (box.height - icon.height) / 2, width: icon.width, height: icon.height))
        text.draw(at: NSPoint(x: 12 + icon.width, y: (box.height - words.height) / 2))
        return true
    }
    image.isTemplate = false
    return image
}

final class Model: ObservableObject {
    @Published var snapshot: Snapshot?
}

struct LiveView: View {
    @ObservedObject var model: Model
    let close: () -> Void
    var body: some View { QueueView(snapshot: model.snapshot, close: close) }
}

final class App: NSObject, NSApplicationDelegate, UNUserNotificationCenterDelegate {
    private let model = Model()
    private let popover = NSPopover()
    private lazy var item = NSStatusBar.system.statusItem(withLength: NSStatusItem.variableLength)
    private let started = Date().timeIntervalSince1970
    private var source: Process?
    private var buffer = Data()
    private var lastData = Date()
    private var told = Set<String>()
    private var shown = ""

    func applicationDidFinishLaunching(_: Notification) {
        item.autosaveName = "ram-queue"
        item.button?.target = self
        item.button?.action = #selector(toggle)
        popover.behavior = .transient
        let host = NSHostingController(rootView: LiveView(model: model) { NSApp.terminate(nil) })
        host.sizingOptions = .preferredContentSize
        popover.contentViewController = host
        show(nil)
        let center = UNUserNotificationCenter.current()
        center.delegate = self
        if ProcessInfo.processInfo.environment["RAMQ_STATE"] == nil {  // tests use their own state and must not ask
            center.requestAuthorization(options: [.alert, .sound]) { allowed, error in
                NSLog("notifications allowed: %@ %@", allowed ? "yes" : "no", error?.localizedDescription ?? "")
            }
        }
        read()
        Timer.scheduledTimer(withTimeInterval: 5, repeats: true) { [weak self] _ in
            guard let self, Date().timeIntervalSince(self.lastData) > 10 else { return }
            self.show(nil)
        }
    }

    func applicationWillTerminate(_: Notification) {
        source?.terminationHandler = nil
        source?.terminate()
    }

    @objc private func toggle() {
        guard let button = item.button else { return }
        if popover.isShown { return popover.performClose(nil) }
        NSApp.activate(ignoringOtherApps: true)
        popover.show(relativeTo: button.bounds, of: button, preferredEdge: .minY)
        popover.contentViewController?.view.window?.makeKey()
    }

    private func read() {
        let process = Process(), pipe = Pipe()
        process.executableURL = URL(fileURLWithPath: ProcessInfo.processInfo.environment["RAMQ_BIN"]
            ?? NSHomeDirectory() + "/.ram-queue/ramq")
        process.arguments = ["--json"]
        process.standardInput = FileHandle.nullDevice
        process.standardOutput = pipe
        pipe.fileHandleForReading.readabilityHandler = { [weak self] handle in
            let data = handle.availableData
            if data.isEmpty { handle.readabilityHandler = nil } else { DispatchQueue.main.async { self?.take(data) } }
        }
        process.terminationHandler = { [weak self] _ in self?.again() }
        buffer.removeAll()
        source = process
        do { try process.run() } catch { NSLog("cannot start ramq: %@", error.localizedDescription); again() }
    }

    private func again() {
        DispatchQueue.main.asyncAfter(deadline: .now() + 3) { [weak self] in self?.read() }
    }

    private func take(_ data: Data) {
        buffer.append(data)
        while let end = buffer.firstIndex(of: 10) {
            let line = buffer[buffer.startIndex..<end]
            buffer.removeSubrange(buffer.startIndex...end)
            do {
                let snapshot = try JSONDecoder().decode(Snapshot.self, from: line)
                lastData = Date()
                show(snapshot)
                notify(snapshot)
            } catch { NSLog("cannot read a line from ramq: %@", String(describing: error)) }
        }
    }

    private func show(_ snapshot: Snapshot?) {
        model.snapshot = snapshot
        let state = snapshot?.state ?? "calm", title = snapshot?.title ?? "–"
        guard let button = item.button, shown != state + title else { return }
        shown = state + title
        if state == "calm" {
            button.image = NSImage(systemSymbolName: "square.stack.3d.up", accessibilityDescription: nil)
            button.imagePosition = .imageLeading
            button.font = .monospacedDigitSystemFont(ofSize: 12, weight: .regular)
            button.title = " " + title
        } else {
            button.title = ""
            button.imagePosition = .imageOnly
            button.image = pill(title, state: state)
        }
        button.setAccessibilityLabel("RAM Queue, available " + title)
        button.toolTip = "Available memory and the queue of heavy commands"
    }

    private func notify(_ snapshot: Snapshot) {
        for event in snapshot.recent where event.at > started && ["server", "gave_up"].contains(event.kind) {
            guard told.insert(event.id).inserted else { continue }
            let content = UNMutableNotificationContent()
            if event.kind == "server" {
                content.title = "Dev server stopped: \(event.repo)"
                content.body = "Memory was critically low. \(event.note). Start it again when you need it."
            } else {
                content.title = "\(event.name) did not run: \(event.repo)"
                content.body = "\(event.note) and there was not enough memory."
            }
            content.sound = .default
            UNUserNotificationCenter.current().add(UNNotificationRequest(identifier: event.id, content: content, trigger: nil)) {
                NSLog("notification for %@: %@", event.kind, $0?.localizedDescription ?? "sent")
            }
        }
    }

    func userNotificationCenter(_: UNUserNotificationCenter, willPresent _: UNNotification) async -> UNNotificationPresentationOptions {
        [.banner, .list, .sound]
    }
}

// MARK: - Start

func render(to path: String) -> Bool {
    guard let line = readLine(), let snapshot = try? JSONDecoder().decode(Snapshot.self, from: Data(line.utf8)) else { return false }
    let dark = NSAppearance(named: CommandLine.arguments.contains("--light") ? .aqua : .darkAqua)
    let label = snapshot.state == "calm" ? nil : pill(snapshot.title, state: snapshot.state)
    let view = NSHostingView(rootView: VStack(alignment: .trailing, spacing: 6) {
        if let label { Image(nsImage: label) } else { Text(Image(systemName: "square.stack.3d.up")) + Text(" " + snapshot.title) }
        QueueView(snapshot: snapshot) {}
    }.padding(8).background(Color(nsColor: .windowBackgroundColor)))
    let window = NSWindow(contentRect: .zero, styleMask: .borderless, backing: .buffered, defer: false)
    window.appearance = dark
    window.contentView = view
    window.setContentSize(view.fittingSize)
    view.layoutSubtreeIfNeeded()
    RunLoop.main.run(until: Date().addingTimeInterval(0.3))
    guard let bitmap = view.bitmapImageRepForCachingDisplay(in: view.bounds) else { return false }
    view.cacheDisplay(in: view.bounds, to: bitmap)
    guard let png = bitmap.representation(using: .png, properties: [:]) else { return false }
    return (try? png.write(to: URL(fileURLWithPath: path))) != nil
}

let app = NSApplication.shared
app.setActivationPolicy(.accessory)
if let at = CommandLine.arguments.firstIndex(of: "--render"), at + 1 < CommandLine.arguments.count {
    exit(render(to: CommandLine.arguments[at + 1]) ? 0 : 1)
}
let delegate = App()
app.delegate = delegate
app.run()
