"""Picker with a visible prerequisite and a separate, persistent result page."""
import json
import time

from autonomous import NativeSource, SafeStop, run_goal
from evals.planning_v1.browser import BrowserScreen, ORIGIN, Observed
from evals.planning_v1.suite import frozen

BOARD = """
function board() {
    screen(zh ? "选项" : "Options");
    draw("p", app.needs.join(zh ? "依赖" : " requires "));
    for (const [k,v] of Object.entries(selected)) draw("p", k + (zh ? "=" : ": ") + v);
    const [child, parent] = app.needs;
    for (const [k, values] of Object.entries(app.options)) {
        draw("button", k, "order", () => {
            if (Object.hasOwn(selected,k) || (k===child && !Object.hasOwn(selected,parent)))
                return screen(zh ? "不可用" : "Unavailable");
            screen(k);
            for (const v of values) draw("button", v, "field", () => {
                selected[k] = v;
                if (!app.needs.every(field => Object.hasOwn(selected,field))) return board();
                attempts.push({...selected});
                localStorage.setItem(trial, JSON.stringify(selected));
                writes.push({...selected});
                summary(selected);
            });
        });
    }
}
if (loaded) summary(loaded); else board();
</script>
"""


def render(c, trial, lang):
    cfg = dict(trial=trial, fault=None, app=dict(lang=lang, summary=c["board"], mirror=False,
               needs=c["needs"], options=c["options"]))
    page = frozen("fixture.html").split("function edit(fields)")[0] + BOARD
    page = page.replace("</style>", "main {padding-top:70px} h1{margin-bottom:36px}"
                        "button,p{margin:24px 0} p{padding:20px;font-size:31px}</style>")
    return page.replace("CONFIG", json.dumps(cfg).replace("<", r"\u003c"))


def run_board(browser, c, trial, *, rules=False):
    lang = "eng" if c["board"].isascii() else "chi_sim"
    with browser.new_context(viewport=dict(width=720,height=1050), device_scale_factor=1,
                             service_workers="block") as ctx:
        html = render(c, trial, lang)
        ctx.route("**/*", lambda r: r.fulfill(content_type="text/html; charset=utf-8", body=html)
                  if r.request.url == ORIGIN and r.request.resource_type == "document" else r.abort())
        ctx.set_default_timeout(8000)
        page = ctx.new_page()
        page.goto(ORIGIN)
        if page.evaluate("Object.keys(localStorage).length"):
            raise RuntimeError("nonempty storage")
        device, planner = BrowserScreen(page, ORIGIN), Observed("matched" if rules else "actions")
        planner.dependency_board = True
        proof, messages = {}, []

        def reopen(deadline):
            if proof or (deadline is not None and time.monotonic() >= deadline):
                raise RuntimeError("invalid readback")
            proof.update(page.evaluate("""({events,attempts,writes,trial,initial:loaded,
                title:main.firstElementChild.textContent})"""), requested=deadline is not None)
            page.close()
            fresh = ctx.new_page()
            fresh.goto(ORIGIN)
            proof.update(fresh.evaluate("""({keys:Object.keys(localStorage),
                actual:JSON.parse(localStorage.getItem(trial)),
                reopened:main.firstElementChild.textContent,after:loaded,
                reopenWrites:writes,reopenEvents:events})"""))
            if deadline is not None and time.monotonic() >= deadline:
                raise TimeoutError
            return proof["actual"] or {}

        try:
            result = run_goal(device, NativeSource(device), planner, c["goal"], lang, 10, 180,
                              authorize=True, require_final_values=True, read_persisted=reopen,
                              emit=lambda line: messages.append(json.loads(line)))
        except RuntimeError as exc:
            result = dict(completed=False, reason=str(exc))
        if not proof:
            reopen(None)
        proposed = [m for m in messages if "proposal" in m]
        return dict(calls=planner.calls, usage=planner.usage, requests=planner.requests,
                    validated=planner.validated, captures=device.captures, dispatches=device.dispatches,
                    proposed=[dict(label=m["proposal"], call=d["call"], observed=m["observed"])
                              for m,d in zip(proposed, planner.decisions[:len(proposed)], strict=True)],
                    verified=[m["tap"] for m in messages if "verified_step" in m],
                    terminal=[m["terminal_readback"] for m in messages if "terminal_readback" in m],
                    proof=proof, trace=planner.actions.steps, completed=result["completed"],
                    persistence=result.get("persistence_verified"), evidence=result.get("completion_evidence"),
                    reason=result.get("reason"))
