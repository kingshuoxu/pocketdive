import UIKit

@main
final class Fixture: UIResponder, UIApplicationDelegate {
    var window: UIWindow?
    private let controller = UIViewController()
    private let primary = UIButton(type: .system)
    private let decoy = UIButton(type: .system)
    private let heading = UILabel()
    private let receipt = UILabel()
    private var stage = 0
    private var presses = 0
    private var mistakes = 0

    func application(_ application: UIApplication,
                     didFinishLaunchingWithOptions options: [UIApplication.LaunchOptionsKey: Any]?) -> Bool {
        controller.view.backgroundColor = .white
        controller.overrideUserInterfaceStyle = .light
        for button in [primary, decoy] {
            button.setTitleColor(.black, for: .normal)
            button.titleLabel?.font = .systemFont(ofSize: 32, weight: .bold)
            controller.view.addSubview(button)
        }
        primary.addTarget(self, action: #selector(advanceFixture), for: .touchUpInside)
        decoy.addTarget(self, action: #selector(wrong), for: .touchUpInside)
        for label in [heading, receipt] {
            label.textColor = .black
            label.textAlignment = .center
            label.translatesAutoresizingMaskIntoConstraints = false
            controller.view.addSubview(label)
        }
        heading.font = .systemFont(ofSize: 37, weight: .bold)
        heading.accessibilityIdentifier = "pocketdive-screen"
        receipt.font = .systemFont(ofSize: 21, weight: .semibold)
        receipt.accessibilityIdentifier = "pocketdive-receipt"
        NSLayoutConstraint.activate([
            heading.centerXAnchor.constraint(equalTo: controller.view.centerXAnchor),
            heading.topAnchor.constraint(equalTo: controller.view.safeAreaLayoutGuide.topAnchor, constant: 24),
            receipt.centerXAnchor.constraint(equalTo: controller.view.centerXAnchor),
            receipt.bottomAnchor.constraint(equalTo: controller.view.safeAreaLayoutGuide.bottomAnchor, constant: -30)
        ])
        let window = UIWindow(frame: UIScreen.main.bounds)
        window.rootViewController = controller
        window.makeKeyAndVisible()
        self.window = window
        render()
        return true
    }

    private func render() {
        let screen = controller.view.bounds
        let near = max(86, screen.width * 0.24)
        let far = screen.width - near
        func place(_ button: UIButton, _ x: CGFloat, _ y: CGFloat) {
            button.frame = CGRect(x: x - 80, y: y - 34, width: 160, height: 68)
        }
        decoy.isHidden = stage != 1
        primary.isHidden = stage >= 3 || mistakes > 0
        receipt.text = "TOUCHES \(presses) WRONG \(mistakes)"
        if mistakes > 0 {
            heading.text = "MISROUTED"
            decoy.isHidden = true
            return
        }
        switch stage {
        case 0:
            heading.text = "DASHBOARD"
            primary.setTitle("ENABLE", for: .normal)
            place(primary, screen.midX, screen.height * 0.48)
        case 1:
            heading.text = "WORKSPACES"
            primary.setTitle("SELECT", for: .normal)
            decoy.setTitle("SELECT", for: .normal)
            place(primary, far, screen.height * 0.31)
            place(decoy, near, screen.height * 0.67)
        case 2:
            heading.text = "REVIEW"
            primary.setTitle("APPROVE", for: .normal)
            place(primary, screen.midX, screen.height * 0.55)
        case 3: heading.text = "PROCESSING"
        default: heading.text = "COMPLETED"
        }
    }

    @objc private func advanceFixture() {
        guard stage < 3, mistakes == 0 else { return }
        presses += 1
        stage += 1
        render()
        if stage == 3 {
            DispatchQueue.main.asyncAfter(deadline: .now() + 2.0) { [weak self] in
                self?.stage = 4
                self?.render()
            }
        }
    }

    @objc private func wrong() {
        presses += 1
        mistakes += 1
        render()
    }
}
