# -*- coding: utf-8 -*-
"""抓取器：拉取各个来源的最新条目，按「发布日期」归档到 data/inbox/<日期>.json。

只依赖 Python 标准库。命令行单独运行：

    python crawler.py                  # 抓取一次并归档
    python crawler.py --list           # 逐个来源测试连通性，看每个来源抓到多少条
    python crawler.py --source ithome  # 只抓某一个来源

归档规则：
  * 条目按发布时间（换算成本机时区）归到对应那一天的文件里，所以一次抓取可能同时
    补充到今天和昨天；
  * 已经封存的日期不会再写入；
  * 每次有新条目写入后，重新计算这一天的「多源热点」分组（见 cluster.py）。
"""
import argparse
import hashlib
import html
import json
import re
import socket
import ssl
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import zlib
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeoutError
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser

import cluster
import store

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36")
DEFAULT_MAX_BYTES = 2 * 1024 * 1024   # 单个订阅默认最多读取的正文字节数（解压后），来源里可以用 max_bytes 单独设置
BACKFILL_DAYS = 3               # 只收录最近几天的条目。订阅里的老文章是残缺的，不值得当成那一天的存档
MAX_ITEMS_PER_DAY = 4000
SNIPPET_LEN = 200
TZ_CN = timezone(timedelta(hours=8))

# 各来源最近一次的抓取结果。只放在内存里，给「来源管理」界面显示用。
LAST_RESULTS = {}


class FetchError(Exception):
    """抓取失败，message 是给用户看的原因。"""


# ---------- 网络 ----------

def _describe(exc):
    """把各种异常翻译成一句用户能看懂的话。"""
    if isinstance(exc, FetchError):
        return str(exc)
    if isinstance(exc, urllib.error.HTTPError):
        if exc.code == 403:
            return "站点拒绝访问（HTTP 403）"
        if exc.code == 404:
            return "订阅地址不存在（HTTP 404）"
        if exc.code == 429:
            return "请求太频繁（HTTP 429）"
        return "HTTP %d" % exc.code
    if isinstance(exc, urllib.error.URLError):
        reason = exc.reason
        if isinstance(reason, (TimeoutError, socket.timeout)):
            return "连接超时"
        text = str(reason)
        if "getaddrinfo" in text or "11001" in text or "Name or service" in text:
            return "域名无法解析"
        if "handshake" in text.lower() or "ssl" in text.lower() or "certificate" in text.lower():
            return "安全连接失败"
        return "无法连接（%s）" % text[:60]
    if isinstance(exc, (TimeoutError, socket.timeout)):
        return "连接超时"
    if isinstance(exc, ssl.SSLError):
        return "安全连接失败"
    if isinstance(exc, ConnectionResetError):
        return "连接被重置"
    return "%s：%s" % (type(exc).__name__, str(exc)[:80])


_XML_ENCODING_RE = re.compile(rb'<\?xml[^>]*?encoding=["\']([A-Za-z0-9_.:-]+)')
_AGO_RE = re.compile(r"\{ago:(\d+)([hdw])\}")


def expand_url(url):
    """展开地址里的 {ago:36h} 这类占位符，得到「多少小时/天/周之前」的时间戳。"""
    units = {"h": 3600, "d": 86400, "w": 604800}

    def replace(match):
        return str(int(time.time()) - int(match.group(1)) * units[match.group(2)])

    return _AGO_RE.sub(replace, url)


def _read_text(response, limit):
    """读取响应正文并解码，最多取 limit 字节（按解压后算），够了就提前断开。

    有些订阅会把全部历史文章塞在一个文件里（十多兆），只需要开头最新的那部分。
    """
    encoding = (response.headers.get("Content-Encoding") or "").lower()
    if "gzip" in encoding:
        inflater = zlib.decompressobj(16 + zlib.MAX_WBITS)
    elif "deflate" in encoding:
        inflater = zlib.decompressobj()
    else:
        inflater = None
    charset = response.headers.get_content_charset()
    buffer = bytearray()
    retried = False
    while True:
        chunk = response.read(65536)
        if not chunk:
            break
        if inflater is not None:
            try:
                chunk = inflater.decompress(chunk)
            except zlib.error:
                if retried or "deflate" not in encoding:
                    break                 # 再出错就是内容损坏，能读多少算多少
                retried = True
                # 有的服务器把没有 zlib 头的原始数据也标成 deflate，换成裸流方式重来
                inflater = zlib.decompressobj(-zlib.MAX_WBITS)
                try:
                    chunk = inflater.decompress(chunk)
                except zlib.error:
                    break
        buffer += chunk
        if len(buffer) >= limit:
            break
    truncated = len(buffer) >= limit
    body = bytes(buffer[:limit])

    declared = _XML_ENCODING_RE.search(body[:300])
    # 先按文件头声明的编码，再按 HTTP 头，最后依次尝试常见编码
    candidates = []
    for name in ((declared.group(1).decode("ascii") if declared else None), charset, "utf-8", "gb18030"):
        if name and name not in candidates:
            candidates.append(name)
    # 截断的正文末尾可能是半个多字节字符，判断编码时先去掉最后几个字节
    probe = body[:-4] if truncated else body
    for name in candidates:
        try:
            probe.decode(name)
        except (LookupError, UnicodeDecodeError):
            continue
        return body.decode(name, errors="ignore")
    return body.decode("utf-8", errors="ignore")


def http_get(url, timeout, max_bytes=None):
    """GET 一个地址，返回解码后的文本。失败抛 FetchError。"""
    request = urllib.request.Request(expand_url(url), headers={
        "User-Agent": UA,
        "Accept": "application/rss+xml, application/atom+xml, application/xml, "
                  "text/xml, application/json, */*;q=0.8",
        "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
        "Accept-Encoding": "gzip, deflate",
        "Cache-Control": "no-cache",
    })
    limit = int(max_bytes or DEFAULT_MAX_BYTES)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            if response.status != 200:
                raise FetchError("HTTP %d" % response.status)
            return _read_text(response, limit)
    except FetchError:
        raise
    except Exception as exc:
        raise FetchError(_describe(exc))


# ---------- 文本 ----------

_TAG_RE = re.compile(r"<[^>]{1,1000}>")
_WS_RE = re.compile(r"\s+")
_INVISIBLE = dict.fromkeys(map(ord, "\u200b\u200c\u200d\ufeff\u00ad"), None)


def clean_text(text):
    """去掉 HTML 标签、不可见字符，合并空白。"""
    text = html.unescape(text or "")
    text = _TAG_RE.sub(" ", text).translate(_INVISIBLE)
    return _WS_RE.sub(" ", text).strip()


def make_snippet(text):
    text = clean_text(text)
    if len(text) > SNIPPET_LEN:
        text = text[:SNIPPET_LEN].rstrip() + "…"
    return text


_ISO_RE = re.compile(
    r"(\d{4})-(\d{1,2})-(\d{1,2})"
    r"(?:[Tt ](\d{1,2}):(\d{2})(?::(\d{2})(?:\.\d+)?)?\s*(Z|z|[+-]\d{2}:?\d{2})?)?"
)


def parse_time(text, default_tz=TZ_CN):
    """解析订阅里五花八门的时间写法（RFC 822、ISO 8601…），返回带时区的 datetime。

    没写时区的按 default_tz 处理；完全解析不了返回 None。
    """
    text = (text or "").strip()
    if not text:
        return None
    match = _ISO_RE.search(text)
    if match:
        year, month, day = int(match.group(1)), int(match.group(2)), int(match.group(3))
        hour, minute, second = int(match.group(4) or 0), int(match.group(5) or 0), int(match.group(6) or 0)
        tz = default_tz
        zone = match.group(7)
        if zone:
            if zone.upper() == "Z":
                tz = timezone.utc
            else:
                digits = zone[1:].replace(":", "")
                delta = timedelta(hours=int(digits[:2]), minutes=int(digits[2:4] or 0))
                tz = timezone(-delta if zone[0] == "-" else delta)
        try:
            return datetime(year, month, day, hour, minute, second, tzinfo=tz)
        except ValueError:
            return None
    try:
        parsed = parsedate_to_datetime(text)
    except (TypeError, ValueError, IndexError):
        return None
    if parsed is None:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=default_tz)
    return parsed


# ---------- 订阅解析 ----------

class _FeedParser(HTMLParser):
    """同时兼容 RSS 2.0 / RSS 1.0 / Atom 的宽松解析器。

    用 HTMLParser 而不是 XML 解析器，是因为很多订阅里有未转义字符、未定义实体，
    XML 解析器会直接报错，HTMLParser 则能容错继续。
    """

    ITEM_TAGS = ("item", "entry")
    TIME_TAGS = ("pubdate", "dc:date", "published", "issued", "updated", "created")
    SNIPPET_TAGS = ("summary", "description", "content:encoded", "content",
                    "atom:summary", "atom:content")
    # 条目内部这些块里也有 <title> 等标签，和条目标题无关，整块跳过
    SKIP_TAGS = ("source", "author", "contributor", "rights", "publisher")

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.items = []
        self.feed_title = ""
        self._depth = 0         # 当前在 item/entry 里的嵌套深度
        self._cur = None        # 正在解析的条目
        self._skip = None       # 正在跳过的标签名
        self._skip_depth = 0
        self._field = None      # 正在读取的文本字段名
        self._buf = []

    # 兼容旧版 Python：那里的 CDATA 内容是通过这个回调给出的（_normalize_cdata 之后一般不会再走到）
    def unknown_decl(self, data):
        if data.startswith("CDATA["):
            self.handle_data(html.unescape(data[6:]))

    def _open_field(self, name):
        self._field = name
        self._buf = []

    def _close_field(self):
        text = "".join(self._buf).strip()
        field, self._field, self._buf = self._field, None, []
        if field is None or not text:
            return
        if self._cur is None:                      # 频道级标题
            if field == "title" and not self.feed_title:
                self.feed_title = clean_text(text)
            return
        item = self._cur
        if field == "title":
            if not item["title"]:
                item["title"] = text
        elif field in ("link", "guid", "id"):
            if field == "link" or not item[field]:
                item[field] = text
        elif field in self.TIME_TAGS:
            item["times"].setdefault(field, text)
        elif field in self.SNIPPET_TAGS:
            item["snips"].setdefault(field, text)

    def handle_starttag(self, tag, attrs):
        if tag in self.ITEM_TAGS:
            if self._depth == 0:
                self._cur = {"title": "", "link": "", "guid": "", "id": "",
                             "times": {}, "snips": {}}
            self._depth += 1
            self._field = None
            return
        if self._depth == 0:
            if tag == "title" and not self.feed_title and self._field is None:
                self._open_field("title")
            return
        if self._skip is not None:
            if tag == self._skip:
                self._skip_depth += 1
            return
        if self._field is not None:
            return                                  # 字段内容里夹带的 HTML 标签
        if tag in self.SKIP_TAGS:
            self._skip, self._skip_depth = tag, 1
        elif tag == "link":
            attributes = {k.lower(): (v or "") for k, v in attrs}
            if attributes.get("href"):
                # Atom：<link rel="alternate" href="…"/>
                if (attributes.get("rel") or "alternate") == "alternate" and not self._cur["link"]:
                    self._cur["link"] = attributes["href"].strip()
            else:
                self._open_field("link")            # RSS：<link>…</link>
        elif tag in ("title", "guid", "id") or tag in self.TIME_TAGS or tag in self.SNIPPET_TAGS:
            self._open_field(tag)

    def handle_endtag(self, tag):
        if tag in self.ITEM_TAGS:
            if self._depth:
                self._depth -= 1
                self._close_field()
                self._skip = None
                if self._depth == 0 and self._cur is not None:
                    self.items.append(self._cur)
                    self._cur = None
            return
        if self._skip is not None:
            if tag == self._skip:
                self._skip_depth -= 1
                if self._skip_depth <= 0:
                    self._skip = None
            return
        if self._field is not None and tag == self._field:
            self._close_field()

    def handle_data(self, data):
        if self._field is not None and self._skip is None:
            self._buf.append(data)


_FEED_HEAD_RE = re.compile(r"<(rss|feed|rdf:RDF)\b", re.I)
_WEB_PAGE_RE = re.compile(r"<(!doctype|html|head|meta|body|script)\b", re.I)


def looks_like_feed(text):
    return bool(_FEED_HEAD_RE.search(text[:4000]))


def describe_non_feed(text):
    """拿到的不是订阅时，给出一句准确的原因。"""
    if _WEB_PAGE_RE.search(text[:3000]):
        return "对方返回的是网页而不是订阅内容（多半是人机验证或反爬限制）"
    return "这个地址返回的不是 RSS / Atom 订阅"


def _apply_time_fix(value, fix):
    """有些站点把本地时间标成了 GMT（比如 InfoQ），按 time_fix = {"zone": "GMT", "hours": 8} 换回来。"""
    zone = str(fix.get("zone") or "").strip().upper()
    text = value.strip()
    if not zone or not text.upper().endswith(zone):
        return text
    hours = float(fix.get("hours") or 0)
    return "%s%+03d%02d" % (text[:-len(zone)], int(hours), round(abs(hours) % 1 * 60))


def _finish(raw, default_tz, time_fix=None):
    """把解析器收集的原始字段整理成规范条目。"""
    title = clean_text(raw["title"])
    url = ""
    for candidate in (raw["link"], raw["guid"], raw["id"]):
        candidate = (candidate or "").strip()
        if candidate.startswith(("http://", "https://")):
            url = candidate
            break
    when = None
    for tag in _FeedParser.TIME_TAGS:
        if raw["times"].get(tag):
            value = _apply_time_fix(raw["times"][tag], time_fix) if time_fix else raw["times"][tag]
            when = parse_time(value, default_tz)
            if when:
                break
    snippet = ""
    for tag in _FeedParser.SNIPPET_TAGS:
        if raw["snips"].get(tag):
            snippet = make_snippet(raw["snips"][tag])
            if snippet:
                break
    return {"title": title, "url": url, "published": when, "snippet": snippet}


def parse_feed(text, default_tz=TZ_CN, strip=None, time_fix=None):
    """解析一段 RSS/Atom 文本，返回 (条目列表, 频道标题)。"""
    parser = _FeedParser()
    try:
        parser.feed(_normalize_cdata(text))
        parser.close()
    except Exception:
        # 个别订阅里有一两处坏数据，能解析多少算多少
        pass
    items = []
    for raw in parser.items:
        item = _finish(raw, default_tz, time_fix)
        if not item["title"]:
            continue
        if strip:
            item["title"] = re.sub(strip, "", item["title"]).strip() or item["title"]
        items.append(item)
    return items, parser.feed_title


_CDATA_RE = re.compile(r"<!\[CDATA\[(.*?)\]\]>", re.S)


def _normalize_cdata(text):
    """把 <![CDATA[ … ]]> 的内容转义成普通文本。

    HTMLParser 对 CDATA 的处理在不同 Python 版本里不一样（3.14 会连包裹标记一起
    当成文本吐出来）。先按 XML 语义规整化，解析器只需处理普通的实体引用。
    """
    return _CDATA_RE.sub(lambda m: html.escape(m.group(1), quote=False), text)


def _dig(obj, path):
    """按 "a.b.c" 取嵌套字段。"""
    cur = obj
    for key in [k for k in str(path or "").split(".") if k]:
        if isinstance(cur, dict):
            cur = cur.get(key)
        elif isinstance(cur, list) and key.isdigit() and int(key) < len(cur):
            cur = cur[int(key)]
        else:
            return None
    return cur


def _fetch_json(source, timeout):
    text = http_get(source["url"], timeout, source.get("max_bytes"))
    try:
        data = json.loads(text)
    except ValueError:
        raise FetchError("返回的内容不是有效的 JSON")
    mapping = source.get("map") or {}
    rows = _dig(data, mapping.get("list", ""))
    if not isinstance(rows, list):
        raise FetchError("返回内容里没有找到条目列表")
    default_tz = _default_tz(source)
    items = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        title = clean_text(str(_dig(row, mapping.get("title", "title")) or ""))
        url = str(_dig(row, mapping.get("url", "url")) or "").strip()
        if not title or not url.startswith(("http://", "https://")):
            continue
        when = parse_time(str(_dig(row, mapping.get("time", "")) or ""), default_tz)
        meta = {}
        for key, path in (mapping.get("meta") or {}).items():
            value = _dig(row, path)
            if isinstance(value, (int, float)) and not isinstance(value, bool):
                meta[key] = value
        items.append({"title": title, "url": url, "published": when, "snippet": "", "meta": meta})
    return items


def _default_tz(source):
    hours = source.get("tz")
    if isinstance(hours, (int, float)) and not isinstance(hours, bool):
        return timezone(timedelta(hours=hours))
    return TZ_CN if source.get("lang") == "zh" else timezone.utc


def fetch_source(source, timeout):
    """抓一个来源，返回条目列表。失败抛 FetchError。"""
    if (source.get("type") or "feed") == "json":
        items = _fetch_json(source, timeout)
    else:
        text = http_get(source["url"], timeout, source.get("max_bytes"))
        if not looks_like_feed(text):
            raise FetchError(describe_non_feed(text))
        items, _title = parse_feed(text, _default_tz(source), source.get("strip"), source.get("time_fix"))
        if not items and not _title:
            raise FetchError("订阅里没有解析出任何条目，可能地址已失效")
    skip = source.get("skip")
    if skip:
        # 标题匹配这个正则的不要（比如每天一发的填字游戏提示）
        pattern = re.compile(skip, re.I)
        items = [entry for entry in items if not pattern.search(entry["title"])]
    return items


def probe_url(url, timeout=15):
    """测试一个地址是不是可用的订阅，给「来源管理」里添加来源时用。"""
    url = (url or "").strip()
    if not url.startswith(("http://", "https://")):
        raise FetchError("地址需要以 http:// 或 https:// 开头")
    text = http_get(url, timeout)
    if not looks_like_feed(text):
        raise FetchError(describe_non_feed(text))
    items, title = parse_feed(text)
    if not items and not title:
        raise FetchError("订阅里没有解析出任何条目，请确认地址")
    sample = [item["title"] for item in items[:3] if item["title"]]
    lang = "zh" if any(_CJK_RE.search(t) for t in sample) else "en"
    return {
        "type": "feed",
        "title": title or urllib.parse.urlsplit(url).netloc,
        "count": len(items),
        "sample": sample,
        "lang": lang,
    }


# ---------- 归档 ----------

_DROP_PARAMS = {"fbclid", "gclid", "spm", "share_token", "_hsenc", "_hsmi", "mc_cid", "mc_eid"}
_CJK_RE = re.compile(r"[\u4e00-\u9fff]")


def normalize_url(url):
    """用于去重的地址：去掉跟踪参数、锚点和末尾斜杠。"""
    url = (url or "").strip()
    try:
        parts = urllib.parse.urlsplit(url)
    except ValueError:
        return url
    if parts.scheme not in ("http", "https") or not parts.netloc:
        return url
    query = []
    for key, value in urllib.parse.parse_qsl(parts.query, keep_blank_values=True):
        lowered = key.lower()
        if lowered.startswith("utm_") or lowered in _DROP_PARAMS:
            continue
        query.append((key, value))
    # 参数排序：同一个地址换个顺序写，去重时也应该认得出是同一个
    return urllib.parse.urlunsplit((parts.scheme, parts.netloc.lower(), parts.path.rstrip("/"),
                                    urllib.parse.urlencode(sorted(query), doseq=True), ""))


def _ts(iso):
    try:
        return datetime.fromisoformat(iso).timestamp()
    except (TypeError, ValueError):
        return 0.0


def _item_order(item):
    published = item.get("published")
    # 有时间的按时间从新到旧，没有时间的排在最后
    return (0, -_ts(published), item.get("title", "")) if published else (1, 0.0, item.get("title", ""))


def make_item(source, entry):
    """把一条抓到的内容变成入库的条目。"""
    url = entry["url"]
    # 同一篇文章可能出现在同一家的多个订阅里，所以按文章地址去重（先抓到的那个来源署名）
    key = normalize_url(url) or (source["id"] + "|" + entry["title"])
    item_id = hashlib.sha1(key.encode("utf-8")).hexdigest()[:16]
    published = None
    if entry.get("published") is not None:
        published = entry["published"].astimezone().isoformat(timespec="seconds")   # 换算成本机时区
    item = {
        "id": item_id,
        "title": entry["title"],
        "url": url,
        "source": source["id"],
        "source_name": source["name"],
        "lang": source.get("lang") or "zh",
        "published": published,
        "fetched_at": store.now_iso(),
    }
    if source.get("pub"):
        item["pub"] = source["pub"]       # 同一刊物的多个订阅算同一个来源
    if source.get("links"):
        item["links"] = True             # 社区转帖类的来源
    if entry.get("snippet"):
        item["snippet"] = entry["snippet"]
    if entry.get("meta"):
        item["meta"] = entry["meta"]
    return item


def _dedupe(items):
    """同一篇文章（地址相同）只留一条。社区转帖（Hacker News 等）和原文撞车时保留原文：
    它的标题更规范，发布时间也是文章自己的，而不是转帖的时间。"""
    unique = {}
    for item in items:
        old = unique.get(item["id"])
        if old is None or (old.get("links") and not item.get("links")):
            unique[item["id"]] = item
    return list(unique.values())


def merge_inbox(date, new_items):
    """把新条目并入某一天的 inbox，返回 (新增条数, 是否因为已封存而跳过)。"""
    with store.LOCK:
        if store.is_sealed(date):
            return 0, True
        inbox = store.load_inbox(date)
        if inbox is None:
            inbox = {"date": date, "created_at": store.now_iso(), "last_fetched_at": None,
                     "cluster_algo": cluster.ALGO, "items": [], "clusters": []}
        known = {item["id"] for item in inbox["items"]}
        # 同一轮里两个来源抓到同一篇文章是常事，所以先在批次内部去重
        added = _dedupe([item for item in new_items if item["id"] not in known])
        items = _dedupe(inbox["items"])
        if not added and len(items) == len(inbox["items"]):
            return 0, False
        inbox["items"] = sorted(items + added, key=_item_order)[:MAX_ITEMS_PER_DAY]
        inbox["last_fetched_at"] = store.now_iso()
        inbox["cluster_algo"] = cluster.ALGO
        inbox["clusters"] = cluster.build(inbox["items"])
        store.save_inbox(date, inbox)
        return len(added), False


def file_items(pending, context_date):
    """把各来源抓到的条目按「发布日期」分派到各天的 inbox。

    pending 是 [(来源, 条目列表)]；没有发布时间的条目归到 context_date。
    返回 ({日期: 新增条数}, 因为那天已封存而跳过的条数)。
    """
    today = store.today()
    min_date = (datetime.now() - timedelta(days=BACKFILL_DAYS)).strftime("%Y-%m-%d")
    by_date = {}
    for source, entries in pending:
        for entry in entries:
            date = context_date
            if entry.get("published") is not None:
                date = entry["published"].astimezone().strftime("%Y-%m-%d")
            if date > today:
                date = today              # 个别来源的时间戳跑到了未来，按今天算
            if date < min_date:
                continue                  # 太久远的（多半是订阅里带的历史存档）
            by_date.setdefault(date, []).append(make_item(source, entry))
    added, skipped = {}, 0
    for date in sorted(by_date):
        count, sealed = merge_inbox(date, by_date[date])
        if sealed:
            skipped += len(by_date[date])
        elif count:
            added[date] = count
    return added, skipped


# ---------- 抓取一轮 ----------

FIRST_PASS_BUDGET = 14.0    # 第一轮最多等多少秒，到点还没回来的来源不再等
RETRY_PASS_BUDGET = 12.0    # 补抓那一轮最多等多少秒
_TRANSIENT_RE = re.compile(r"超时|无法连接|被重置|安全连接失败|HTTP 5\d\d|解压失败|解析失败")


def _is_transient(error):
    """这种失败下一次可能就好了（网络波动），值得补抓一次。"""
    return bool(_TRANSIENT_RE.search(error or ""))


def _fetch_safe(source, timeout):
    """抓一个来源，绝不抛异常：返回 (来源, 条目列表, 错误信息)。"""
    try:
        items = fetch_source(source, timeout)
    except Exception as exc:
        error = str(exc) if isinstance(exc, FetchError) else _describe(exc)
        return source, [], error
    return source, items, None


def _fetch_all(sources, timeout, budget):
    """并发抓一批来源，最多等 budget 秒；到点还没回来的按「连接超时」算。

    国际线路偶尔会卡住，不能让一个来源拖住整轮。被放弃的请求会在后台自己结束。
    """
    if not sources:
        return []
    pool = ThreadPoolExecutor(max_workers=min(12, len(sources)))
    futures = [pool.submit(_fetch_safe, source, timeout) for source in sources]
    pool.shutdown(wait=False)
    deadline = time.time() + budget
    results = []
    for source, future in zip(sources, futures):
        try:
            results.append(future.result(timeout=max(0.0, deadline - time.time())))
        except FutureTimeoutError:
            results.append((source, [], "连接超时"))
        except Exception as exc:            # 理论上不会走到，保险起见
            results.append((source, [], _describe(exc)))
    return results


def crawl(context_date=None, timeout=None, sources=None):
    """抓取所有（或指定的）来源并归档，返回一份报告。"""
    settings = store.load_settings()
    if timeout is None:
        timeout = float(settings.get("fetch_timeout") or 12)
    if context_date and not store.valid_date(context_date):
        context_date = None
    if sources is None:
        sources = [s for s in store.load_sources() if s.get("enabled", True)]
    sources = [s for s in sources if s.get("url")]

    started = time.time()
    results = _fetch_all(sources, timeout, FIRST_PASS_BUDGET)

    # 网络波动造成的失败补抓一轮；地址失效、被站点拒绝这类下次也一样，就不补了
    retry = [source for source, _items, error in results if error and _is_transient(error)]
    if retry:
        second = {}
        for result in _fetch_all(retry, timeout, RETRY_PASS_BUDGET):
            second[result[0]["id"]] = result
        results = [second.get(source["id"], (source, items, error))
                   for source, items, error in results]

    report = {
        "started_at": datetime.fromtimestamp(started).astimezone().isoformat(timespec="seconds"),
        "duration_ms": int((time.time() - started) * 1000),
        "retried": len(retry),
        "sources": [],
        "ok_count": 0,
        "fail_count": 0,
        "added": {},
        "added_total": 0,
        "skipped_sealed": 0,
    }
    stamp = store.now_iso()
    pending = []
    for source, items, error in results:
        report["sources"].append({
            "id": source["id"], "name": source["name"],
            "ok": error is None, "count": len(items), "error": error,
        })
        if error is None:
            report["ok_count"] += 1
        else:
            report["fail_count"] += 1
        # 记下最近几次的结果，给「来源管理」判断一个来源稳不稳定
        entry = LAST_RESULTS.setdefault(source["id"], {"history": []})
        entry.update({"at": stamp, "ok": error is None, "count": len(items), "error": error})
        entry["history"] = (entry.get("history", []) + ["ok" if error is None else "fail"])[-6:]
        if items:
            pending.append((source, items))
    if pending:
        added, skipped = file_items(pending, context_date or store.today())
        report["added"] = added
        report["added_total"] = sum(added.values())
        report["skipped_sealed"] = skipped
    return report


# ---------- 命令行 ----------

def _console_utf8():
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass


def list_sources(timeout):
    """逐个来源测试一遍，打印每个来源抓到多少条、时间范围、示例标题。"""
    store.ensure_dirs()
    sources = [s for s in store.load_sources() if s.get("url")]
    with ThreadPoolExecutor(max_workers=min(12, len(sources))) as pool:
        results = list(pool.map(lambda s: _fetch_safe(s, timeout), sources))
    for source, items, error in results:
        mark = "开" if source.get("enabled", True) else "关"
        name = source["name"]
        if error:
            print("[%s] x  %-16s %s" % (mark, name, error))
            continue
        stamps = sorted(i["published"] for i in items if i.get("published"))
        span = ""
        if stamps:
            fmt = lambda dt: dt.astimezone().strftime("%m-%d %H:%M")
            span = "%s ~ %s" % (fmt(stamps[0]), fmt(stamps[-1]))
        sample = ("   | " + items[0]["title"][:46]) if items else ""
        print("[{0}] ok {1:16s} {2:4d} 条  {3}{4}".format(mark, name, len(items), span, sample))


def main(argv=None):
    parser = argparse.ArgumentParser(description="科技圈大事记 · 抓取器")
    parser.add_argument("--list", action="store_true", help="逐个来源测试连通性，不写入文件")
    parser.add_argument("--source", action="append", help="只抓指定的来源（可以写多个）")
    parser.add_argument("--date", help="没有发布时间的条目归到这一天，默认今天")
    parser.add_argument("--timeout", type=float, help="单个来源的超时秒数")
    args = parser.parse_args(argv)
    _console_utf8()
    store.ensure_dirs()

    if args.list:
        list_sources(args.timeout or 20)
        return 0

    sources = None
    if args.source:
        by_id = {s["id"]: s for s in store.load_sources()}
        sources = []
        for sid in args.source:
            if sid in by_id:
                sources.append(by_id[sid])
            else:
                print("没有这个来源：%s" % sid)
        if not sources:
            return 1

    report = crawl(args.date, args.timeout, sources)
    for entry in report["sources"]:
        if entry["ok"]:
            print("ok  {0:16s} {1:4d} 条".format(entry["name"], entry["count"]))
        else:
            print("x   {0:16s} {1}".format(entry["name"], entry["error"]))
    print("-" * 48)
    print("来源：%d 个成功，%d 个失败；用时 %.1f 秒" % (
        report["ok_count"], report["fail_count"], report["duration_ms"] / 1000.0))
    if report["added"]:
        for date in sorted(report["added"], reverse=True):
            print("  %s 新增 %d 条" % (date, report["added"][date]))
    else:
        print("  没有新条目")
    if report["skipped_sealed"]:
        print("  另有 %d 条属于已封存的日期，已跳过" % report["skipped_sealed"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
