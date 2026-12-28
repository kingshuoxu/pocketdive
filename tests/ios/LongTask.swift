import UIKit

struct Page: Decodable {
    let title: String
    let options: [String]
    let correct: String
    let initial: String?
    let fail_write: Bool?
    let scroll: Bool?
}

@main
final class LongTask: UIResponder, UIApplicationDelegate, UIScrollViewDelegate {
    var window: UIWindow?
    private let controller = UIViewController()
    private let stack = UIStackView()
    private var pages: [Page] = []
    private var nonce = ""
    private var index = 0
    private var wrong = 0
    private var persisted: UserDefaults?
    private var touches = 0

    func application(_ application: UIApplication,
                     didFinishLaunchingWithOptions options: [UIApplication.LaunchOptionsKey: Any]?) -> Bool {
        let args = ProcessInfo.processInfo.arguments
        guard let flag = args.firstIndex(of: "--pages"), args.count > flag + 1,
              let data = Data(base64Encoded: args[flag+1]),
              let receiptFlag = args.firstIndex(of: "--receipt"), args.count > receiptFlag + 1,
              let decoded = try? JSONDecoder().decode([Page].self, from: data),
              !decoded.isEmpty, decoded.count <= 40 else { return false }
        nonce = args[receiptFlag+1]
        guard nonce.range(of: "^[a-f0-9]{32}$", options: .regularExpression) != nil else { return false }
        pages = decoded
        if let textFlag = args.firstIndex(of: "--text-smoke"), args.count > textFlag + 1 {
            return renderTextSmoke(args[textFlag+1])
        }
        if let modeFlag = args.firstIndex(of: "--stateful"), args.count > modeFlag + 1 {
            let mode = args[modeFlag+1]
            guard let store = UserDefaults(suiteName: "pocket-state-"+nonce) else { return false }
            persisted = store
            if mode == "start" {
                store.removePersistentDomain(forName: "pocket-state-"+nonce)
                store.set("English",forKey:"Language")
                store.set(0,forKey:"_touches"); store.set(0,forKey:"_wrong"); store.set(0,forKey:"_scroll_max")
                for page in pages {
                    guard let initial = page.initial else { return false }
                    store.set(initial,forKey:page.title)
                }
                skipSatisfied()
            } else if mode == "reopen" {
                guard store.object(forKey:"_touches") != nil else { return false }
                touches = store.integer(forKey:"_touches"); wrong = store.integer(forKey:"_wrong")
                index = pages.count
            } else { return false }
        }
        controller.view.backgroundColor = .white
        controller.overrideUserInterfaceStyle = .light
        stack.translatesAutoresizingMaskIntoConstraints = false
        stack.axis = .vertical
        stack.distribution = .fillEqually
        stack.spacing = 24
        controller.view.addSubview(stack)
        let safe = controller.view.safeAreaLayoutGuide
        NSLayoutConstraint.activate([
            stack.topAnchor.constraint(equalTo: safe.topAnchor, constant: 24),
            stack.bottomAnchor.constraint(equalTo: safe.bottomAnchor, constant: -24),
            stack.leadingAnchor.constraint(equalTo: safe.leadingAnchor, constant: 30),
            stack.trailingAnchor.constraint(equalTo: safe.trailingAnchor, constant: -30)
        ])
        let window = UIWindow(frame: UIScreen.main.bounds)
        window.rootViewController = controller
        window.makeKeyAndVisible()
        self.window = window
        render()
        return true
    }

    // Independent native-input fixture. The supplied pages contain only
    // initial values; the actual text field contents are persisted on SAVE.
    private func renderTextSmoke(_ mode: String) -> Bool {
        guard mode == "start" || mode == "reopen", pages.count == 2, Set(pages.map({$0.title.lowercased()})).count == 2,
              pages.allSatisfy({$0.title.range(of:"^[A-Za-z][A-Za-z0-9 ]{0,23}$", options:.regularExpression) != nil}),
              let store = UserDefaults(suiteName:"pocket-text-"+nonce) else { return false }
        if mode == "start" {
            store.removePersistentDomain(forName:"pocket-text-"+nonce)
            for page in pages { guard let initial = page.initial else { return false }; store.set(initial,forKey:page.title) }
            store.set(0,forKey:"writes"); store.set(0,forKey:"focuses")
        } else if store.object(forKey:"writes") == nil { return false }
        controller.view.backgroundColor = .white
        controller.overrideUserInterfaceStyle = .light
        let form = UIStackView(); form.axis = .vertical; form.spacing = 6
        form.translatesAutoresizingMaskIntoConstraints = false
        controller.view.addSubview(form)
        let safe = controller.view.safeAreaLayoutGuide
        NSLayoutConstraint.activate([form.topAnchor.constraint(equalTo:safe.topAnchor,constant:12),
            form.leadingAnchor.constraint(equalTo:safe.leadingAnchor,constant:20),
            form.trailingAnchor.constraint(equalTo:safe.trailingAnchor,constant:-20)])
        func row(_ value: String, _ id: String) -> UILabel {
            let l = UILabel(); l.text = value; l.accessibilityIdentifier = id
            l.font = .systemFont(ofSize:18); l.textColor = .black
            form.addArrangedSubview(l); return l
        }
        let receipt = row("TEXT WRITES "+String(store.integer(forKey:"writes")),"text-receipt-"+nonce)
        if mode == "reopen" {
            _ = row("FOCUSES "+String(store.integer(forKey:"focuses")),"text-focus-count-"+nonce)
            for page in pages {
                let actual=store.string(forKey:page.title) ?? "MISSING"
                _ = row(actual,"text-stored-"+page.title+"-"+nonce)
                _ = row("VALUE ["+actual+"]","text-stored-value-"+page.title+"-"+nonce)
            }
        } else {
            let focus = row("FOCUS none","text-focus-"+nonce)
            var fields: [UITextField] = []
            for page in pages {
                let key = page.title
                row(key,"text-label-"+key+"-"+nonce).font = .systemFont(ofSize:22,weight:.bold)
                let field = UITextField(); field.borderStyle = .roundedRect
                field.text = store.string(forKey:key); field.accessibilityIdentifier = "text-field-"+key+"-"+nonce
                field.autocorrectionType = .no; field.autocapitalizationType = .none
                field.smartQuotesType = .no; field.smartDashesType = .no
                field.heightAnchor.constraint(equalToConstant:42).isActive = true
                field.addAction(UIAction { _ in store.set(store.integer(forKey:"focuses")+1,forKey:"focuses"); focus.text = "FOCUS "+key },for:.editingDidBegin)
                field.addAction(UIAction { _ in focus.text = "FOCUS none" },for:.editingDidEnd)
                form.addArrangedSubview(field); fields.append(field)
            }
            let save = UIButton(type:.system); save.setTitle("SAVE",for:.normal); save.accessibilityIdentifier = "text-save-"+nonce
            save.titleLabel?.font = .systemFont(ofSize:22,weight:.bold); save.setTitleColor(.black,for:.normal)
            save.heightAnchor.constraint(equalToConstant:44).isActive = true
            save.addAction(UIAction { _ in
                for (key,field) in zip(self.pages.map({$0.title}),fields) { store.set(field.text ?? "",forKey:key) }
                let writes = store.integer(forKey:"writes")+1; store.set(writes,forKey:"writes")
                receipt.text = "TEXT WRITES "+String(writes)
            },for:.touchUpInside)
            form.addArrangedSubview(save)
        }
        let window = UIWindow(frame:UIScreen.main.bounds)
        window.rootViewController = controller; window.makeKeyAndVisible(); self.window = window
        return true
    }

    private func label(_ text: String, _ size: CGFloat, _ id: String) {
        let l = UILabel()
        l.text = text
        l.textColor = .black
        l.textAlignment = .center
        l.font = .systemFont(ofSize: size, weight: .bold)
        l.accessibilityIdentifier = id
        stack.addArrangedSubview(l)
    }

    private func skipSatisfied() {
        guard let store = persisted else { return }
        while index < pages.count && store.string(forKey:pages[index].title) == pages[index].correct {
            index += 1
        }
    }

    func scrollViewDidScroll(_ scrollView: UIScrollView) {
        guard let store = persisted else { return }
        let offset = max(0,Int(scrollView.contentOffset.y))
        if offset > store.integer(forKey:"_scroll_max") { store.set(offset,forKey:"_scroll_max") }
    }

    private func render() {
        for v in stack.arrangedSubviews { stack.removeArrangedSubview(v); v.removeFromSuperview() }
        stack.distribution = .fillEqually
        stack.spacing = 24
        if index == pages.count {
            label("SUMMARY",38,"task-heading")
            if let store = persisted {
                for page in pages {
                    label(page.title+" = "+(store.string(forKey:page.title) ?? "MISSING"),26,"state-"+page.title)
                }
                label("Language = "+(store.string(forKey:"Language") ?? "MISSING"),26,"state-Language")
                if pages.contains(where:{$0.scroll == true}) {
                    label("SCROLL OFFSET "+String(store.integer(forKey:"_scroll_max")),18,"scroll-offset-"+nonce)
                }
            }
            label("TOUCHES \(persisted == nil ? index : touches) WRONG \(wrong)",22,"task-receipt-"+nonce)
            return
        }
        let page = pages[index]
        label(page.title.uppercased(),36,"task-heading")
        var optionContainer = stack
        if page.scroll == true {
            stack.distribution = .fill
            stack.spacing = 12
            stack.arrangedSubviews.first?.heightAnchor.constraint(equalToConstant:56).isActive = true
            let viewport = UIScrollView()
            viewport.alwaysBounceVertical = false
            viewport.delegate = self
            viewport.translatesAutoresizingMaskIntoConstraints = false
            stack.addArrangedSubview(viewport)
            let content = UIStackView()
            content.translatesAutoresizingMaskIntoConstraints = false
            content.axis = .vertical
            content.spacing = 12
            viewport.addSubview(content)
            NSLayoutConstraint.activate([
                content.topAnchor.constraint(equalTo:viewport.contentLayoutGuide.topAnchor),
                content.bottomAnchor.constraint(equalTo:viewport.contentLayoutGuide.bottomAnchor),
                content.leadingAnchor.constraint(equalTo:viewport.contentLayoutGuide.leadingAnchor),
                content.trailingAnchor.constraint(equalTo:viewport.contentLayoutGuide.trailingAnchor),
                content.widthAnchor.constraint(equalTo:viewport.frameLayoutGuide.widthAnchor)
            ])
            optionContainer = content
        }
        for option in page.options {
            let button = UIButton(type: .system)
            button.setTitle(option.uppercased(),for: .normal)
            button.titleLabel?.font = .systemFont(ofSize: 32, weight: .bold)
            button.setTitleColor(.black,for: .normal)
            button.backgroundColor = UIColor(white: 0.96, alpha: 1)
            button.addAction(UIAction { [weak self] _ in
                guard let self = self else { return }
                if option != page.correct { self.wrong += 1 }
                self.index += 1
                if let store = self.persisted {
                    self.touches += 1
                    store.set(self.touches,forKey:"_touches")
                    store.set(self.wrong,forKey:"_wrong")
                    if page.fail_write != true { store.set(option,forKey:page.title) }
                    self.skipSatisfied()
                }
                self.render()
            },for: .touchUpInside)
            optionContainer.addArrangedSubview(button)
            if page.scroll == true { button.heightAnchor.constraint(equalToConstant:92).isActive = true }
        }
        label("TOUCHES \(persisted == nil ? index : touches) WRONG \(wrong)",22,"task-receipt-"+nonce)
        if page.scroll == true { stack.arrangedSubviews.last?.heightAnchor.constraint(equalToConstant:50).isActive = true }
    }
}
