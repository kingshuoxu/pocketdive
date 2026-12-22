import UIKit

struct Page: Decodable {
    let title: String
    let options: [String]
    let correct: String
}

@main
final class LongTask: UIResponder, UIApplicationDelegate {
    var window: UIWindow?
    private let controller = UIViewController()
    private let stack = UIStackView()
    private var pages: [Page] = []
    private var nonce = ""
    private var index = 0
    private var wrong = 0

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

    private func label(_ text: String, _ size: CGFloat, _ id: String) {
        let l = UILabel()
        l.text = text
        l.textColor = .black
        l.textAlignment = .center
        l.font = .systemFont(ofSize: size, weight: .bold)
        l.accessibilityIdentifier = id
        stack.addArrangedSubview(l)
    }

    private func render() {
        for v in stack.arrangedSubviews { stack.removeArrangedSubview(v); v.removeFromSuperview() }
        if index == pages.count {
            label("SUMMARY",38,"task-heading")
            label("TOUCHES \(index) WRONG \(wrong)",22,"task-receipt-"+nonce)
            return
        }
        let page = pages[index]
        label(page.title.uppercased(),36,"task-heading")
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
                self.render()
            },for: .touchUpInside)
            stack.addArrangedSubview(button)
        }
        label("TOUCHES \(index) WRONG \(wrong)",22,"task-receipt-"+nonce)
    }
}
