"""Fast real-model phone intent contracts, separate from frozen evaluations."""
import json
from pathlib import Path
import time

from autonomous import LocalPlanner
from pocketdive_explore import resolve_goal
from pocketdive_routes.explore import check

# Expected titles are verifier-only. Neither them nor a route is passed to the
# resolver; it receives the same request and policy vocabulary as the CLI.
CONTRACTS = (
    ('android','Find the display size preview page.','display size'),
    ('android','帮我找到显示大小页面','display size'),
    ('android','Find the date and time page.','date and time'),
    ('android','查看手机的日期和时间页面','date and time'),
    ('ios','Find the About page in Settings.','about'),
    ('ios','帮我找到设置里的关于本机页面','about'),
    ('ios','Find the Zoom page in Accessibility.','zoom'),
    ('ios','帮我找到辅助功能中的缩放页面','zoom'),
)


def main():
    folder=Path('intent-evidence')
    folder.mkdir(exist_ok=False)
    planner=LocalPlanner('http://127.0.0.1:8080/v1','local-qwen',max_calls=len(CONTRACTS))
    rows=[]
    try:
        for app,query,expected in CONTRACTS:
            row=dict(app=app,request=query,expected=expected,success=False)
            rows.append(row)
            target,title=resolve_goal(query,app,planner,time.monotonic()+125,row.setdefault('resolution',{}))
            row.update(target=target,match='title' if title else 'row')
            check(target==expected and title, 'mobile intent contract mismatch')
            row['success']=True
            print(json.dumps(row,ensure_ascii=False),flush=True)
        check(planner.calls==len(CONTRACTS) and planner.vision_calls==0,'wrong intent inference accounting')
    finally:
        (folder/'results.json').write_text(json.dumps(rows,ensure_ascii=False,indent=2))


if __name__=='__main__':
    main()
