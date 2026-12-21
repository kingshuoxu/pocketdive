import UIKit

@main
final class Fixture: UIResponder, UIApplicationDelegate {
    var window: UIWindow?
    private let button = UIButton(type: .system)
    private let receipt = UILabel()
    private var presses = 0

    func application(_ application: UIApplication,
                     didFinishLaunchingWithOptions options: [UIApplication.LaunchOptionsKey: Any]?) -> Bool {
        let controller = UIViewController()
        controller.view.backgroundColor = .white
        controller.overrideUserInterfaceStyle = .light
        button.translatesAutoresizingMaskIntoConstraints = false
        button.setTitle("ENABLE", for: .normal)
        button.setTitleColor(.black, for: .normal)
        button.titleLabel?.font = .systemFont(ofSize: 36, weight: .bold)
        button.addTarget(self, action: #selector(pressed), for: .touchUpInside)
        receipt.translatesAutoresizingMaskIntoConstraints = false
        receipt.text = "TOUCHES 0"
        receipt.textAlignment = .center
        receipt.font = .systemFont(ofSize: 18)
        receipt.accessibilityIdentifier = "pocketdive-receipt"
        controller.view.addSubview(button)
        controller.view.addSubview(receipt)
        NSLayoutConstraint.activate([
            button.centerXAnchor.constraint(equalTo: controller.view.centerXAnchor),
            button.centerYAnchor.constraint(equalTo: controller.view.centerYAnchor),
            button.widthAnchor.constraint(equalToConstant: 240),
            button.heightAnchor.constraint(equalToConstant: 100),
            receipt.centerXAnchor.constraint(equalTo: button.centerXAnchor),
            receipt.topAnchor.constraint(equalTo: button.bottomAnchor, constant: 42),
        ])
        let window = UIWindow(frame: UIScreen.main.bounds)
        window.rootViewController = controller
        window.makeKeyAndVisible()
        self.window = window
        return true
    }

    @objc private func pressed() {
        presses += 1
        button.setTitle("DONE", for: .normal)
        receipt.text = "TOUCHES \(presses)"
    }
}
