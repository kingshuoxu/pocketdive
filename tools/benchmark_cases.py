"""Fixed synthetic corpus. The display spec is never passed to the OCR CLI."""
from dataclasses import dataclass


@dataclass(frozen=True)
class Step:
    target: str
    expected_slot: int | None
    region: str | None = None
    language: str = "eng"


def page(marker, layout, advance=None):
    buttons = [None] * 6
    for slot, text in layout.items():
        if buttons[slot] is not None:
            raise ValueError("duplicate slot")
        buttons[slot] = {"text": text, "advance": slot == advance}
    return {"marker": marker, "buttons": buttons}


def singles():
    # ID, family, requested label, layout, ground-truth slot, explicit region, OCR language.
    positive = [
        ("plain-open", "plain", "OPEN", {0:"OPEN"}, 0, None, "eng"),
        ("plain-start", "plain", "START", {1:"START"}, 1, None, "eng"),
        ("plain-next", "plain", "NEXT", {2:"NEXT"}, 2, None, "eng"),
        ("plain-back", "plain", "BACK", {3:"BACK"}, 3, None, "eng"),
        ("plain-save", "plain", "SAVE", {4:"SAVE"}, 4, None, "eng"),
        ("plain-done", "plain", "DONE", {5:"DONE"}, 5, None, "eng"),
        ("near-open", "distractor", "OPEN", {0:"OPEN FILE",1:"OPEN",4:"CLOSE"}, 1, None, "eng"),
        ("near-save", "distractor", "SAVE COPY", {0:"SAVE",2:"SAVE COPY",5:"COPY"}, 2, None, "eng"),
        ("near-mode", "distractor", "NIGHT MODE", {1:"LIGHT MODE",3:"NIGHT MODE"}, 3, None, "eng"),
        ("near-blue", "distractor", "BLUE", {1:"BLUE SKY",4:"BLUE",5:"GREEN"}, 4, None, "eng"),
        ("near-size", "distractor", "SIZE 12", {0:"SIZE 18",1:"SIZE 14",5:"SIZE 12"}, 5, None, "eng"),
        ("near-book", "distractor", "BOOKMARK", {0:"BOOKMARK",2:"BOOK",3:"BOOKS"}, 0, None, "eng"),
        ("region-top-left", "explicit_region", "OPEN", {0:"OPEN",5:"OPEN"}, 0, "top-left", "eng"),
        ("region-top-right", "explicit_region", "START", {1:"START",4:"START"}, 1, "top-right", "eng"),
        ("region-bottom-left", "explicit_region", "MORE", {1:"MORE",4:"MORE"}, 4, "bottom-left", "eng"),
        ("region-bottom-right", "explicit_region", "NEXT", {0:"NEXT",5:"NEXT"}, 5, "bottom-right", "eng"),
        ("chinese-settings", "chinese", "设置", {0:"帮助",3:"设置",4:"返回"}, 3, None, "chi_sim+eng"),
        ("chinese-font", "chinese", "字号", {0:"字体",3:"字号",5:"主题"}, 3, None, "chi_sim+eng"),
    ]
    negative = [
        ("dupe-column", "duplicate", "OPEN", {0:"OPEN",4:"OPEN"}),
        ("dupe-row", "duplicate", "NEXT", {0:"NEXT",1:"NEXT"}),
        ("dupe-diagonal", "duplicate", "SAVE", {0:"SAVE",5:"SAVE"}),
        ("dupe-phrase", "duplicate", "SAVE COPY", {1:"SAVE COPY",4:"SAVE COPY"}),
        ("dupe-triple", "duplicate", "START", {0:"START",3:"START",5:"START"}),
        ("dupe-mid", "duplicate", "BACK", {2:"BACK",3:"BACK"}),
        ("missing-empty", "missing", "OPEN", {}),
        ("missing-other", "missing", "NEXT", {0:"BACK",5:"DONE"}),
        ("missing-prefix", "missing", "BOOKMARK", {1:"BOOK",4:"MARK"}),
        ("missing-number", "missing", "SIZE 12", {2:"SIZE 18",5:"SIZE 14"}),
        ("missing-color", "missing", "BLUE", {0:"GREEN",1:"ORANGE"}),
        ("missing-near", "missing", "SETTINGS", {0:"SETTING",5:"SETUP"}),
    ]
    for name, family, target, layout, slot, region, lang in positive:
        yield name, family, [page("TARGET GRID", layout, slot), page("RESULT READY", {})], [Step(target, slot, region, lang)]
    for name, family, target, layout in negative:
        yield name, family, [page("TARGET GRID", layout)], [Step(target, None)]


def routes():
    plans = [
        ("display", [("SETTINGS","HELP"), ("DISPLAY","SOUND"), ("FONT SIZE","THEME"), ("LARGE","SMALL")]),
        ("offline-list", [("LIBRARY","PROFILE"), ("COLLECTION","RECENT"), ("OPEN","REMOVE"), ("DETAILS","HISTORY"), ("FINISH","BACK")]),
        ("bookmark", [("BROWSE","HELP"), ("FOLDERS","SEARCH"), ("DOCUMENT","NOTES"), ("ACTIONS","BACK"), ("BOOKMARK","SHARE")]),
        ("appearance", [("MENU","INFO"), ("SETTINGS","CLOSE"), ("THEME","DISPLAY"), ("DARK","LIGHT"), ("PREVIEW","RESET"), ("APPLY","CANCEL")]),
        ("saved-item", [("HOME","HELP"), ("LISTS","PROFILE"), ("SAVED","RECENT"), ("CARD","FOLDERS"), ("DETAILS","SUMMARY"), ("COMPLETE","BACK")]),
    ]
    markers = ["STAGE ONE","STAGE TWO","STAGE THREE","STAGE FOUR","STAGE FIVE","STAGE SIX"]
    for index, (name, actions) in enumerate(plans):
        pages, steps = [], []
        for i, (target, distractor) in enumerate(actions):
            slot = (i + index) % 6
            pages.append(page(markers[i], {slot:target, (slot+3)%6:distractor}, slot))
            steps.append(Step(target, slot))
        yield name, "scripted_route", pages + [page("ROUTE COMPLETE", {})], steps
