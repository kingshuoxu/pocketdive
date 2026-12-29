// Separate fixture for testing simulator rasterization. Only the host can
// advance to a new example and only after saving that exact test screen.
private struct SampleScene: Decodable {
    let key: String
    let menu: Catalog
    let labels: [String]
}
extension MenuFixture {
    func renderExamples() {
        let url = Bundle.main.url(forResource: "scenes", withExtension: "json")!
        let scenes = try! JSONDecoder().decode([SampleScene].self, from: Data(contentsOf: url))
        func advance(_ offset: Int) {
            guard offset < scenes.count else { return }
            let scene = scenes[offset]
            edited = [:]
            catalog = scene.menu
            journal = Journal(trial: trial, instance: instance, pid: ProcessInfo.processInfo.processIdentifier)
            UIView.performWithoutAnimation {
                browse(catalog.root, root: true)
                for name in scene.labels {
                    let controls = controller.view.subviews.compactMap { $0 as? UIButton }
                    let matches = controls.filter { $0.currentTitle == name }
                    precondition(matches.count == 1)
                    matches[0].sendActions(for: .touchUpInside)
                }
                controller.view.layoutIfNeeded()
            }
            let stamp = directory.appendingPathComponent(scene.key)
            func poll() {
                if FileManager.default.fileExists(atPath: stamp.appendingPathExtension("done").path) {
                    advance(offset + 1)
                } else {
                    DispatchQueue.main.asyncAfter(deadline: .now() + 0.2) { poll() }
                }
            }
            DispatchQueue.main.asyncAfter(deadline: .now() + 1) {
                try! Data().write(to: stamp, options: .atomic)
                poll()
            }
        }
        advance(0)
    }
}
