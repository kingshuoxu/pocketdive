"""Bounded two-setting speech. No UI values, application vocabulary or defaults."""
import re
from goal_language import unsafe_navigation
from locator import label_key
from model_actions import _INSTRUCTION

_EN = r"([a-z0-9-]+(?: [a-z0-9-]+){0,4}?)"
_ZH = r"([\u3400-\u9fff0-9]{1,16}?)"
_DEST = re.compile(
    r"(?:[,;.!?] | and )(?:then )?(?:(?:i'd like to )?(?:finish|end|stop)(?: up)? (?:at|on) |"
    r"(?:please )?(?:leave me |stay )(?:at|on) |leave )"+_EN+
    r"(?: on screen| when you(?:'re| are) done)?[.!?]?$")
_ZDEST = re.compile(
    r"[,;。!?、](?:最后|弄好以后|弄完|完成后|改好后|完事后|最后我想)?(?:就|请)?"
    r"(?:停在|留在|待在|回到|看到)"+_ZH+r"(?:就行了?|吧)?[。.!?]?$")

def _clause(raw):
    # Delimit both values independently, with no implicit assignment.
    for pattern,reverse in (
        (r"for "+_EN+r", (?:go with|use|pick|choose|i'd like|let's go with) "+_EN,False),
        (r"(?:(?:pick|put|use|choose|go with) )?"+_EN+r" (?:for|under|as) (?:the )?"+_EN,True),
        (r"(?:set |keep |change )?"+_EN+r" (?:at|to) "+_EN,False),
        (r"(?:给|把|将)?"+_ZH+r"(?:我想选|我想用|就选|就用|调到|调成|换成|改成|设为|选成|选)"+_ZH+r"(?:吧|吗)?",False),
    ):
        m=re.fullmatch(pattern,raw)
        if m:
            return m.groups()[::-1] if reverse else m.groups()
    return None

def spoken(goal,compile_goal,stop):
    text=label_key(goal).replace("’","'")
    if (len(text)>500 or unsafe_navigation(text) or _INSTRUCTION.search(text)
            or re.search(r"[\x00-\x1f]",goal)):
        raise stop("unsafe or unsupported goal")
    end=_DEST.search(text) or _ZDEST.search(text)
    if not end:
        raise stop("unsupported operator syntax")
    body=text[:end.start()]
    body=re.sub(r"^(?:please |could you |can you |let's |i'd like |i want |咱们|麻烦|请|能帮我|帮我)","",body)
    found=set()
    for delim in re.finditer(r", and | and |[,;.。!?、] ?",body):
        a,b=_clause(body[:delim.start()]),_clause(body[delim.end():])
        if a and b:
            found.add((a,b))
    if len(found)!=1:raise stop("unsupported operator syntax")
    ((a,x),(b,y))=found.pop()
    terminal=end[1]
    # Never permit an unquoted delimiter or an extra operation in any slot.
    spec=compile_goal(f"{a} = {x}; {b} = {y}; finish on {terminal}")
    if spec!=({a:x,b:y},terminal) or a==b:raise stop("ambiguous spoken mapping")
    return spec


def position(parts):
    """Return 0/1 for explicit relative-order references, None for semantics."""
    if re.search(r"\brespectively\b|分别",parts[4]+" "+parts[8]):
        return 0
    def cue(section):
        first=re.search(r"\b(?:former|first)\b|前者|第一(?:[个件项种处栏]|位)|第一个",section)
        last=re.search(r"\b(?:latter|second)\b|后者|第二(?:[个件项种处栏]|位)|第二个",section)
        return int(bool(last)) if bool(first)!=bool(last) else None
    before,between,after=map(cue,(parts[4],parts[6],parts[8]))
    if before is not None and after is None and between!=before:return before
    if after is not None and before is None and between!=after:return 1-after
    if before is not None and after is not None and before!=after:return before
    return None
