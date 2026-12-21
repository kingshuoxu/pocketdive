"""Optional loopback client for the official OmniParser /parse/ boundary."""
import base64
import json
import math
import re
from urllib.parse import urlsplit
from urllib.request import build_opener, HTTPRedirectHandler, ProxyHandler, Request

from locator import in_region, normalize

ALIASES = {
    "search": {"search", "搜索", "查找", "magnifying glass", "search button", "search magnifier"},
    "settings": {"settings", "设置", "gear", "cog", "cogwheel", "settings button"},
    "back": {"back", "返回", "back arrow", "left arrow", "arrow pointing left"},
    "close": {"close", "关闭", "close button", "cross", "x"},
    "menu": {"menu", "菜单", "hamburger", "hamburger menu", "menu button", "three horizontal lines"},
    "add": {"add", "添加", "新增", "plus", "plus sign", "add button"},
    "delete": {"delete", "删除", "trash", "trash can", "trash bin", "recycle bin", "delete button"},
}

def caption_name(text):
    value = normalize(text).strip(" .")
    value = re.sub(r"^(?:(?:an?|the) |icon (?:of|for) )+", "", value)
    return re.sub(r" (?:icon|symbol)$", "", value).strip()

def names(target):
    value = caption_name(target)
    for options in ALIASES.values():
        if value in options:
            return options
    return {value} if value else set()

class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise ValueError("OmniParser redirects are disabled")

def parse_url(base):
    parts = urlsplit(base)
    if (parts.scheme != "http" or parts.hostname not in ("127.0.0.1", "::1") or
            not parts.port or parts.username or parts.password or parts.query or
            parts.fragment or parts.path not in ("", "/")):
        raise ValueError("OmniParser must be a literal loopback URL with an explicit port")
    return base.rstrip("/") + "/parse/"

def locate(elements, target, region=None):
    """Require a single named interactive box; coordinates in ratio space."""
    expected = names(target)
    candidates = []
    for element in elements[:300]:
        if not isinstance(element, dict) or element.get("type") != "icon" or element.get("interactivity") is not True:
            continue
        label, box = element.get("content"), element.get("bbox")
        if not isinstance(label, str) or caption_name(label) not in expected or not isinstance(box, list) or len(box) != 4:
            continue
        if not all(type(n) in (float,int) and math.isfinite(n) and 0 <= n <= 1 for n in box):
            continue
        x1,y1,x2,y2 = box
        if x1 >= x2 or y1 >= y2:
            continue
        center=(round((x1+x2)/2*999),round((y1+y2)/2*999))
        if in_region(*center, region):
            candidates.append(center)
    return candidates[0] if len(candidates) == 1 else None

def locate_icon(frame, url, target, region=None):
    payload = json.dumps({"base64_image":base64.b64encode(frame.png()).decode()}).encode()
    request = Request(parse_url(url), payload, {"Content-Type":"application/json"})
    with build_opener(ProxyHandler({}),_NoRedirect()).open(request,timeout=30) as response:
        raw = response.read(12_000_001)
    if len(raw) > 12_000_000:
        raise ValueError("OmniParser response too large")
    result = json.loads(raw)
    if not isinstance(result,dict) or not isinstance(result.get("parsed_content_list"),list):
        raise ValueError("invalid OmniParser response")
    return locate(result["parsed_content_list"], target, region)
