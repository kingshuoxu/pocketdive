"""Second preregistered corpus; independent of the v1 prompts/layouts."""
from benchmark_cases import Step, page


def unseen_singles_v2():
    # Style, geometry and script change without changing the OCR threshold.
    groups = [
        ("plain", [("RENAME","DELETE"),("UNFOLD","CLOSE"),("HISTORY","FAVORITES"),("PAUSE","RESUME"),
                   ("CLOCK","ALARM"),("NOTES","REMINDERS")]),
        ("similar", [("SCAN","SCAN PAGE"),("EXPAND","EXPAND ALL"),("VIEW MAP","MAP"),
                     ("PIN","REMOVE PIN"),("COPY LINK","COPY"),("TRACK 21","TRACK 27"),
                     ("LEFT CHANNEL","RIGHT CHANNEL"),("CALENDAR","CALENDARS")]),
        ("language", [("下载","上传"),("刷新","退出"),("打开","关闭"),("添加","删除")]),
        ("style", [("Preview","Cancel"),("Page 21","Page 23"),("Volume Up","Volume Down"),("Build 8","Build 9")]),
        ("outcome", [("SEND","BACK"),("REVIEW","HELP")]),
    ]
    counter = 0
    for family,pairs in groups:
        for target,other in pairs:
            slot = (counter*5 + 1) % 6
            buttons = {slot:target,(slot+1)%6:other}
            if family == "similar":
                buttons[(slot+3)%6] = "HELP"
            first = page("COMMAND LIST",buttons,slot)
            if family == "style":
                for i,button in enumerate(first["buttons"]):
                    if button:
                        button["size"] = 23 if i % 2 else 32
            outcome = ("REQUEST SENT" if target == "SEND" else "REVIEW COMPLETE") if family == "outcome" else "ACTION CONFIRMED"
            lang = "chi_sim+eng" if family == "language" else "eng"
            yield f"fresh-tap-{counter+1:02d}",family,[first,page(outcome,{})],[Step(target,slot,language=lang)]
            counter += 1
    for i,(region,a,b,target) in enumerate([
        ("top-left",0,3,"DETAILS"),("top-right",1,4,"PREFERENCES"),
        ("bottom-left",4,0,"SETTINGS"),("bottom-right",5,1,"CONTROLS"),
    ]):
        yield f"fresh-region-{i+1}", "region", [page("COMMAND LIST",{a:target,b:target},a),page("ACTION CONFIRMED",{})], [Step(target,a,region)]
    for i,(target,slots) in enumerate([
        ("PRINT",[0,1]),("ARCHIVE",[2,5]),("OPEN ITEM",[1,4]),("RETRY",[0,3,4]),
        ("设置",[0,5]),("选择",[1,3]),("查看",[2,4]),("保存",[3,4,5]),
    ]):
        lang = "chi_sim+eng" if not target.isascii() else "eng"
        yield f"fresh-duplicate-{i+1}", "dupes", [page("COMMAND LIST",{j:target for j in slots})], [Step(target,None,language=lang)]
    for i,(target,layout) in enumerate([
        ("SHARE",{1:"SHARE ITEM",4:"DOWNLOAD"}),("ROW 14",{1:"ROW 11",5:"ROW 16"}),
        ("REPORT",{0:"VIEW",4:"EXPORT LOG"}),("备份",{1:"同步",4:"设置"}),
    ]):
        lang = "chi_sim+eng" if not target.isascii() else "eng"
        yield f"fresh-missing-{i+1}", "missing", [page("COMMAND LIST",layout)], [Step(target,None,language=lang)]


def unseen_routes_v2():
    data = [
        ("accessibility", ["MENU","ACCESSIBILITY","CONTRAST","HIGH"]),
        ("local-files", ["FILES","STORAGE","BACKUPS","OLDER","RESTORE"]),
        ("reading", ["LIBRARY","ARTICLES","ROW ONE","READER","NIGHT MODE"]),
        ("playlist", ["COLLECTION","AUDIO","PLAYLISTS","SUMMARY","TRACKS","ADD"]),
        ("export-copy", ["LIBRARY","PROJECTS","RECENT","VIEW ITEM","EXPORT","SEND"]),
    ]
    phases = ["PANEL ONE","PANEL TWO","PANEL THREE","PANEL FOUR","PANEL FIVE","PANEL SIX"]
    for offset,(name,labels) in enumerate(data):
        steps, pages = [], []
        for i,label in enumerate(labels):
            slot = (3*offset+5*i)%6
            pages.append(page(phases[i],{slot:label,(slot+2)%6:"HELP"},slot))
            steps.append(Step(label,slot))
        yield f"fresh-route-{name}", "scripted_route", pages + [page("FLOW FINISHED",{})], steps
