# -*- coding: utf-8 -*-
"""本地服务：给网页提供数据接口，并在后台定时抓取。

只用 Python 标准库。启动方式：

    python server.py              # 启动后访问 http://127.0.0.1:8765
    python server.py --open       # 启动并自动打开浏览器（start.bat 用的是这个）
    python server.py --no-fetch   # 启动时不自动抓取（平时不需要）

默认只监听本机 127.0.0.1，局域网里的其他设备访问不到。想从别的设备访问（手机、放在 NAS 上
长期运行）最简单的办法是 Tailscale：它分配的地址和设备名默认就是允许的，不用额外配置。
需要让局域网里的设备直接访问时，用 --listen 0.0.0.0 加 --allow-host。
"""
import argparse
import hashlib
import ipaddress
import json
import os
import re
import sys
import threading
import time
import traceback
import urllib.parse
import urllib.request
import webbrowser
from datetime import datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import cluster
import crawler
import store

APP = "tech-chronicle"
VERSION = "1.1.0"
DEFAULT_PORT = 8765
WEB_DIR = os.path.join(store.ROOT, "web")
MAX_BODY = 4 * 1024 * 1024
SCHEDULER_TICK = 15          # 后台线程每隔多少秒检查一次是否到了自动抓取的时间

FETCH_LOCK = threading.Lock()   # 同一时刻只允许一次抓取
STATE = {"fetching": False, "next_auto_fetch_at": None}
SKIP_STARTUP_FETCH = False

# --allow-host 传进来的额外允许访问的地址，见 _host_allowed
ALLOWED_HOSTS = []
_LOOPBACK = {"127.0.0.1", "localhost", "::1"}
# Tailscale 给每台设备分配的地址段（IPv4 和 IPv6）和它的设备名后缀（xxx.ts.net）。
# 网站只监听本机时，外面的请求只有 Tailscale 能转进来，所以这些地址一律放行，
# 放在 NAS 上运行时不用再配置。
_TS_NETS = (ipaddress.ip_network("100.64.0.0/10"), ipaddress.ip_network("fd7a:115c:a1e0::/48"))

_DAY_RE = re.compile(r"^/api/day/(\d{4}-\d{2}-\d{2})$")
_SEAL_RE = re.compile(r"^/api/day/(\d{4}-\d{2}-\d{2})/(seal|unseal)$")
_ID_RE = re.compile(r"^[a-z0-9_]{1,40}$")

CONTENT_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".ico": "image/x-icon",
    ".woff2": "font/woff2",
    ".txt": "text/plain; charset=utf-8",
}


class ApiError(Exception):
    """能直接展示给用户的错误。"""

    def __init__(self, status, message):
        super().__init__(message)
        self.status = status
        self.message = message


# ---------- 抓取 ----------

def run_fetch(context_date=None):
    """抓取一轮并归档。已经有一轮在进行时直接报错，不排队。"""
    if context_date and not store.valid_date(context_date):
        raise ApiError(400, "日期格式不对")
    if not FETCH_LOCK.acquire(blocking=False):
        raise ApiError(409, "正在获取中，请等这一轮结束再试")
    STATE["fetching"] = True
    try:
        report = crawler.crawl(context_date)
        with store.LOCK:
            settings = store.load_settings()
            settings["last_fetch_at"] = store.now_iso()
            store.save_settings(settings)
        return report
    except Exception as exc:
        traceback.print_exc()
        raise ApiError(500, "获取失败：%s" % exc)
    finally:
        STATE["fetching"] = False
        FETCH_LOCK.release()


def _wait_fetch_idle(timeout=60):
    """如果正好有一轮抓取在进行，等它结束（封存前要确保它的结果已经写进去了）。"""
    end = time.time() + timeout
    while FETCH_LOCK.locked() and time.time() < end:
        time.sleep(0.2)


def _parse_iso(text):
    try:
        return datetime.fromisoformat(text)
    except (TypeError, ValueError):
        return None


def scheduler_loop():
    """后台线程：按设置的间隔自动抓取。

    服务刚启动时，如果距离上一次抓取已经超过间隔（比如早上第一次打开），先抓一轮。
    """
    first = True
    while True:
        try:
            interval = float(store.load_settings().get("auto_fetch_minutes") or 0)
            if interval > 0:
                settings = store.load_settings()
                last = _parse_iso(settings.get("last_fetch_at"))
                now = store.now()
                due = last is None or (now - last).total_seconds() >= interval * 60
                if due and not FETCH_LOCK.locked():
                    if first and SKIP_STARTUP_FETCH:
                        # 把「现在」当作上一次抓取时间，下一轮就是在一个间隔之后
                        with store.LOCK:
                            settings["last_fetch_at"] = store.now_iso()
                            store.save_settings(settings)
                    else:
                        try:
                            run_fetch()
                        except Exception:
                            traceback.print_exc()
                    settings = store.load_settings()
                    last = _parse_iso(settings.get("last_fetch_at"))
                if last:
                    STATE["next_auto_fetch_at"] = (last + timedelta(minutes=interval)).isoformat(timespec="seconds")
                else:
                    STATE["next_auto_fetch_at"] = None
            else:
                STATE["next_auto_fetch_at"] = None
        except Exception:
            traceback.print_exc()
        first = False
        time.sleep(SCHEDULER_TICK)


# ---------- 数据接口 ----------

def app_state():
    settings = store.load_settings()
    return {
        "app": APP,
        "version": VERSION,
        "today": store.today(),
        "now": store.now_iso(),
        "fetching": STATE["fetching"],
        "last_fetch_at": settings.get("last_fetch_at"),
        "next_auto_fetch_at": STATE["next_auto_fetch_at"],
        "auto_fetch_minutes": settings.get("auto_fetch_minutes") or 0,
        "keywords": settings.get("keywords") or [],
        "source_count": sum(1 for s in store.load_sources() if s.get("enabled", True) and s.get("url")),
        "days": store.list_days(),
    }


def app_day(date):
    if not store.valid_date(date):
        raise ApiError(400, "日期格式不对，应该是 YYYY-MM-DD")
    today = store.today()
    inbox = store.load_inbox(date)
    day = store.load_day(date)
    sealed = bool(day and day.get("status") == "sealed")
    # 聚类算法升级之后，还没封存的日子在第一次查看时自动重算
    if inbox and not sealed and (inbox.get("cluster_algo") != cluster.ALGO
                                 or (inbox["items"] and not inbox.get("clusters"))):
        with store.LOCK:
            inbox = store.load_inbox(date)
            inbox["cluster_algo"] = cluster.ALGO
            inbox["clusters"] = cluster.build(inbox["items"])
            store.save_inbox(date, inbox)
    return {
        "date": date,
        "today": today,
        "is_today": date == today,
        "is_past": date < today,
        "sealed": sealed,
        "can_seal": date < today and not sealed,
        "record": day,
        "inbox": inbox,
    }


def upgrade_clusters():
    """聚类算法升级后，把还没封存的日子按新算法重算一遍，左侧列表里的热点数才会一起更新。"""
    for date in store.all_dates():
        with store.LOCK:
            inbox = store.load_inbox(date)
            if not inbox or not inbox.get("items") or inbox.get("cluster_algo") == cluster.ALGO:
                continue
            day = store.load_day(date)
            if day and day.get("status") == "sealed":
                continue
            inbox["cluster_algo"] = cluster.ALGO
            inbox["clusters"] = cluster.build(inbox["items"])
            store.save_inbox(date, inbox)


def search(query, limit=80):
    """在所有日期的快讯标题和精选事件里搜索。多个关键词用空格隔开，要全部包含。"""
    words = [w for w in str(query or "").lower().split() if w]
    if not words:
        return []
    results = []
    for date in store.all_dates():
        day = store.load_day(date)
        for event in (day or {}).get("events") or []:
            text = "%s %s" % (event.get("title", ""), event.get("summary", ""))
            if all(w in text.lower() for w in words):
                results.append({"date": date, "kind": "event", "title": event.get("title", ""),
                                "url": event.get("url") or "", "source": event.get("source") or "精选"})
        inbox = store.load_inbox(date)
        for item in (inbox or {}).get("items", []):
            if all(w in item["title"].lower() for w in words):
                results.append({"date": date, "kind": "item", "title": item["title"],
                                "url": item.get("url") or "", "source": item.get("source_name") or "",
                                "published": item.get("published")})
        if len(results) >= limit * 3:
            break
    return results[:limit]


def sources_with_status():
    out = []
    for source in store.load_sources():
        if not source.get("url"):
            continue
        out.append({
            "id": source["id"], "name": source["name"], "url": source["url"],
            "lang": source.get("lang") or "zh", "enabled": bool(source.get("enabled", True)),
            "note": source.get("note") or "", "custom": bool(source.get("custom")),
            "last": crawler.LAST_RESULTS.get(source["id"]),
        })
    return out


def _text(value, limit, name, required=False):
    if value is None:
        value = ""
    if not isinstance(value, str):
        raise ApiError(400, "%s需要是文字" % name)
    value = value.strip()
    if required and not value:
        raise ApiError(400, "%s不能为空" % name)
    if len(value) > limit:
        raise ApiError(400, "%s太长了（最多 %d 字）" % (name, limit))
    return value


def _url(value, name="链接", required=False):
    value = _text(value, 2000, name)
    if value and not value.startswith(("http://", "https://")):
        raise ApiError(400, "%s需要以 http:// 或 https:// 开头" % name)
    if required and not value:
        raise ApiError(400, "%s不能为空" % name)
    return value


def save_record(date, payload):
    """保存一天的档案（当日要点、综述、精选事件）。通常是 AI 在调用。"""
    if not isinstance(payload, dict):
        raise ApiError(400, "数据需要是一个对象")
    events_in = payload.get("events", [])
    if not isinstance(events_in, list):
        raise ApiError(400, "events 需要是列表")
    if len(events_in) > 300:
        raise ApiError(400, "精选事件太多了")
    events = []
    for entry in events_in:
        if not isinstance(entry, dict):
            raise ApiError(400, "每条事件需要是一个对象")
        tags = entry.get("tags") or []
        if not isinstance(tags, list):
            raise ApiError(400, "tags 需要是列表")
        try:
            impact = int(entry.get("impact", 2))
        except (TypeError, ValueError):
            impact = 2
        event_id = entry.get("id")
        if not isinstance(event_id, str) or not _ID_RE.match(event_id):
            event_id = "e" + hashlib.sha1(
                ("%s|%s" % (date, entry.get("title", ""))).encode("utf-8")).hexdigest()[:10]
        events.append({
            "id": event_id,
            "title": _text(entry.get("title"), 300, "事件标题", required=True),
            "summary": _text(entry.get("summary"), 3000, "事件简介"),
            "source": _text(entry.get("source"), 100, "来源"),
            "url": _url(entry.get("url")),
            "tags": [_text(t, 30, "标签") for t in tags if _text(t, 30, "标签")][:12],
            "impact": max(1, min(3, impact)),
            "time": _text(entry.get("time"), 10, "时间"),
        })
    with store.LOCK:
        day = store.load_day(date) or store.new_day(date)
        if day.get("status") == "sealed":
            raise ApiError(409, "这一天已经封存，修改之前请先解封")
        day["headline"] = _text(payload.get("headline"), 200, "当日要点")
        day["summary"] = _text(payload.get("summary"), 5000, "当日综述")
        day["events"] = events
        day["updated_at"] = store.now_iso()
        store.save_day(date, day)
        return day


def seal(date, fetch_first=True):
    """封存一天：先尽量补抓一次，然后冻结。"""
    if not store.valid_date(date):
        raise ApiError(400, "日期格式不对")
    if date >= store.today():
        raise ApiError(400, "今天还在进行中，明天起才能封存")
    note = None
    if fetch_first:
        if FETCH_LOCK.locked():
            _wait_fetch_idle()
            note = "fetched_by_other"
        else:
            try:
                report = run_fetch(date)
                note = "fetched" if report["fail_count"] == 0 else "fetched_partial"
            except ApiError as exc:
                note = "fetch_failed: %s" % exc.message
    with store.LOCK:
        day = store.load_day(date) or store.new_day(date)
        day["status"] = "sealed"
        day["sealed_at"] = store.now_iso()
        day["updated_at"] = day["sealed_at"]
        store.save_day(date, day)
        return {"record": day, "note": note}


def unseal(date):
    if not store.valid_date(date):
        raise ApiError(400, "日期格式不对")
    with store.LOCK:
        day = store.load_day(date) or store.new_day(date)
        if day.get("status") != "sealed":
            raise ApiError(409, "这一天本来就没有封存")
        day["status"] = "dynamic"
        day["sealed_at"] = None
        day["updated_at"] = store.now_iso()
        store.save_day(date, day)
        return {"record": day}


def toggle_source(source_id, enabled):
    with store.LOCK:
        sources = store.load_sources()
        for source in sources:
            if source["id"] == source_id:
                source["enabled"] = bool(enabled)
                store.save_sources(sources)
                return {"id": source_id, "enabled": bool(enabled)}
    raise ApiError(404, "没有这个来源")


def add_source(name, url):
    name = _text(name, 40, "名称", required=True)
    url = _url(url, "订阅地址", required=True)
    try:
        probe = crawler.probe_url(url)
    except crawler.FetchError as exc:
        raise ApiError(400, "这个地址用不了：%s" % exc)
    parts = urllib.parse.urlsplit(url)
    with store.LOCK:
        sources = store.load_sources()
        if any(s.get("url") == url for s in sources):
            raise ApiError(409, "这个订阅地址已经添加过了")
        source = {
            "id": "c_" + hashlib.sha1(url.encode("utf-8")).hexdigest()[:10],
            "name": name,
            "url": url,
            "lang": probe.get("lang") or "zh",
            "enabled": True,
            "custom": True,
            "home": "%s://%s/" % (parts.scheme, parts.netloc),
        }
        sources.append(source)
        store.save_sources(sources)
    return source


def delete_source(source_id):
    with store.LOCK:
        sources = store.load_sources()
        for source in sources:
            if source["id"] == source_id:
                if not source.get("custom"):
                    raise ApiError(400, "内置来源只能开关，不能删除")
                sources.remove(source)
                store.save_sources(sources)
                return {"id": source_id}
    raise ApiError(404, "没有这个来源")


MAX_KEYWORDS = 50          # 关注关键词最多多少个
KEYWORD_LEN = 30           # 每个关键词最多多少个字


def _clean_keywords(value):
    """整理关注关键词：去掉首尾空白、不分大小写去重。"""
    if not isinstance(value, list):
        raise ApiError(400, "关键词需要是列表")
    out, seen = [], set()
    for item in value:
        if not isinstance(item, str):
            raise ApiError(400, "每个关键词需要是文字")
        word = item.strip()
        if not word:
            continue
        if len(word) > KEYWORD_LEN:
            raise ApiError(400, "每个关键词最多 %d 个字" % KEYWORD_LEN)
        if word.lower() in seen:
            continue
        seen.add(word.lower())
        out.append(word)
    if len(out) > MAX_KEYWORDS:
        raise ApiError(400, "关键词最多 %d 个" % MAX_KEYWORDS)
    return out


def save_settings(payload):
    """保存设置。只改请求里带了的项：auto_fetch_minutes（自动刷新间隔）或 keywords（关注关键词）。"""
    if not isinstance(payload, dict):
        raise ApiError(400, "数据需要是一个对象")
    updated = {}
    if "auto_fetch_minutes" in payload:
        try:
            minutes = int(payload.get("auto_fetch_minutes", 30))
        except (TypeError, ValueError):
            raise ApiError(400, "自动刷新间隔需要是整数")
        updated["auto_fetch_minutes"] = max(0, min(24 * 60, minutes))
    if "keywords" in payload:
        updated["keywords"] = _clean_keywords(payload.get("keywords"))
    if not updated:
        raise ApiError(400, "没有要保存的设置")
    with store.LOCK:
        settings = store.load_settings()
        settings.update(updated)
        store.save_settings(settings)
    return updated


def _split_host(text):
    """把 Host / Origin 里的「主机名:端口」拆开：返回 (主机名, 端口)，都转成小写。"""
    text = (text or "").strip().lower()
    if text.startswith("["):                     # [IPv6 地址]:端口
        hostname, _sep, rest = text[1:].partition("]")
        return hostname, rest.lstrip(":")
    hostname, sep, port = text.rpartition(":")
    return (hostname, port) if sep else (text, "")


def _host_allowed(host):
    """这个 Host / Origin 是不是这个网站自己的地址。

    默认只认本机地址和 Tailscale 里的地址（100.64.0.0/10 段的 IP、*.ts.net 的设备名），
    --allow-host 可以再加，比如 nas.local 或 *.example.com（带不带端口都行）。
    校验它是为了防「DNS 重绑定」：别的网页不能把自己的域名解析到本机，再冒充本网站调用接口。
    """
    hostname, port = _split_host(host)
    if hostname in _LOOPBACK:
        return True
    try:
        address = ipaddress.ip_address(hostname)
    except ValueError:
        address = None
    if address is not None and any(address.version == net.version and address in net for net in _TS_NETS):
        return True
    if hostname.endswith(".ts.net"):
        return True
    for rule in ALLOWED_HOSTS:
        name, rule_port = _split_host(rule)
        if rule_port and port and rule_port != port:
            continue
        if name.startswith("*."):
            if hostname.endswith(name[1:]):
                return True
        elif hostname == name:
            return True
    return False


# ---------- HTTP ----------

class Handler(BaseHTTPRequestHandler):
    server_version = "TechChronicle/" + VERSION

    def log_message(self, fmt, *args):
        # 静态文件不记日志，只记接口调用和出错，控制台清爽一些
        code = str(args[1]) if len(args) > 1 else ""
        if (self.command == "POST" and self.path.startswith("/api/")) or (code and code[0] not in "23"):
            sys.stderr.write("%s  %s %s -> %s\n" % (time.strftime("%H:%M:%S"), self.command, self.path, code))

    def do_GET(self):
        self._route("GET")

    def do_POST(self):
        self._route("POST")

    def _route(self, method):
        try:
            self._check_host()
            url = urllib.parse.urlsplit(self.path)
            path = urllib.parse.unquote(url.path)
            if method == "GET" and not path.startswith("/api/"):
                self._static(path)
                return
            body = self._read_json() if method == "POST" else None
            if method == "POST":
                self._check_origin()
            query = urllib.parse.parse_qs(url.query)
            if path == "/api/ping":
                result = {"app": APP, "version": VERSION}
            elif path == "/api/state":
                result = app_state()
            elif path == "/api/day" and method == "GET":
                raise ApiError(400, "缺少日期")
            elif _DAY_RE.match(path) and method == "GET":
                result = app_day(_DAY_RE.match(path).group(1))
            elif _DAY_RE.match(path) and method == "POST":
                result = {"record": save_record(_DAY_RE.match(path).group(1), body)}
            elif _SEAL_RE.match(path) and method == "POST":
                date, action = _SEAL_RE.match(path).groups()
                if action == "seal":
                    result = seal(date, bool((body or {}).get("fetch_first", True)))
                else:
                    result = unseal(date)
            elif path == "/api/fetch" and method == "POST":
                result = run_fetch((body or {}).get("date") or None)
            elif path == "/api/search" and method == "GET":
                result = {"results": search(query.get("q", [""])[0])}
            elif path == "/api/sources" and method == "GET":
                result = {"sources": sources_with_status()}
            elif path == "/api/sources/toggle" and method == "POST":
                result = toggle_source(_need(body, "id"), bool(body.get("enabled", True)))
            elif path == "/api/sources/add" and method == "POST":
                result = add_source((body or {}).get("name"), (body or {}).get("url"))
            elif path == "/api/sources/delete" and method == "POST":
                result = delete_source(_need(body, "id"))
            elif path == "/api/sources/test" and method == "POST":
                try:
                    result = crawler.probe_url(_url((body or {}).get("url"), "订阅地址", required=True))
                except crawler.FetchError as exc:
                    raise ApiError(400, "这个地址用不了：%s" % exc)
            elif path == "/api/settings" and method == "POST":
                result = save_settings(body)
            else:
                raise ApiError(404, "接口不存在")
            self._send_json(200, dict(result, ok=True))
        except ApiError as exc:
            self._send_json(exc.status, {"ok": False, "error": exc.message})
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            pass
        except Exception as exc:
            traceback.print_exc()
            self._send_json(500, {"ok": False, "error": "服务出了点问题：%s" % exc})

    # ---- 安全：只接受指向这个网站自己地址的请求（防「DNS 重绑定」） ----

    def _check_host(self):
        if not _host_allowed(self.headers.get("Host")):
            raise ApiError(403, "只接受指向本网站地址的请求")

    def _check_origin(self):
        origin = (self.headers.get("Origin") or "").strip().lower()
        if not origin:
            return
        for scheme in ("https://", "http://"):
            if origin.startswith(scheme):
                if _host_allowed(origin[len(scheme):].rstrip("/")):
                    return
                break
        raise ApiError(403, "只接受来自本网站页面的请求")

    # ---- 收发 ----

    def _read_json(self):
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = 0
        if length <= 0:
            return {}
        if length > MAX_BODY:
            raise ApiError(413, "请求内容太大")
        raw = self.rfile.read(length)
        try:
            data = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            raise ApiError(400, "请求数据不是有效的 JSON")
        if not isinstance(data, dict):
            raise ApiError(400, "请求数据需要是一个对象")
        return data

    def _send_json(self, status, obj):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _static(self, path):
        rel = "index.html" if path in ("", "/") else path.lstrip("/")
        full = os.path.normpath(os.path.join(WEB_DIR, *rel.split("/")))
        try:
            inside = os.path.commonpath([WEB_DIR, full]) == WEB_DIR
        except ValueError:
            inside = False
        if not inside or not os.path.isfile(full):
            self._send_json(404, {"ok": False, "error": "页面不存在"})
            return
        with open(full, "rb") as f:
            body = f.read()
        ctype = CONTENT_TYPES.get(os.path.splitext(full)[1].lower(), "application/octet-stream")
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-cache")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)


def _need(body, key):
    value = (body or {}).get(key)
    if not isinstance(value, str) or not value:
        raise ApiError(400, "缺少 %s" % key)
    return value


# ---------- 启动 ----------

def _already_running(port):
    try:
        with urllib.request.urlopen("http://127.0.0.1:%d/api/ping" % port, timeout=1.5) as response:
            data = json.loads(response.read().decode("utf-8"))
        return data.get("app") == APP
    except Exception:
        return False


def main(argv=None):
    global SKIP_STARTUP_FETCH, ALLOWED_HOSTS
    parser = argparse.ArgumentParser(description="科技圈大事记 · 本地服务")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT, help="端口，默认 %d" % DEFAULT_PORT)
    parser.add_argument("--open", action="store_true", help="启动后自动打开浏览器")
    parser.add_argument("--no-fetch", action="store_true", help="启动时不自动抓取")
    parser.add_argument("--listen", default="127.0.0.1", metavar="地址",
                        help="监听地址，默认 127.0.0.1（只有本机能访问）；写 0.0.0.0 则局域网里的设备也能访问")
    parser.add_argument("--allow-host", action="append", default=[], metavar="地址",
                        help="额外允许访问的地址，可以写多次，例如 nas.local 或 *.example.com")
    args = parser.parse_args(argv)
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass
    SKIP_STARTUP_FETCH = args.no_fetch
    ALLOWED_HOSTS = [rule for rule in args.allow_host if rule and rule.strip()]

    if _already_running(args.port):
        print("服务已经在运行了，直接打开浏览器即可。", flush=True)
        if args.open:
            webbrowser.open("http://127.0.0.1:%d/" % args.port)
        return 0

    store.ensure_dirs()
    store.load_sources()
    upgrade_clusters()
    try:
        httpd = ThreadingHTTPServer((args.listen, args.port), Handler)
    except OSError:
        # 默认端口被别的程序占着：往后找一个能用的
        httpd = None
        for port in range(args.port + 1, args.port + 30):
            try:
                httpd = ThreadingHTTPServer((args.listen, port), Handler)
                break
            except OSError:
                continue
        if httpd is None:
            print("找不到可用的端口（%d 起连续 30 个都被占用），请用 --port 另指定一个。" % args.port)
            return 1
    httpd.daemon_threads = True
    port = httpd.server_address[1]
    shown = "127.0.0.1" if args.listen in ("127.0.0.1", "0.0.0.0", "::", "localhost") else args.listen
    url = "http://%s:%d/" % (shown, port)

    threading.Thread(target=scheduler_loop, daemon=True).start()
    if args.open:
        threading.Timer(0.8, lambda: webbrowser.open(url)).start()

    print("=" * 52)
    print("  科技圈大事记 · 本地服务已启动")
    print("  网页地址：%s" % url)
    print("  请保持这个窗口开着；关闭窗口网站就停了。")
    print("=" * 52, flush=True)
    try:
        httpd.serve_forever(poll_interval=0.5)
    except KeyboardInterrupt:
        print("\n已停止。")
    finally:
        httpd.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
