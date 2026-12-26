// The menu bar app of Holdup. It draws what `holdup --json` prints and changes nothing in the queue.
// Its Stop buttons run `holdup --stop`.
//   Holdup                      run in the menu bar
//   Holdup --render out.png     draw one line of JSON from the standard input as a picture, for tests
import AppKit
import SwiftUI
import UserNotifications

struct Snapshot: Decodable {
    struct Part: Decodable { let name: String; let share: Double }
    struct Warning: Decodable { let name, repo, note, place: String; let gb: Double? }
    struct Running: Decodable, Identifiable { let id, name, repo, note: String; let gb, holds: Double; let left, share: Double? }
    struct Waiting: Decodable, Identifiable { let id, name, repo, note, place: String; let gb: Double; let missing: Double?; let why: String? }
    struct Dev: Decodable, Identifiable { let id, name, repo, note: String; let gb: Double; let unused, close: Bool }
    struct Recent: Decodable, Identifiable { let id, kind, name, repo, note, ago: String; let at: Double }
    let state, title, free: String
    let swap: String?  // nil when nothing is in swap
    let swapping: Bool
    let total, available, room: Double
    let parts: [Part]
    let warning: Warning?
    let running: [Running]
    let waiting: [Waiting]
    let dev: [Dev]  // what should be closed comes first
    let recent: [Recent]
    let `guard`: Bool
}

func gb(_ n: Double) -> String { String(format: n < 9.95 ? "%.1f GB" : "%.0f GB", n) }

// MARK: - The colors

extension Color {
    init(_ hex: UInt32) {
        self.init(.sRGB, red: Double(hex >> 16 & 255) / 255, green: Double(hex >> 8 & 255) / 255, blue: Double(hex & 255) / 255)
    }
}

struct Palette {
    let card, well, chip, line, text, dim, green, amber, red: Color
    let commands: [Color]  // one for each running command
    let free, glow: Double

    static let dark = Palette(card: Color(0x1b1b1d), well: Color(0x0d0d0e), chip: Color(0x2c2c2f), line: Color(0x2a2a2d), text: Color(0xf0f0f1),
                              dim: Color(0x9d9da2), green: Color(0x3ecb95), amber: Color(0xffb13d), red: Color(0xff6a5e),
                              commands: [0x5cc3ff, 0x8a9bff, 0x58d6cf, 0x7fb2ff].map { Color($0) }, free: 0.12, glow: 0.38)
    static let light = Palette(card: Color(0xfdfdfd), well: Color(0xf1f2f4), chip: Color(0xebecef), line: Color(0xe6e7ea), text: Color(0x17181a),
                               dim: Color(0x62656b), green: Color(0x0a7a4e), amber: Color(0xa35800), red: Color(0xcc3027),
                               commands: [0x0a78cc, 0x5560d8, 0x0b8a84, 0x3a78d8].map { Color($0) }, free: 0.15, glow: 0)
}

// MARK: - The grid

/// Memory as 64 columns of dots. Every block starts at a new column, and "macOS" gets what the others leave.
struct Grid {
    struct Block {
        let names: [String]  // the longest one that fits is shown
        let color: Color
        let opacity: Double
        var columns: Int
        var command = false
        var colored = false  // the name has the color of the dots
        var share: Double?  // how far a command is, if that is known
    }
    static let columns = 64, rows = 14, step = 5.0
    let blocks: [Block]
    let need, ready: Int  // the columns that the next command needs, and how many of them it can have already

    init(_ s: Snapshot, hues: [String: Int], colors: Palette) {
        let size = { (gb: Double) in max(1, Int((gb / s.total * Double(Self.columns)).rounded())) }
        let target = s.warning.flatMap { w in w.gb.map { (name: w.name, gb: $0) } }
        let part = { (name: String) in (s.parts.first { $0.name == name }?.share ?? 0) * s.total }
        // What the guard is about to stop has a red block of its own.
        let others = s.dev.filter { $0.name != s.warning?.name || $0.repo != s.warning?.repo }, all = others.reduce(0) { $0 + $1.gb }
        let dev = max(0, part("Dev") - (target?.gb ?? 0))
        let closable = all > 0 ? dev * others.filter(\.close).reduce(0) { $0 + $1.gb } / all : 0

        var found = [Block(names: ["Apps"], color: colors.text, opacity: 0.42, columns: size(part("Apps")))]
        if dev - closable > 0.2 {
            found.append(Block(names: ["Dev processes", "Dev"], color: colors.text, opacity: 0.72, columns: size(dev - closable)))
        }
        if closable > 0.2 {  // amber, the same as in the list
            found.append(Block(names: ["To free up", "Dev"], color: colors.amber, opacity: 0.85, columns: size(closable), colored: true))
        }
        // What ends first is next to the free memory.
        for r in s.running.sorted(by: { ($0.left ?? .infinity, $0.id) > ($1.left ?? .infinity, $1.id) }) {
            found.append(Block(names: [r.name, String(r.name.prefix { $0 != " " })], color: colors.commands[(hues[r.id] ?? 0) % colors.commands.count],
                               opacity: 1, columns: size(r.holds), command: true, share: r.share))
        }
        if let target {
            found.append(Block(names: [target.name, "Dev"], color: colors.red, opacity: 1, columns: size(target.gb), command: true, share: 1))
        }
        if s.room > 0.2 { found.append(Block(names: ["Free"], color: colors.text, opacity: colors.free, columns: size(s.room))) }
        // Memory in swap counts too, so the blocks can be bigger than the grid.
        while found.reduce(0, { $0 + $1.columns }) >= Self.columns,
              let big = found.indices.max(by: { found[$0].columns < found[$1].columns }), found[big].columns > 1 {
            found[big].columns -= 1
        }
        let rest = max(0, Self.columns - found.reduce(0) { $0 + $1.columns })
        blocks = [Block(names: ["macOS"], color: colors.text, opacity: 0.24, columns: rest)] + found

        let next = s.waiting.first, missing = next?.missing ?? 0
        need = next.map { min(Self.columns, size($0.gb)) } ?? 0
        ready = missing < 0.05 ? need : max(0, min(need - 1, Int((((next?.gb ?? 0) - missing) / s.total * Double(Self.columns)).rounded())))
    }

    var height: Double { 18 + Double(Self.rows) * Self.step + (need > 0 ? 6 + 3 * Self.step : 0) }

    func draw(in canvas: GraphicsContext, colors: Palette, time: Double) {
        func dots(_ cells: [(Int, Int)], top: Double, size: Double = 3.4) -> Path {
            var path = Path()
            for (column, row) in cells {
                path.addEllipse(in: CGRect(x: (Double(column) + 0.5) * Self.step - size / 2, y: top + (Double(row) + 0.5) * Self.step - size / 2,
                                           width: size, height: size))
            }
            return path
        }
        var start = 0
        for block in blocks {
            let width = min(block.columns, Self.columns - start)
            for name in block.names {
                let label = canvas.resolve(Text(name).font(.system(size: 11)).foregroundStyle(block.command || block.colored ? block.color : colors.dim))
                guard label.measure(in: CGSize(width: 400, height: 20)).width <= Double(width) * Self.step - 3 else { continue }
                canvas.draw(label, at: CGPoint(x: Double(start) * Self.step + 0.8, y: -2), anchor: .topLeading)
                break
            }
            let cells = (0..<max(0, width)).flatMap { column in (0..<Self.rows).map { (start + column, $0) } }
            if block.command {
                // The part that is done is bright and moves a little. Without a usual time the whole block is half bright.
                let done = block.share.map { Int($0 * Double(cells.count)) } ?? cells.count, strength = block.share == nil ? 0.6 : 1
                var levels: [Double: [(Int, Int)]] = [:]
                for (column, row) in cells.prefix(done) {
                    let wave = sin(Double(column) * 0.42 + Double(row) * 0.3 - time * 2.7)
                    levels[wave > 0.55 ? 1 : wave > -0.3 ? 0.88 : 0.74, default: []].append((column, row))
                }
                if colors.glow > 0, block.share != nil {
                    var glow = canvas
                    glow.addFilter(.blur(radius: 3))
                    glow.fill(dots(Array(cells.prefix(done)), top: 18, size: 4), with: .color(block.color.opacity(colors.glow)))
                }
                canvas.fill(dots(Array(cells.dropFirst(done)), top: 18), with: .color(block.color.opacity(0.3)))
                for (level, lit) in levels { canvas.fill(dots(lit, top: 18), with: .color(block.color.opacity(level * strength))) }
            } else {
                canvas.fill(dots(cells, top: 18), with: .color(block.color.opacity(block.opacity)))
            }
            start += width
        }
        // The next command at the same scale: bright where it can have the memory already.
        for column in 0..<need {
            canvas.fill(dots((0..<3).map { (Self.columns - 1 - column, $0) }, top: 24 + Double(Self.rows) * Self.step),
                        with: .color(colors.amber.opacity(column < ready ? 1 : 0.34)))
        }
    }
}

// MARK: - The list under the icon

struct Row: View {
    let colors: Palette, color: Color, name: String, repo: String
    var hollow = false, gigabytes = "", side = "", sideColor: Color?, note = "", showNote = false

    var body: some View {
        VStack(alignment: .leading, spacing: 2) {
            HStack(spacing: 10) {
                Circle().strokeBorder(color, lineWidth: hollow ? 1.5 : 4).frame(width: 7, height: 7)
                HStack(spacing: 4) {
                    Text(name).layoutPriority(1)
                    Text(repo).foregroundStyle(colors.dim).truncationMode(.middle)
                }
                Spacer(minLength: 0).layoutPriority(-1)
                if !gigabytes.isEmpty { Text(gigabytes).foregroundStyle(colors.dim).font(.system(size: 12)).layoutPriority(1) }
                Text(side).foregroundStyle(sideColor ?? colors.dim).font(.system(size: 12)).frame(minWidth: gigabytes.isEmpty ? 0 : 68, alignment: .trailing).layoutPriority(1)
            }
            if showNote { Text(note).font(.system(size: 11)).foregroundStyle(colors.dim).padding(.leading, 17) }
        }
        .lineLimit(1)
        .padding(.vertical, 6.5)
        .contentShape(Rectangle())
        .help(note)
        .accessibilityElement(children: .ignore)
        .accessibilityLabel([name, repo, gigabytes, side, note].filter { !$0.isEmpty }.joined(separator: ", "))
    }
}

struct QuitStyle: ButtonStyle {
    let colors: Palette
    func makeBody(configuration: Configuration) -> some View {
        configuration.label.font(.system(size: 12, weight: .medium)).foregroundStyle(colors.text)
            .padding(.horizontal, 11).frame(height: 24)
            .background(colors.chip, in: RoundedRectangle(cornerRadius: 7))
            .opacity(configuration.isPressed ? 0.6 : 1)
    }
}

/// What happened after a click on Stop. A dev process that is still used needs a second click, so that a slip does not stop it.
enum Mark { case asked, stopping, failed }

struct StopButton: View {
    let colors: Palette, name: String, mark: Mark?
    let press: () -> Void

    var body: some View {
        Button(action: press) {
            Text(mark == .stopping ? "Stopping" : mark == .asked ? "Sure?" : "Stop").font(.system(size: 11, weight: .medium))
                .foregroundStyle(mark == .asked ? colors.red : mark == .stopping ? colors.dim : colors.text)
                .frame(width: 56, height: 22)
                .background(colors.chip, in: RoundedRectangle(cornerRadius: 6))
        }
        .buttonStyle(.plain)
        .disabled(mark == .stopping)
        .accessibilityLabel(mark == .asked ? "Stop \(name), are you sure?" : "Stop \(name)")
    }
}

struct QueueView: View {
    let snapshot: Snapshot?
    var hues: [String: Int] = [:]
    var marks: [String: Mark] = [:]
    var moves = false
    var press: (Snapshot.Dev) -> Void = { _ in }
    let close: () -> Void
    @Environment(\.colorScheme) private var scheme
    @Environment(\.accessibilityReduceMotion) private var still
    private var colors: Palette { scheme == .dark ? .dark : .light }
    private let most = 6

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            if let s = snapshot {
                header(s)
                well(s)
                list(s).padding(.horizontal, 20).padding(.vertical, 8)
            } else {
                Text("No data from the queue. Trying again.").foregroundStyle(colors.dim).padding(20)
            }
            colors.line.frame(height: 1).padding(.horizontal, 20)
            HStack {
                if let s = snapshot { Text(s.guard ? "Dev server guard is on" : "Dev server guard is off") }
                Spacer()
                Button("Quit", action: close).buttonStyle(QuitStyle(colors: colors))
            }
            .font(.system(size: 12))
            .foregroundStyle(colors.dim)
            .padding(.horizontal, 20).padding(.top, 9).padding(.bottom, 10)
        }
        .font(.system(size: 13))
        .foregroundStyle(colors.text)
        .monospacedDigit()
        .frame(width: 360)
        .fixedSize(horizontal: false, vertical: true)
        .background(colors.card.ignoresSafeArea())
    }

    private func header(_ s: Snapshot) -> some View {
        let counts = [(s.running.count, "running"), (s.waiting.count, "waiting")].filter { $0.0 > 0 }.map { "\($0.0) \($0.1)" }
        return VStack(alignment: .leading, spacing: 1) {
            HStack(alignment: .firstTextBaseline, spacing: 5) {
                Text(gb(s.available).dropLast(3)).font(.system(size: 26, weight: .semibold)).tracking(-0.5)
                    .foregroundStyle(s.state == "critical" ? colors.red : colors.text)
                Text("GB available").foregroundStyle(colors.dim)
                Spacer()
                Text(counts.isEmpty ? "Nothing is running" : counts.joined(separator: ", ")).foregroundStyle(colors.dim)
            }
            .help(s.free)
            if let swap = s.swap {
                Text(swap).font(.system(size: 12, weight: s.swapping ? .semibold : .regular)).foregroundStyle(s.swapping ? colors.amber : colors.dim)
                    .help(s.swapping ? "Memory is full, so macOS moves some of it to the disk. That makes the Mac slow."
                        : "macOS moved this to the disk when memory was full. It can stay there long after memory is free again.")
            }
        }
        .padding(.horizontal, 20).padding(.top, 14).padding(.bottom, 12)
        .accessibilityElement(children: .combine)
    }

    private func well(_ s: Snapshot) -> some View {
        let grid = Grid(s, hues: hues, colors: colors)
        return VStack(alignment: .trailing, spacing: 4) {
            Color.clear.frame(height: grid.height)
            if let next = s.waiting.first, let why = next.why {
                HStack(spacing: 3) {
                    Text(next.name).layoutPriority(1)
                    Text(next.repo).truncationMode(.middle)
                    Text(why).layoutPriority(2)
                }
                .font(.system(size: 11)).foregroundStyle(colors.amber).lineLimit(1)
            }
        }
        .padding(EdgeInsets(top: 11, leading: 12, bottom: 11, trailing: 12))
        .frame(maxWidth: .infinity)
        .background {
            // The canvas is as big as the well, so that the glow is not cut off.
            TimelineView(.animation(minimumInterval: 1.0 / 12, paused: !moves || still || s.running.isEmpty && s.warning == nil)) { context in
                Canvas { canvas, size in
                    canvas.translateBy(x: (size.width - Double(Grid.columns) * Grid.step) / 2, y: 11)
                    let time = moves && !still ? context.date.timeIntervalSinceReferenceDate.truncatingRemainder(dividingBy: 1000) : 0
                    grid.draw(in: canvas, colors: colors, time: time)
                }
            }
            .background(colors.well)
            .clipShape(RoundedRectangle(cornerRadius: 10))
            .accessibilityHidden(true)
        }
        .padding(.horizontal, 8)
    }

    /// What developers leave running. An amber dot means that it should be closed.
    @ViewBuilder private func dev(_ s: Snapshot) -> some View {
        let closable = s.dev.filter(\.close).reduce(0) { $0 + $1.gb }
        HStack {
            Text("Dev processes")
            Spacer()
            if closable > 0 { Text("\(gb(closable)) to free up").foregroundStyle(colors.amber) }
        }
        .font(.system(size: 11)).foregroundStyle(colors.dim).padding(.top, 8).padding(.bottom, 2)
        ForEach(s.dev.prefix(most)) { d in
            HStack(spacing: 10) {
                Row(colors: colors, color: d.close ? colors.amber : colors.dim, name: d.name, repo: d.repo, hollow: !d.close, side: gb(d.gb),
                    note: marks[d.id] == .failed ? "Holdup could not stop it" : d.note, showNote: true)
                StopButton(colors: colors, name: "\(d.name) \(d.repo)", mark: marks[d.id]) { press(d) }
            }
        }
        if s.dev.count > most {
            Text("\(s.dev.count - most) more").foregroundStyle(colors.dim).padding(.vertical, 6.5).padding(.leading, 17)
        }
    }

    @ViewBuilder private func list(_ s: Snapshot) -> some View {
        VStack(alignment: .leading, spacing: 0) {
            if let w = s.warning {
                Row(colors: colors, color: colors.red, name: w.name, repo: w.repo, gigabytes: w.gb.map(gb) ?? "",
                    side: w.place.prefix(1).uppercased() + w.place.dropFirst(), sideColor: colors.red, note: w.note, showNote: w.gb == nil)
            }
            ForEach(s.running) { r in
                Row(colors: colors, color: colors.commands[(hues[r.id] ?? 0) % colors.commands.count], name: r.name, repo: r.repo, gigabytes: gb(r.holds),
                    side: r.note.hasPrefix("about ") ? String(r.note.dropFirst(6)) : r.note, note: "Uses \(gb(r.gb)) now, \(r.note)")
            }
            ForEach(s.waiting.prefix(most)) { r in
                Row(colors: colors, color: colors.amber, name: r.name, repo: r.repo, hollow: true, gigabytes: gb(r.gb),
                    side: r.why == nil ? r.place : "Next", sideColor: r.why == nil ? nil : colors.amber, note: r.note)
            }
            if s.waiting.count > most {
                Text("\(s.waiting.count - most) more waiting").foregroundStyle(colors.dim).padding(.vertical, 6.5).padding(.leading, 17)
            }
            if s.warning == nil && s.running.isEmpty && s.waiting.isEmpty {
                if s.recent.isEmpty { Text("Nothing has finished yet.").foregroundStyle(colors.dim).padding(.vertical, 6.5) }
                ForEach(s.recent.prefix(3)) { r in
                    Row(colors: colors, color: ["ok": colors.green, "error": colors.amber, "closed": colors.dim][r.kind] ?? colors.red,
                        name: r.name, repo: r.repo, side: r.ago, note: r.note, showNote: !["ok", "closed"].contains(r.kind))
                }
            }
            if !s.dev.isEmpty { dev(s) }
        }
    }
}

// MARK: - The icon

/// The dots of the 5 by 5 sign: a pause sign while a command waits, "!" when memory is critically low, and otherwise how full the memory is.
func sign(_ s: Snapshot?) -> [Bool] {
    let full = s.map { Int((($0.total - $0.available) / $0.total * 25).rounded()) } ?? 0
    return (0..<25).map { i in
        let row = i / 5, column = i % 5
        switch s?.state {
        case "waiting": return column == 1 || column == 3
        case "critical": return column == 2 && row != 3
        default: return (4 - row) * 5 + column < full
        }
    }
}

/// The dots are 2 points wide with 1 point between them, so that they are sharp on every screen.
func draw(_ sign: [Bool], at corner: NSPoint, color: NSColor) {
    for (i, on) in sign.enumerated() {
        color.withAlphaComponent(on ? 1 : 0.28).setFill()
        NSBezierPath(ovalIn: NSRect(x: corner.x + Double(i % 5) * 3, y: corner.y + Double(4 - i / 5) * 3, width: 2, height: 2)).fill()
    }
}

func icon(_ sign: [Bool]) -> NSImage {
    let image = NSImage(size: NSSize(width: 14, height: 14), flipped: false) { _ in draw(sign, at: .zero, color: .black); return true }
    image.isTemplate = true
    return image
}

/// Yellow and red states are drawn as a filled label, because the menu bar takes the color of the wallpaper.
func pill(_ s: Snapshot) -> NSImage {
    let critical = s.state == "critical", front: NSColor = critical ? .white : .black
    let back = critical ? NSColor(srgbRed: 0.84, green: 0, blue: 0.08, alpha: 1) : NSColor(srgbRed: 1, green: 0.84, blue: 0.04, alpha: 1)
    let text = NSAttributedString(string: s.title, attributes: [
        .font: NSFont.monospacedDigitSystemFont(ofSize: 12, weight: .semibold), .foregroundColor: front])
    let words = text.size(), dots = sign(s)
    let image = NSImage(size: NSSize(width: ceil(8 + 14 + 6 + words.width + 8), height: 20), flipped: false) { box in
        back.setFill()
        NSBezierPath(roundedRect: box, xRadius: 6, yRadius: 6).fill()
        draw(dots, at: NSPoint(x: 8, y: 3), color: front)
        text.draw(at: NSPoint(x: 28, y: (box.height - words.height) / 2))
        return true
    }
    image.isTemplate = false
    return image
}

final class Model: ObservableObject {
    @Published var open = false
    @Published private(set) var snapshot: Snapshot?
    /// The color of every running command. It keeps its color until it ends.
    private(set) var hues: [String: Int] = [:]
    @Published var marks: [String: Mark] = [:]

    func show(_ new: Snapshot?) {
        let ids = new?.running.map(\.id) ?? []
        hues = hues.filter { ids.contains($0.key) }
        for id in ids where hues[id] == nil { hues[id] = (0...ids.count).first { !hues.values.contains($0) } }
        if let new { marks = marks.filter { id, _ in new.dev.contains { $0.id == id } } }
        snapshot = new
    }
}

struct LiveView: View {
    @ObservedObject var model: Model
    var press: (Snapshot.Dev) -> Void = { _ in }
    let close: () -> Void
    var body: some View {
        QueueView(snapshot: model.snapshot, hues: model.hues, marks: model.marks, moves: model.open, press: press, close: close)
    }
}

final class App: NSObject, NSApplicationDelegate, NSPopoverDelegate, UNUserNotificationCenterDelegate {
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
        item.autosaveName = "holdup"
        item.button?.target = self
        item.button?.action = #selector(toggle)
        popover.behavior = .transient
        popover.delegate = self
        popover.hasFullSizeContent = true
        let host = NSHostingController(rootView: LiveView(model: model, press: { [weak self] in self?.press($0) }) { NSApp.terminate(nil) })
        host.sizingOptions = .preferredContentSize
        popover.contentViewController = host
        show(nil)
        let center = UNUserNotificationCenter.current()
        center.delegate = self
        if ProcessInfo.processInfo.environment["HOLDUP_STATE"] == nil {  // tests use their own state and must not ask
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

    // The grid moves only while somebody can see it.
    func popoverWillShow(_: Notification) { model.open = true }
    func popoverDidClose(_: Notification) { model.open = false }

    private let holdup = URL(fileURLWithPath: ProcessInfo.processInfo.environment["HOLDUP_BIN"] ?? NSHomeDirectory() + "/.holdup/holdup")

    private func press(_ dev: Snapshot.Dev) {
        let id = dev.id
        guard dev.unused || model.marks[id] == .asked else {
            model.marks[id] = .asked
            DispatchQueue.main.asyncAfter(deadline: .now() + 4) { [model] in if model.marks[id] == .asked { model.marks[id] = nil } }
            return
        }
        let process = Process()
        process.executableURL = holdup
        process.arguments = ["--stop", id]
        process.standardInput = FileHandle.nullDevice
        process.terminationHandler = { [model] ended in
            // When it worked, the process leaves the list with the next line from holdup.
            DispatchQueue.main.async { if ended.terminationStatus != 0 { model.marks[id] = .failed } }
        }
        model.marks[id] = .stopping
        do { try process.run() } catch {
            NSLog("cannot start holdup: %@", error.localizedDescription)
            model.marks[id] = .failed
        }
    }

    private func read() {
        let process = Process(), pipe = Pipe()
        process.executableURL = holdup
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
        do { try process.run() } catch { NSLog("cannot start holdup: %@", error.localizedDescription); again() }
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
            } catch { NSLog("cannot read a line from holdup: %@", String(describing: error)) }
        }
    }

    private func show(_ snapshot: Snapshot?) {
        model.show(snapshot)
        let title = snapshot?.title ?? "–", dots = sign(snapshot), now = "\(snapshot?.state ?? "") \(title) \(dots)"
        guard let button = item.button, shown != now else { return }
        shown = now
        if let snapshot, snapshot.state != "calm" {
            button.title = ""
            button.imagePosition = .imageOnly
            button.image = pill(snapshot)
        } else {
            button.image = icon(dots)
            button.imagePosition = .imageLeading
            button.font = .monospacedDigitSystemFont(ofSize: 12, weight: .regular)
            button.title = " " + title
        }
        button.setAccessibilityLabel("Holdup, available " + title)
        button.toolTip = "Available memory and the queue of heavy commands"
    }

    private func notify(_ snapshot: Snapshot) {
        for event in snapshot.recent where event.at > started && ["server", "gave_up"].contains(event.kind) {
            guard told.insert(event.id).inserted else { continue }
            let content = UNMutableNotificationContent()
            if event.kind == "server" {
                content.title = "\(event.name) stopped: \(event.repo)"
                content.body = "Memory was low. \(event.note). Start it again when you need it."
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

@MainActor func render(to path: String) -> Bool {
    guard let line = readLine(), let snapshot = try? JSONDecoder().decode(Snapshot.self, from: Data(line.utf8)) else { return false }
    let light = CommandLine.arguments.contains("--light"), model = Model()
    model.show(snapshot)
    let picture = VStack(alignment: .trailing, spacing: 8) {
        if snapshot.state == "calm" {
            HStack(spacing: 5) { Image(nsImage: icon(sign(snapshot))); Text(snapshot.title).font(.system(size: 12)).monospacedDigit() }
        } else {
            Image(nsImage: pill(snapshot))
        }
        LiveView(model: model) {}
            .clipShape(RoundedRectangle(cornerRadius: 16))
            .overlay(RoundedRectangle(cornerRadius: 16).strokeBorder(Color.primary.opacity(0.14)))
    }
    .foregroundStyle(light ? .black : .white)
    .padding(12)
    .background(Color(light ? 0xe4e6e9 : 0x050506))
    .environment(\.colorScheme, light ? .light : .dark)
    let renderer = ImageRenderer(content: picture)
    renderer.scale = 2
    guard let image = renderer.cgImage, let png = NSBitmapImageRep(cgImage: image).representation(using: .png, properties: [:]) else { return false }
    return (try? png.write(to: URL(fileURLWithPath: path))) != nil
}

let app = NSApplication.shared
app.setActivationPolicy(.accessory)
if let at = CommandLine.arguments.firstIndex(of: "--render"), at + 1 < CommandLine.arguments.count {
    exit(MainActor.assumeIsolated { render(to: CommandLine.arguments[at + 1]) } ? 0 : 1)
}
let delegate = App()
app.delegate = delegate
app.run()
