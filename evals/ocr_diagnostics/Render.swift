// Compiled only in the throwaway diagnostic target, never the E2E target.
// No controller, model, real data, app screenshots or input injection.
private struct SampleScene: Decodable {
    let key: String
    let menu: Catalog
    let labels: [String]
}
extension MenuFixture {
    func renderExamples() {
        let url = Bundle.main.url(forResource: "scenes", withExtension: "json")!
        let scenes = try! JSONDecoder().decode([SampleScene].self, from: Data(contentsOf: url))
        let view = controller.view!
        let renderer = UIGraphicsImageRenderer(bounds: view.bounds)
        UIView.performWithoutAnimation {
            for scene in scenes {
                edited = [:]
                catalog = scene.menu
                journal = Journal(trial: trial, instance: instance, pid: ProcessInfo.processInfo.processIdentifier)
                browse(catalog.root, root: true)
                for i in 0...scene.labels.count {
                    view.layoutIfNeeded()
                    let data = renderer.pngData { context in view.layer.render(in: context.cgContext) }
                    try! data.write(to: directory.appendingPathComponent("\(scene.key)-\(i).png"), options: .atomic)
                    if i < scene.labels.count {
                        let controls = view.subviews.compactMap { $0 as? UIButton }
                        let name = scene.labels[i]
                        let matches = controls.filter { $0.currentTitle == name }
                        precondition(matches.count == 1)
                        matches[0].sendActions(for: .touchUpInside)
                    }
                }
            }
        }
        try! Data().write(to: directory.appendingPathComponent("rendered"), options: .atomic)
    }
}
