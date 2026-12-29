"""Bounded spoken setting requests. No model or screen supplies missing slots.

The strict assignment compiler remains authoritative for labels, duplicate
subjects, and completion. A spoken form must account for every clause. Only
an operator-selected profile may supply field names absent from the request.
"""
from __future__ import annotations

import re
import unicodedata

from locator import label_key


# Also guard explicit assignments. A single Chinese 或 can otherwise pass as
# part of a literal (there need not be any whitespace between alternatives).
_UNSAFE = re.compile(
    r"(?<![a-z])(?:or|nor|either|not|never|except|unless|if|otherwise|before|after|while|"
    r"provided|assuming|whenever|until|depending|instead|rather|as long as|as well as|"
    r"pay|payment|purchase|order|buy|checkout|deposit|refund|transfer|password|"
    r"login|sign in|log in|delete|remove|reset|submit|send|email|share|publish|save|"
    r"click|tap|swipe|download|upload|install|uninstall|grant|allow|reboot|restart)(?![a-z])"
    r"|或|还是|任选|二选一|不|别选|禁止|除非|如果|要是|否则|假如|若|假设|前提|而非|除外|"
    r"之前|之后|然后|再把|并且|以及|同时|除了|以外|支付|付款|订金|定金|转账|下单|"
    r"订单|结账|购买|退款|登录|密码|授权|允许|打开|点击|点按|删除|清空|保存|提交|"
    r"发送|分享|发布|上传|下载|安装|卸载|关闭|开启|取消|重置|重启|切换账号"
)
# Reject operators left inside slots, including an extra assignment swallowed by
# a greedy label. English assignment operators are checked by the strict compiler.
_UNCONSUMED = re.compile(
    r"\b(?:please|pick|under|prefer|want|change|find|show|leave|also|immediately|"
    r"plus|but|with|enable|disable|launch|press|switch|toggle|go|navigate|browse|do|apply)\b|"
    r"帮我|我想|麻烦|请|就行|就好|调到|调为|改为|改成|换成|切换|选|设成|设为|设置为|"
    r"再|然后|和|并|而且|继续|跳过|前往|退出|确认|停在|结束于|^(?:当|先把|先将|仅限|等到)"
)
_TERMINAL = re.compile(
    r"(?:then )?(?:please )?(?:finish|end|stop) (?:on|at|when you see) (.+)|"
    r"(?:最后)?(?:停在|结束于)(.+)", re.I
)
_POLITE_ASSIGNMENT = re.compile(
    r"(^|[,;。.!?、] ?)(?:please (?=(?:set|choose|use) )|(?:请|麻烦)(?=把|将))"
)
_WORDS = r"[\w-]+(?: [\w-]+){0,5}"
_HAN = r"[\u3400-\u9fff]{1,120}"
_ZH_PREFERENCE = re.compile(
    rf"({_HAN}?)(?:我想用|我想选)({_HAN}?)(?:就行了?|就好了?)?"
)
_ZH_ASSIGNMENT = re.compile(
    rf"(?:请|麻烦)?(?:把|将)?({_HAN}?)(?:调到|调为|改成|改为|换成|切换到|设置为|设为|选择|选)"
    rf"({_HAN}?)(?:就行了?|就好了?)?"
)
_ZH_PARALLEL_USE = re.compile(r"([\u3400-\u9fff]{2,120}?)用([\u3400-\u9fff]{1,120})")
_ZH_TITLE = re.compile(r"选(?!择|中|取|好|完|出|为|定)[\u3400-\u9fff]{1,8}[表单册页栏板]")
_EN_TITLE = re.compile(r"(?:[a-z]+ ){0,4}show")


def unsafe_navigation(label):
    """A model-proposed label must pass the same risk veto as operator input."""
    text = label_key(label)
    return bool(_UNSAFE.search(text) or re.search(
        r"\b(?:agree|accept|confirm|authorize|consent|subscribe|message|account|"
        r"permission|contacts|approve|erase|post|sign up|call|dial|unlock)\b"
        r"|确认|同意|接受|订阅|通讯录|发送|拨打|呼叫|解锁|账号|账户|权限|发布", text))


def _english(clause, *, sentence=False):
    """Each conjunction must use the same explicit slot boundaries.

    For forms without a preposition, insist on visible case boundaries and
    exactly one value token. Never infer a split in 'extra large display mode'.
    """
    # A spoken sentence can share its leading verb, but every object must
    # repeat the relation. Do not reinterpret a hidden 'and' in the strict
    # semicolon-delimited contract or supply a missing field from context.
    rules = ()
    if sentence:
        rules = (
            (r"(?:please )?set ", rf"({_WORDS}) to ({_WORDS})", False, re.I),
            (r"(?:(?:please )?(?:choose|use)|i'd like|i would like|i want) (?=.+ for )",
             rf"({_WORDS}) for ({_WORDS})", True, re.I),
        )
    rules += (
        (r"(?:please )?pick ", rf"({_WORDS}) under ({_WORDS})", True, re.I),
        (r"(?:i want|i'd like) ", r"an? ([A-Z][a-z\d-]*) ([a-z][a-z\d-]*(?: [a-z][a-z\d-]*)?)", True, 0),
        (r"(?:please )?make ", r"the ([A-Z][a-z\d-]*(?: [a-z][a-z\d-]*)?) ([A-Z][a-z\d-]*)", False, 0),
        (r"", rf"for ({_WORDS}) (?:i'd|i would) (?:like|prefer) ({_WORDS})", False, re.I),
    )
    for prefix, pattern, reverse, flags in rules:
        lead = re.match(prefix, clause, re.I)
        if not lead:
            continue
        pairs = []
        for part in re.split(r" and ", clause[lead.end():], flags=re.I):
            match = re.fullmatch(pattern, part, flags)
            if not match:
                return None
            pairs.append(match.groups()[::-1] if reverse else match.groups())
        return pairs


def _spoken(body):
    parts = [part.strip() for part in re.split(r"[,;。.!?、]", body.rstrip(" .!?。"))]
    terminal = None
    end = _TERMINAL.fullmatch(parts[-1])
    if end:
        terminal = end.group(1) or end.group(2)
        parts.pop()
    if not parts or len(parts) > 50:
        return None

    # Consume the entire noun phrase, including a bounded category suffix.
    # An unknown trailing action must not be silently discarded.
    phrase = re.fullmatch(r"(?:我想看|我想找|帮我找)(.+)的(?:车|汽车|车型|商品|酒店|房源|设备)", ",".join(parts))
    if phrase:
        pairs = []
        for item in phrase.group(1).split(","):
            if item.count("是") != 1:
                return None
            subject, value = item.split("是")
            if not re.fullmatch(_HAN, subject) or not re.fullmatch(_HAN, value):
                return None
            pairs.append((subject, value))
        return pairs, terminal

    sentence = terminal is not None and ";" not in body
    pairs = []
    for part in parts:
        # In “X 我想选 Y”, 我 is the grammatical subject and all of X
        # names the setting. Only an imperative has an optional 把/将
        # marker. Do not reinterpret a malformed preference as a bare 选.
        if "我想" in part:
            match = _ZH_PREFERENCE.fullmatch(part)
            if not match:
                return None
        else:
            match = _ZH_ASSIGNMENT.fullmatch(part)
        # A bare 用 is also part of many nouns and verbs. Only permit it as
        # a parallel clause after an explicit Chinese setting preference.
        if (not match and sentence and pairs and part.count("用") == 1
                and re.fullmatch(_HAN, pairs[-1][0])):
            match = _ZH_PARALLEL_USE.fullmatch(part)
            if match and match[1].endswith(("应", "使", "启", "禁", "采", "利", "适", "要", "需")):
                return None
        if match:
            if any(_ZH_PARALLEL_USE.fullmatch(slot) for slot in match.groups()):
                return None
            pairs.append(match.groups())
        else:
            clause = _english(part, sentence=sentence)
            if not clause:
                return None
            pairs.extend(clause)
        if len(pairs) > 50:
            return None
    return pairs, terminal


# The opt-in profile describes the literal UI labels of the paired test app.
# Do not translate across languages, select a default sort, or infer a page.
_EN_FUEL = {"electric": "electric", "battery electric": "electric", "all electric": "electric",
            "hybrid": "hybrid", "petrol": "petrol", "gasoline": "petrol"}
_ZH_FUEL = {"纯电": "纯电", "纯电动": "纯电", "混动": "混动", "混合动力": "混动", "汽油": "汽油"}


def _vehicle_filters(body):
    text = label_key(body).rstrip(" .!?。")
    en = re.fullmatch(
        r"(?:please )?(?:show me|find me|find|i want to see|i'd like to see) "
        r"([a-z]+(?: [a-z]+)?) (?:cars|vehicles),? sorted by (price|mileage|year)"
        r"(?: and leave the results(?: page)? open|[,;.] (?:then )?finish on results(?: page)?)", text
    )
    if en and en[1] in _EN_FUEL:
        return [("fuel", _EN_FUEL[en[1]]), ("sort", en[2])], "results"
    zh = re.fullmatch(
        r"(?:请|麻烦)?(?:帮我找(?:一下)?|我想看|查找|查询)([\u3400-\u9fff]{1,6}?)(?:车|汽车|车型|车辆)"
        r"[,;]?按(价格|里程|年份)排序[,;](?:最后)?停在结果(?:页)?", text
    )
    if zh and zh[1] in _ZH_FUEL:
        return [("能源", _ZH_FUEL[zh[1]]), ("排序", zh[2])], "结果"


def compile_goal(goal, explicit, stop, *, profile=None):
    """Return (criteria, terminal) or raise the controller's safe-stop type."""
    if profile not in (None, "vehicle-filters"):
        raise stop("unknown goal profile")
    if not isinstance(goal, str) or not 0 < len(goal) <= 2500:
        raise stop("invalid operator goal")
    normalized = label_key(goal)
    if len(normalized) > 2500 or _UNSAFE.search(normalized):
        raise stop("unsafe, conditional or ambiguous request")
    try:
        # Strip politeness only at an assignment boundary. In particular,
        # 请把主题设为浅色 must not silently bind the subject 请把主题.
        criteria, terminal = explicit(_POLITE_ASSIGNMENT.sub(r"\1", normalized))
    except stop:
        body = " ".join(unicodedata.normalize("NFKC", goal).replace("’", "'").split())
        parsed = _vehicle_filters(body) if profile == "vehicle-filters" else None
        parsed = parsed or _spoken(body)
        if not parsed:
            raise
        pairs, terminal = parsed
        pairs = [(label_key(k), label_key(v)) for k, v in pairs]
        terminal = label_key(terminal) if terminal else None
        clauses = [f"{k} = {v}" for k, v in pairs]
        if terminal:
            clauses.append(f"finish on {terminal}")
        criteria, final = explicit("; ".join(clauses))
        if list(criteria.items()) != pairs or final != terminal:
            raise stop("ambiguous spoken assignment")

    # A Chinese page title can be a nominal compound starting with 选.
    # Only permit that prefix for a bounded read-only destination following
    # assignments, never a subject/value. Still validate the entire suffix.
    title = terminal or ""
    if criteria and _ZH_TITLE.fullmatch(title) and not unsafe_navigation(title):
        title = title[1:]
    # In a read-only destination, "show" can be a final noun (e.g. "Art
    # show"). It cannot take an object or hide an operator in the prefix.
    # Keep the full literal terminal for the independent state check.
    elif criteria and _EN_TITLE.fullmatch(title) and not unsafe_navigation(title):
        title = title.removesuffix("show")
    if any(_UNCONSUMED.search(slot) for slot in (*criteria, *criteria.values(), title)):
        raise stop("unconsumed instructions in a label")
    return criteria, terminal
