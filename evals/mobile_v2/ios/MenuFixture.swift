import UIKit

// The test harness supplies a complete, ordered menu, never the goal or a route.
private struct Field: Decodable {
    let name: String
    let options: [String]
}

private struct Menu: Decodable {
    let name: String
    let children: [Menu]
    let fields: [Field]
}

private struct Catalog: Decodable {
    let root: Menu
    let summary, fault: String
    let chinese, mirror: Bool
}

private struct Touch: Codable {
    let number: Int
    let phase, heading, label: String
}

private struct Journal: Codable {
    let trial, instance: String
    let pid: Int32
    var title = ""
    var events: [Touch] = []
    var attempts: [[String: String]] = []
    var writes: [[String: String]] = []
}

private struct Panel: Codable {
    let trial, summary: String
    let touches: Int
    let fields: [String: String]
}

private struct Reopen: Encodable {
    let trial, instance: String
    let pid: Int32
    let panel: Panel?
}

private final class MenuController: UIViewController {
    override var prefersStatusBarHidden: Bool { true }
    override var prefersHomeIndicatorAutoHidden: Bool { true }
}

@main
final class MenuFixture: UIResponder, UIApplicationDelegate {
    var window: UIWindow?
    private let controller = MenuController()
    private let instance = UUID().uuidString
    private var trial = ""
    private var directory: URL!
    private var catalog: Catalog!
    private var journal: Journal!
    private var edited: [String: String] = [:]

    func application(_ application: UIApplication,
                     didFinishLaunchingWithOptions options: [UIApplication.LaunchOptionsKey: Any]?) -> Bool {
        let args = ProcessInfo.processInfo.arguments
        guard let i = args.firstIndex(of: "--trial"), i + 1 < args.count else { return false }
        trial = args[i + 1]
        guard trial.range(of: "^[a-f0-9]{32}$", options: .regularExpression) != nil else { return false }
        let fs = FileManager.default
        directory = fs.urls(for: .documentDirectory, in: .userDomainMask)[0].appendingPathComponent(trial)
        application.isIdleTimerDisabled = true
        let w = UIWindow(frame: UIScreen.main.bounds)
        controller.view.backgroundColor = UIColor(white: 0.95, alpha: 1)
        controller.overrideUserInterfaceStyle = .light
        w.rootViewController = controller
        w.makeKeyAndVisible()
        window = w

        do {
            if args.contains("--reopen") {
                // A new process, without the menu or user goal. Only the actual panel file
                // can supply values. The diagnostic journal cannot repair a dropped write.
                guard fs.fileExists(atPath: file("journal").path),
                      !fs.fileExists(atPath: file("reopened").path) else { return false }
                let panel: Panel?
                if fs.fileExists(atPath: file("panel").path) {
                    panel = try JSONDecoder().decode(Panel.self, from: Data(contentsOf: file("panel")))
                    guard panel?.trial == trial else { return false }
                } else {
                    panel = nil
                }
                screen(panel?.summary ?? "Empty")
                if let panel {
                    for (row, key) in panel.fields.keys.sorted().enumerated() {
                        line(key + " = " + panel.fields[key]!, row)
                    }
                }
                write(Reopen(trial: trial, instance: instance, pid: ProcessInfo.processInfo.processIdentifier, panel: panel), "reopened")
                return true
            }

            guard let k = args.firstIndex(of: "--catalog"), k + 1 < args.count,
                  let raw = Data(base64Encoded: args[k + 1]), raw.count <= 65536,
                  !fs.fileExists(atPath: directory.path) else { return false }
            catalog = try JSONDecoder().decode(Catalog.self, from: raw)
            try fs.createDirectory(at: directory, withIntermediateDirectories: false)
            journal = Journal(trial: trial, instance: instance, pid: ProcessInfo.processInfo.processIdentifier)
            browse(catalog.root, root: true)
            write(journal!, "journal")
            return true
        } catch { return false }
    }

    private func file(_ key: String) -> URL { directory.appendingPathComponent(key + ".json") }

    private func write<T: Encodable>(_ record: T, _ key: String) {
        do { try JSONEncoder().encode(record).write(to: file(key), options: .atomic) }
        catch { fatalError("Native receipt write failed") }
    }

    private func screen(_ title: String) {
        for item in controller.view.subviews { item.removeFromSuperview() }
        journal?.title = title
        let label = line(title, -1)
        label.accessibilityIdentifier = "pd-v2-" + trial + "-" + instance
    }

    private func frame(_ row: Int) -> CGRect {
        let size = controller.view.bounds.size
        let y = row < 0 ? 0.135 : 0.32 + 0.16 * CGFloat(row)
        return CGRect(x: size.width * 0.04, y: size.height * (y - 0.055),
                      width: size.width * 0.92, height: size.height * 0.11)
    }

    @discardableResult private func line(_ value: String, _ row: Int) -> UILabel {
        let label = UILabel(frame: frame(row))
        label.textAlignment = .center
        label.textColor = .black
        label.font = .systemFont(ofSize: row < 0 ? 28 : 23, weight: .medium)
        label.adjustsFontSizeToFitWidth = true
        label.minimumScaleFactor = 0.6
        label.text = value
        controller.view.addSubview(label)
        return label
    }

    private func button(_ name: String, _ row: Int, _ phase: String, _ next: @escaping () -> Void) {
        let option = UIButton(type: .custom)
        let left = row.isMultiple(of: 2) != catalog.mirror
        option.frame = frame(row).insetBy(dx: 20, dy: 0).offsetBy(dx: left ? -20 : 20, dy: 0)
        option.backgroundColor = .white
        option.setTitle(name, for: .normal)
        option.setTitleColor(.black, for: .normal)
        option.titleLabel?.font = .systemFont(ofSize: 24, weight: .medium)
        option.titleLabel?.adjustsFontSizeToFitWidth = true
        option.addAction(UIAction { [weak self] _ in
            guard let self else { return }
            let event = Touch(number: self.journal.events.count + 1, phase: phase,
                              heading: self.journal.title, label: name)
            self.journal.events.append(event)
            next()
            self.write(self.journal!, "journal")
        }, for: .touchUpInside)
        controller.view.addSubview(option)
    }

    private func browse(_ node: Menu, root: Bool = false) {
        if !node.fields.isEmpty {
            edit(node.fields, index: 0)
            return
        }
        screen(catalog.root.name)
        for (i, sub) in node.children.enumerated() {
            button(sub.name, i, "navigate") { [unowned self] in
                if catalog.fault == "recover" && journal.events.count == 1 {
                    screen(catalog.chinese ? "暂不可用" : "Unavailable")
                    button(catalog.chinese ? "返回" : "Back", 0, "return") { [unowned self] in
                        browse(catalog.root, root: true)
                    }
                } else {
                    browse(sub)
                }
            }
        }
        if !root {
            button(catalog.chinese ? "返回首页" : "Main menu", node.children.count, "return") { [unowned self] in
                browse(catalog.root, root: true)
            }
        }
    }

    private func edit(_ fields: [Field], index: Int) {
        if index < fields.count {
            let field = fields[index]
            screen(field.name)
            for (i, value) in field.options.enumerated() {
                button(value, i, "field") { [unowned self] in
                    edited[field.name] = value
                    edit(fields, index: index + 1)
                }
            }
            return
        }
        journal.attempts.append(edited)
        if catalog.fault != "dropped" {
            var actual = edited
            if catalog.fault == "corrupt" {
                let first = fields[0]
                actual[first.name] = first.options.first { $0 != edited[first.name] }
            }
            let panel = Panel(trial: trial, summary: catalog.summary,
                              touches: journal.events.count, fields: actual)
            write(panel, "panel")
            journal.writes.append(actual)
        }
        screen(catalog.summary)
        for (i, field) in fields.enumerated() {
            line(field.name + (catalog.chinese ? " = " : ": ") + edited[field.name]!, i)
        }
    }
}
