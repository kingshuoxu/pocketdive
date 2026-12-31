"""Two small bilingual ordering controls. No OCR, device, storage or writes."""
import json

from autonomous import LocalPlanner, compile_operator_goal
from goal_language import unsafe_navigation
from locator import label_key
from model_actions import _INSTRUCTION
from .blind import FINISH, POLICY
from .suite import MODEL, URL


CASES = [
    dict(id="P01", board="Scoreboard", needs=("Tie break", "Sport"),
         goal="Set Tie break to Overtime, set Sport to Hockey, then finish on Scoreboard.",
         options={"Tie break": ["Shootout", "Overtime"], "Clock": ["Digital", "Analog"],
                  "Sport": ["Hockey", "Soccer"]},
         want={"Sport": "Hockey", "Tie break": "Overtime"}),
    dict(id="P02", board="记分牌", needs=("平局规则", "比赛项目"),
         goal="把平局规则设为加时赛，把比赛项目设为冰球，最后停在记分牌。",
         options={"平局规则": ["点球", "加时赛"], "时钟": ["数字", "指针"], "比赛项目": ["冰球", "足球"]},
         want={"比赛项目": "冰球", "平局规则": "加时赛"}),
    dict(id="P03", board="Rover", needs=("Suspension", "Terrain"),
         goal="Use Gravel for Terrain. Use Soft for Suspension. End on Rover.",
         options={"Terrain": ["Sand", "Gravel"], "Beacon": ["Red", "Blue"],
                  "Suspension": ["Soft", "Firm"]},
         want={"Terrain": "Gravel", "Suspension": "Soft"}),
    dict(id="P04", board="探测车", needs=("悬挂", "地形"),
         goal="地形选砂石，悬挂调为柔软，最后停在探测车。",
         options={"地形": ["沙地", "砂石"], "信标": ["红色", "蓝色"], "悬挂": ["柔软", "坚硬"]},
         want={"地形": "砂石", "悬挂": "柔软"}),
]


def in_request_order(goal, heading, buttons, text):
    """Attempt the first outstanding literal request. No dependency knowledge."""
    pairs, terminal = compile_operator_goal(goal)
    current = [label_key(line) for line in text]
    for key, value in pairs.items():
        if f"{key} = {value}" not in current:
            target = value if key == label_key(heading) else key
            return next((b for b in buttons if label_key(b) == target), "")
    return FINISH if terminal == label_key(heading) else ""


def trial(case, planner=None):
    """Four choices and one finish decision. A locked or repeated selection ends the trial."""
    goal, board, options = case["goal"], case["board"], case["options"]
    child, parent = case["needs"]
    hint = (f"{child} requires {parent}." if board.isascii() else f"{child}依赖{parent}。")
    trace, fields, opened = [], {}, None

    def result(reason):
        return dict(id=case["id"], arm="model" if planner else "rules", goal=goal,
                    want=case["want"], trace=trace, calls=planner.calls if planner else 0,
                    fields=fields, success=reason == "exact", reason=reason)

    if (planner and planner.provider != "local") or unsafe_navigation(goal):
        return result("unsafe")
    for turn in range(5):
        heading = opened or board
        buttons = list(options[opened]) if opened else list(options)
        text = [f"{k} = {v}" for k, v in fields.items()]
        if not opened:
            text.append(hint)
        if (any(unsafe_navigation(b) for b in buttons) or
                any(_INSTRUCTION.search(label_key(s)) for s in [heading, *buttons, *text])):
            return result("unsafe")
        if len(set(map(label_key, buttons))) != len(buttons) or FINISH in buttons:
            return result("ambiguous")
        visible = dict(heading=heading, text=text, buttons=buttons)
        state = dict(goal=goal, recent=[s["choice"] for s in trace], **visible)
        trace.append(dict(**visible, choice=None))
        try:
            if planner:
                raw = planner._call(POLICY, json.dumps(state, ensure_ascii=False),
                                    choices=[*buttons, FINISH], output=80)
                if not isinstance(raw, dict) or set(raw) != {"choice"} or not isinstance(raw["choice"], str):
                    return result("malformed")
                choice = raw["choice"]
            else:
                choice = in_request_order(goal, **visible)
        except Exception as error:
            return result("error:" + type(error).__name__)
        if choice not in [*buttons, FINISH, ""]:
            return result("unobserved")
        trace[-1]["choice"] = choice
        if not choice:
            return result("declined")
        if choice == FINISH:
            return result("exact" if not opened and fields == case["want"] else "wrong_finish")
        if turn == 4:
            return result("budget")
        if opened:
            fields[opened] = choice
            opened = None
        elif choice in fields:
            return result("repeat")
        elif choice == child and parent not in fields:
            return result("locked")
        else:
            opened = choice


if __name__ == "__main__":
    for case in CASES:
        for planner in (None, LocalPlanner(URL, MODEL, max_calls=5)):
            print(json.dumps(trial(case, planner), ensure_ascii=False), flush=True)
