"""Preregistered independent corpus v3 for multi-scale OCR recovery."""
from benchmark_cases import Step, page


def unseen_singles_v3():
    groups = [
        ("plain",[("OPTIONS","INFO"),("FIND","CLOSE"),("RENAME","REMOVE"),
                  ("RETRY","DISMISS"),("DOWNLOAD","UPLOAD"),("HISTORY","PROFILE")]),
        ("nearby",[("ZOOM","ZOOM IN"),("PAYLOAD","PAYLOADS"),("GRID","GRID VIEW"),
                   ("REPLY","REPLY ALL"),("BLOCK 31","BLOCK 37"),("TAB 42","TAB 24"),
                   ("TEXT ONLY","TEXT"),("ADD NOTE","ADD")]),
        ("language",[("确认","返回"),("保存","删除"),("帮助","退出"),("复制","分享")]),
        ("style",[("Connect","Disconnect"),("Step 14","Step 18"),("Export PDF","Export PNG"),("Group A","Group B")]),
        ("outcome",[("APPLY","BACK"),("REMOVE","CANCEL")]),
    ]
    n = 0
    for family,pairs in groups:
        for target,other in pairs:
            slot = (5*n+3)%6
            first = page("CONTROL VIEW",{slot:target,(slot+1)%6:other},slot)
            for k,b in enumerate(first["buttons"]):
                if b and family == "style":
                    b["size"] = 24 if k%2 else 30
            marker = {"APPLY":"APPLY COMPLETE","REMOVE":"REMOVE FINISHED"}.get(target,"ACTION PROCESSED")
            lang = "chi_sim+eng" if family == "language" else "eng"
            yield f"v3-select-{n+1:02d}",family,[first,page(marker,{})],[Step(target,slot,language=lang)]
            n += 1
    for j,(s,t,other,region) in enumerate([
        (0,"PREVIEW",3,"top-left"),(1,"BACKUP",4,"top-right"),
        (4,"BROWSE",1,"bottom-left"),(5,"PASTE",2,"bottom-right"),
    ]):
        yield f"v3-region-{j}", "region", [page("CONTROL VIEW",{s:t,other:t},s),page("ACTION PROCESSED",{})], [Step(t,s,region)]
    dupe = [("SELECT",[0,1]),("SHOW",[0,4]),("EDIT DATA",[2,5]),("PRINT",[1,3,4]),
            ("下一步",[1,4]),("返回",[2,5]),("查看",[0,3]),("新建",[0,2,4])]
    for j,(target,slots) in enumerate(dupe):
        lang = "eng" if target.isascii() else "chi_sim+eng"
        yield f"v3-dupe-{j}", "duplicate", [page("CONTROL VIEW",{s:target for s in slots})], [Step(target,None,language=lang)]
    for j,(target,labels) in enumerate([
        ("FONT",{0:"FONT SIZE",3:"DISPLAY"}),("ROW 12",{1:"ROW 22",4:"ROW 13"}),
        ("LOAD",{2:"RELOAD",3:"PAUSE"}),("关闭",{1:"返回",4:"设置"}),
    ]):
        lang = "eng" if target.isascii() else "chi_sim+eng"
        yield f"v3-missing-{j}", "missing", [page("CONTROL VIEW",labels)], [Step(target,None,language=lang)]


def unseen_routes_v3():
    themes = [
        ("export",["LIBRARY","COLLECTION","DOCUMENT","EXPORT"]),
        ("book",["HOME","LISTS","READING","BOOK","PREVIEW"]),
        ("color",["MENU","DISPLAY","COLOR","HIGH CONTRAST","CONFIRM"]),
        ("folder",["FILES","FOLDERS","LOCAL","BACKUPS","DETAILS","RESTORE"]),
        ("selection",["LIBRARY","ITEMS","SEARCH","RESULTS","DETAIL","SELECT"]),
    ]
    labels = ["LEVEL ONE","LEVEL TWO","LEVEL THREE","LEVEL FOUR","LEVEL FIVE","LEVEL SIX"]
    for j,(name,actions) in enumerate(themes):
        steps, pages = [], []
        for i,target in enumerate(actions):
            slot = (j+3*i)%6
            pages.append(page(labels[i],{slot:target,(slot+2)%6:"HELP"},slot))
            steps.append(Step(target,slot))
        yield f"v3-path-{name}", "scripted_route", pages+[page("TASK FINISHED",{})], steps
