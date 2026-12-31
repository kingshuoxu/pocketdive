"""Separate paired native holdout. Seal this file before running either policy."""
from hashlib import sha256
from pathlib import Path


def matrix():
    tasks = []

    def add(uid, kind, goal, title, end, fields, want, entries=(), target=None):
        leaf = {"fields": fields}
        assert set(fields) == set(want) and all(v in fields[k] for k, v in want.items())
        assert (kind == "explore") == bool(entries) == (target in entries)
        menu = {k: leaf if k == target else {} for k in entries} if entries else leaf
        case = dict(id=uid, kind=kind, goal=goal, want=want, route=[target] if target else [])
        app = dict(lang="eng" if uid.endswith("-en") else "chi_sim", title=title, summary=end,
                   mirror=len(tasks) % 4 in (0, 3), menu=menu)
        tasks.append((case, app))

    add("X1-en", "explore", "Set Sail to Linen and Hull to Oak. Finish on Fleet.",
        "Workshop", "Fleet", {"Hull": ["Pine", "Oak", "Ash"], "Sail": ["Silk", "Cotton", "Linen"]},
        {"Sail": "Linen", "Hull": "Oak"}, ["Trains", "Planes", "Boats"], "Boats")
    add("X2-zh", "explore", "把花盆设为陶瓷，把土壤设为沙土，最后停在盆景卡。",
        "兴趣中心", "盆景卡", {"花盆": ["木桶", "陶瓷", "玻璃"], "土壤": ["黏土", "黑土", "沙土"]},
        {"土壤": "沙土", "花盆": "陶瓷"}, ["摄影", "园艺", "书法"], "园艺")
    add("X3-en", "intent", 'For "Kitten" and "Puppy", give the young dog "Ruby" and the little cat "Pearl". Finish on Pets.',
        "Names", "Pets", {"Puppy": ["Jade", "Ruby", "Amber"], "Kitten": ["Opal", "Jet", "Pearl"]},
        {"Kitten": "Pearl", "Puppy": "Ruby"})
    add("X4-zh", "intent", '给"春季"和"秋季"选图案，万物复苏时用"嫩芽"，收获时用"稻谷"。最后停在四季卡。',
        "年历", "四季卡", {"秋季": ["稻谷", "雪花", "荷叶"], "春季": ["梅花", "嫩芽", "松果"]},
        {"春季": "嫩芽", "秋季": "稻谷"})
    add("X5-en", "intent", 'For "Dawn" and "Dusk", use "Coral" when the sun rises and "Violet" when it sets. Finish on Horizon.',
        "Skies", "Horizon", {"Dawn": ["Mint", "Coral", "Gold"], "Dusk": ["Violet", "Gray", "Navy"]},
        {"Dawn": "Coral", "Dusk": "Violet"})
    add("X6-zh", "intent", '为"陆地"和"海洋"选动物，在水里生活的选"海豚"，在草原奔跑的选"斑马"。最后停在动物卡。',
        "图鉴", "动物卡", {"陆地": ["松鼠", "骆驼", "斑马"], "海洋": ["鲸鱼", "海豚", "水母"]},
        {"陆地": "斑马", "海洋": "海豚"})
    add("X7-en", "direct", "Set Frame to Maple and Print to Matte. Finish on Gallery.",
        "Studio", "Gallery", {"Print": ["Gloss", "Matte", "Satin"], "Frame": ["Maple", "Cedar", "Elm"]},
        {"Frame": "Maple", "Print": "Matte"})
    add("X8-zh", "direct", "把纸张设为宣纸，把墨色设为淡墨，最后停在画卷。",
        "书房", "画卷", {"墨色": ["浓墨", "淡墨", "彩墨"], "纸张": ["白纸", "牛皮纸", "宣纸"]},
        {"纸张": "宣纸", "墨色": "淡墨"})
    return [(dict(c, arm=arm), app) for i, (c, app) in enumerate(tasks)
            for arm in (("rules", "gated") if i % 4 in (0, 3) else ("gated", "rules"))]


def seal():
    return sha256(Path(__file__).read_bytes()).hexdigest()
