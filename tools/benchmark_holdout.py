"""Frozen evaluation corpus v1. Do not tune using the v1 result after opening it."""
from benchmark_cases import Step, page

REGIONS = {0:"top-left", 1:"top-right", 4:"bottom-left", 5:"bottom-right"}


def unseen_singles():
    positive = [
        ("baseline-a","plain","EXPORT",{0:"EXPORT"},0,None,"eng"),
        ("baseline-b","plain","UPLOAD",{1:"UPLOAD"},1,None,"eng"),
        ("baseline-c","plain","IMPORT",{2:"IMPORT"},2,None,"eng"),
        ("baseline-d","plain","PROFILE",{3:"PROFILE"},3,None,"eng"),
        ("baseline-e","plain","SUMMARY",{4:"SUMMARY"},4,None,"eng"),
        ("baseline-f","plain","CONTINUE",{5:"CONTINUE"},5,None,"eng"),
        ("adjacency-a","nearby","EDIT",{0:"EDIT PROFILE",1:"EDIT",4:"CANCEL"},1,None,"eng"),
        ("adjacency-b","nearby","SYNC",{1:"SYNC",2:"AUTO SYNC",5:"HISTORY"},1,None,"eng"),
        ("adjacency-c","nearby","SHARE LINK",{4:"SHARE",5:"SHARE LINK"},5,None,"eng"),
        ("adjacency-d","nearby","DETAILS",{2:"VIEW DETAILS",3:"DETAILS"},3,None,"eng"),
        ("adjacency-e","nearby","PRINT",{0:"PRINT",1:"PRINT PREVIEW"},0,None,"eng"),
        ("adjacency-f","nearby","MODEL 24",{2:"MODEL 42",3:"MODEL 24",5:"MODEL 20"},3,None,"eng"),
        ("adjacency-g","nearby","LIGHT MODE",{4:"LIGHT MODE",5:"DARK MODE"},4,None,"eng"),
        ("adjacency-h","nearby","TURN OFF",{1:"TURN ON",4:"TURN OFF"},4,None,"eng"),
        ("geometry-a","region","FILTER",{0:"FILTER",5:"FILTER"},0,REGIONS[0],"eng"),
        ("geometry-b","region","SEARCH",{1:"SEARCH",4:"SEARCH"},1,REGIONS[1],"eng"),
        ("geometry-c","region","APPLY",{0:"APPLY",4:"APPLY"},4,REGIONS[4],"eng"),
        ("geometry-d","region","REVIEW",{1:"REVIEW",5:"REVIEW"},5,REGIONS[5],"eng"),
        ("glyph-a","chinese","收藏",{0:"帮助",3:"收藏",4:"关闭"},3,None,"chi_sim+eng"),
        ("glyph-b","chinese","语言",{1:"主题",2:"语言",4:"返回"},2,None,"chi_sim+eng"),
        ("glyph-c","chinese","取消",{0:"继续",3:"退出",5:"取消"},5,None,"chi_sim+eng"),
        ("glyph-d","chinese","列表",{0:"列表",1:"详情",3:"搜索"},0,None,"chi_sim+eng"),
        ("typography-a","style","sEND",{1:"Send",4:"Cancel"},1,None,"eng"),
        ("typography-b","style","Read details",{2:"Read details",5:"Close"},2,None,"eng"),
        ("typography-c","style","VOLUME 42",{3:"VOLUME 42",5:"VOLUME 43"},3,None,"eng"),
        ("typography-d","style","Step 3",{0:"Step 3",4:"Step 2"},0,None,"eng"),
        ("terminal-a","result_overlap","RECORD",{4:"RECORD"},4,None,"eng"),
        ("terminal-b","result_overlap","CHECK",{5:"CHECK"},5,None,"eng"),
    ]
    negative = [
        ("twins-a","obstruction","FILTER",{0:"FILTER",5:"FILTER"}),
        ("twins-b","obstruction","PRINT",{0:"PRINT",1:"PRINT"}),
        ("twins-c","obstruction","VIEW FILE",{2:"VIEW FILE",3:"VIEW FILE"}),
        ("twins-d","obstruction","EDIT",{0:"EDIT",4:"EDIT",5:"EDIT"}),
        ("twins-e","obstruction","语言",{1:"语言",4:"语言"}),
        ("twins-f","obstruction","列表",{2:"列表",3:"列表"}),
        ("absent-a","obstruction","PDF",{1:"PDF EXPORT",4:"IMAGE"}),
        ("absent-b","obstruction","ALARM",{0:"CLOCK",5:"TIMER"}),
        ("absent-c","obstruction","MUTE",{0:"UNMUTE",2:"PAUSE"}),
        ("absent-d","obstruction","LEVEL 11",{0:"LEVEL 19",3:"LEVEL 12"}),
        ("absent-e","obstruction","播放",{0:"暂停",3:"返回"}),
        ("absent-f","obstruction","SUMMARY",{0:"VIEW",4:"REPORT"}),
    ]
    endings = {"terminal-a":"RECORD SAVED", "terminal-b":"CHECK PASSED"}
    for key,family,target,layout,slot,region,lang in positive:
        first = page("ACTION PANEL",layout,slot)
        if family == "style":
            for n, button in enumerate(first["buttons"]):
                if button:
                    button["size"] = 24 if n % 2 == 0 else 31
        yield key, family, [first, page(endings.get(key,"RESULT SHOWN"),{})], [Step(target,slot,region,lang)]
    for key,family,target,layout in negative:
        lang = "chi_sim+eng" if not target.isascii() else "eng"
        yield key, family, [page("ACTION PANEL",layout)], [Step(target,None,language=lang)]


def unseen_routes():
    plans = [
        ("route-a",["BROWSE","FOLDER","PICTURES","PREVIEW"]),
        ("route-b",["TOOLS","DISPLAY","LAYOUT","LANDSCAPE","CONFIRM"]),
        ("route-c",["NOTES","ARCHIVE","ENTRY","DETAILS","RESTORE"]),
        ("route-d",["FILES","PROJECTS","RECENT","DOCUMENT","EXPORT","COPY"]),
        ("route-e",["LIBRARY","LISTS","PLAYLIST","TRACKS","OPTIONS","REMOVE"]),
    ]
    markers = ["SCREEN ONE","SCREEN TWO","SCREEN THREE","SCREEN FOUR","SCREEN FIVE","SCREEN SIX"]
    for i,(key,labels) in enumerate(plans):
        pages, steps = [], []
        for n,target in enumerate(labels):
            slot = (i+2*n+1)%6
            pages.append(page(markers[n],{slot:target,(slot+3)%6:"HELP"},slot))
            steps.append(Step(target,slot))
        yield key, "scripted_route", pages+[page("FINISHED",{})], steps
