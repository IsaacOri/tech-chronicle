# -*- coding: utf-8 -*-
"""数据存取层。

所有数据都是 data/ 目录下可直接阅读的 JSON 文本文件：

    data/sources.json        生效的来源列表（首次运行时从项目根目录的 sources.json 复制）
    data/settings.json       设置（自动刷新间隔、关注关键词、上次获取时间等）
    data/inbox/<日期>.json   这一天抓到的全部快讯，以及聚类得到的「多源热点」
    data/days/<日期>.json    这一天的档案：是否封存、AI 整理的精选等

只依赖标准库。文件会在外部被改动（比如 AI 直接写文件），所以读取时按修改时间做缓存。
"""
import copy
import json
import os
import re
import threading
from datetime import datetime

ROOT = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(ROOT, "data")
INBOX_DIR = os.path.join(DATA_DIR, "inbox")
DAYS_DIR = os.path.join(DATA_DIR, "days")
SOURCES_TEMPLATE = os.path.join(ROOT, "sources.json")
SOURCES_FILE = os.path.join(DATA_DIR, "sources.json")
SETTINGS_FILE = os.path.join(DATA_DIR, "settings.json")

# 所有数据读写都经过这把锁。用 RLock 是因为函数之间会互相调用。
LOCK = threading.RLock()

DEFAULT_SETTINGS = {
    "auto_fetch_minutes": 30,   # 自动刷新间隔（分钟），0 表示关闭
    "fetch_timeout": 12,        # 单个来源的超时秒数
    "last_fetch_at": None,
    "keywords": [],             # 关注关键词：标题里含有这些词的快讯排在最前面
}

_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_json_cache = {}      # 路径 -> (修改时间, 解析结果)
_summary_cache = {}   # 日期 -> ((inbox 修改时间, day 修改时间), 摘要)


# ---------- 时间 ----------

def now():
    return datetime.now().astimezone()


def now_iso():
    return now().isoformat(timespec="seconds")


def today():
    return now().strftime("%Y-%m-%d")


def valid_date(text):
    if not isinstance(text, str) or not _DATE_RE.match(text):
        return False
    try:
        datetime.strptime(text, "%Y-%m-%d")
    except ValueError:
        return False
    return True


# ---------- 目录与原子读写 ----------

def ensure_dirs():
    for d in (DATA_DIR, INBOX_DIR, DAYS_DIR):
        os.makedirs(d, exist_ok=True)


def _read(path, default):
    """读一个 JSON 文件。文件不存在或暂时读不出来时返回 default。"""
    with LOCK:
        try:
            mtime = os.path.getmtime(path)
        except OSError:
            _json_cache.pop(path, None)
            return default
        hit = _json_cache.get(path)
        if hit is None or hit[0] != mtime:
            try:
                with open(path, "r", encoding="utf-8-sig") as f:
                    data = json.load(f)
            except (OSError, ValueError):
                return default
            _json_cache[path] = (mtime, data)
        return copy.deepcopy(_json_cache[path][1])


def _write(path, data):
    """先写临时文件再改名，避免写到一半时断电留下坏文件。"""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
        f.write("\n")
    os.replace(tmp, path)
    _json_cache.pop(path, None)


# ---------- 快讯（inbox） ----------

def inbox_path(date):
    return os.path.join(INBOX_DIR, date + ".json")


def day_path(date):
    return os.path.join(DAYS_DIR, date + ".json")


def load_inbox(date):
    data = _read(inbox_path(date), None)
    if not isinstance(data, dict):
        return None
    if not isinstance(data.get("items"), list):
        data["items"] = []
    if not isinstance(data.get("clusters"), list):
        data["clusters"] = []
    return data


def save_inbox(date, inbox):
    inbox["date"] = date
    _write(inbox_path(date), inbox)


# ---------- 日期档案（day） ----------

def new_day(date):
    stamp = now_iso()
    return {
        "date": date,
        "status": "dynamic",       # dynamic（动态）或 sealed（已封存）
        "sealed_at": None,
        "headline": "",            # 当日最重要的一件事，一句话
        "summary": "",             # 当日综述
        "events": [],              # 精选事件，见 AGENTS.md
        "created_at": stamp,
        "updated_at": stamp,
    }


def load_day(date):
    data = _read(day_path(date), None)
    return data if isinstance(data, dict) else None


def save_day(date, day):
    day["date"] = date
    _write(day_path(date), day)


def is_sealed(date):
    day = load_day(date)
    return bool(day and day.get("status") == "sealed")


# ---------- 列表 ----------

def all_dates():
    """所有有记录的日期，从新到旧。"""
    dates = set()
    for folder in (INBOX_DIR, DAYS_DIR):
        try:
            names = os.listdir(folder)
        except OSError:
            continue
        for name in names:
            if name.endswith(".json") and valid_date(name[:-5]):
                dates.add(name[:-5])
    return sorted(dates, reverse=True)


def _mtime(path):
    try:
        return os.path.getmtime(path)
    except OSError:
        return None


def day_summary(date):
    """时间线里一行的摘要。按文件修改时间缓存，避免每次都解析整个 inbox。"""
    with LOCK:
        im, dm = _mtime(inbox_path(date)), _mtime(day_path(date))
        hit = _summary_cache.get(date)
        if hit and hit[0] == (im, dm):
            return hit[1]
        inbox = load_inbox(date) if im else None
        day = load_day(date) if dm else None
        day = day or {}
        items = inbox["items"] if inbox else []
        summary = {
            "date": date,
            "status": day.get("status") or "dynamic",
            "sealed_at": day.get("sealed_at"),
            "events": len(day.get("events") or []),
            "headline": day.get("headline") or "",
            "items": len(items),
            "sources": len({i.get("source") for i in items}),
            "hot": sum(1 for c in (inbox["clusters"] if inbox else []) if c.get("n_sources", 0) >= 2),
            "last_fetched_at": inbox.get("last_fetched_at") if inbox else None,
        }
        _summary_cache[date] = ((im, dm), summary)
        return summary


def list_days():
    return [day_summary(date) for date in all_dates()]


# ---------- 设置与来源 ----------

def load_settings():
    settings = dict(DEFAULT_SETTINGS)
    saved = _read(SETTINGS_FILE, {})
    if isinstance(saved, dict):
        settings.update(saved)
    return settings


def save_settings(settings):
    _write(SETTINGS_FILE, settings)


def load_sources():
    """生效的来源列表。模板里新增的来源会自动补充进来，内置来源缺的字段也会补上，
    用户自己的改动（开关、备注、自己加的来源）保留。"""
    ensure_dirs()
    with LOCK:
        data = _read(SOURCES_FILE, None)
        changed = False
        if not isinstance(data, list):
            data, changed = [], True
        have = {}
        for entry in data:
            if isinstance(entry, dict) and entry.get("id"):
                have[entry["id"]] = entry
        template = _read(SOURCES_TEMPLATE, [])
        for item in template if isinstance(template, list) else []:
            # 以 "_" 开头的是模板里的说明条目，不是来源
            if not isinstance(item, dict):
                continue
            sid = item.get("id")
            if not sid or sid.startswith("_") or not item.get("url"):
                continue
            if sid not in have:
                data.append(dict(item))
                have[sid] = data[-1]
                changed = True
            elif not have[sid].get("custom"):
                for key, value in item.items():
                    if key not in have[sid]:
                        have[sid][key] = value
                        changed = True
        if changed:
            save_sources(data)
        return data


def save_sources(sources):
    _write(SOURCES_FILE, sources)
