# -*- coding: utf-8 -*-
"""跨来源聚类：把「讲同一件事」的快讯归成一组，用来发现被多家同时报道的热点。

做法：
  1. 标题切成三部分：实体、英文/数字词元、中文二元组（中文没有分词库，用相邻两个字的
     组合代替，并记下位置）。
  2. entities.json 是常见科技公司 / 产品的中英文别名表（苹果 = Apple）。命中别名的片段
     会替换成统一的「实体」（以 "E:" 开头），所以中文标题和英文标题也能对上。
  3. 用 TF-IDF 给词元加权；出现太频繁的词（「发布」「公司」）直接丢掉。
  4. 标题按时间从新到旧逐条处理，和已有分组里的条目两两比较，判断是不是同一件事
     （见 _same_event），是就并入，否则新开一组。判断的依据是两条标题共同拥有几段
     「具体的片段」——连续的英文词或连续的中文；只对上一个产品名的多半只是同题材。

只用标准库，不联网。想调效果就改 entities.json、下面的常量或停用词表。
"""
import json
import math
import os
import re
import unicodedata
from collections import Counter
from datetime import datetime

import store

ALGO = "v7"            # 聚类算法版本；改动聚类逻辑时顺手改掉，旧结果会自动重算

# ---- 判断两条快讯是不是「同一件事」的规则 ----
# 「具体重合」= 两条标题共同拥有的、实体之外的片段：一段连续的英文词 / 版本号，或一段连续的中文。
# 同一件事通常共享 >= 2 个这样的片段；只共享 1 个（往往只是一个产品名）的多半只是同题材：
# 「Claude Opus 5.6 发布」和「Claude Opus 5.6 默认保留数据」共享的就只有产品名。
UNITS_MEDIUM = 2
SIM_MEDIUM = 0.22      # 具体重合 >= 2 时，相似度达到这个值就算同一件事
SIM_ONE_UNIT = 0.55    # 具体重合 == 1 时，要求措辞相当接近
# 只共享实体时的兜底（中英文标题经常只有公司 / 产品名能对上，比如 星舰 ↔ Starship）。
# 这条路径不看相似度：它衡量的只是实体在各自标题里的占比，对长标题不公平。
SAME_EVENT_HOURS = 36  # 只靠实体对上的两条，发布时间相差不能超过这么多小时
SAME_LANG_RARE = 2     # 两条是同一种语言却只对上了实体：这个实体当天还必须只出现这两次
# 一中一英却只对上了实体：至少有一方的标题得基本只在讲这个实体（「Starship Caught」），
# 否则「Uber 扩展合作」会和「Uber 如何验证智能体」这种只是顺带提到的粘在一起。
CROSS_LANG_SUBJECT = 0.4
# 只共享一个片段、但较短的那条标题的内容几乎全部出现在另一条里（「Kimi K3.2 Flash」就是
# 一条社区转帖的标题，正文是另一家的长标题）：这是同一篇文章的转帖，算同一件事。
CONTAIN_FULL = 0.7
# 太泛的词直接丢掉
MIN_MAX_DF = 8
MAX_DF_RATIO = 0.10

LEXICON_FILE = os.path.join(store.ROOT, "entities.json")

# 中文里几乎每条科技新闻都会出现的泛泛之词，不参与比较。
STOP_ZH = {
    "发布", "推出", "上线", "宣布", "正式", "回应", "表示", "将于", "首次", "全新", "最新",
    "一款", "新品", "公司", "集团", "产品", "用户", "支持", "功能", "相关", "目前", "已经",
    "还是", "可以", "没有", "这个", "一个", "怎么", "如何", "什么", "我们", "他们", "自己",
    "不会", "不能", "不要", "可能", "应该", "需要", "就是", "不是", "但是", "因为", "所以",
    "如果", "或者", "以及", "并且", "然后", "现在", "之后", "之前", "今天", "昨天", "明天",
    "今年", "明年", "去年", "近日", "日前", "当前", "一起", "一些", "非常", "更多", "所有",
    "全部", "其他", "另外", "同时", "其中", "这些", "那些", "关于", "对于", "由于", "通过",
    "进行", "开始", "成为", "作为", "使用", "采用", "提供", "公布", "透露", "消息", "报道",
    "网友", "大家", "曝光", "疑似", "称将", "称已", "不到", "超过", "接近", "达到", "以上",
    "以下", "方面", "问题", "情况", "方式", "部分", "内容", "时候", "这款", "该公", "亮相",
    "发布会", "新产", "款的", "款全", "布了", "布全", "布新", "出了", "出全", "出新", "称该",
    "英称", "高称", "达称", "为该", "技术", "行业", "市场", "未来", "发展", "体验", "升级",
    "系列", "版本", "系统", "平台", "服务", "全球", "中国", "美国", "人士",
    "安全", "漏洞", "更新", "修复", "智能", "人工", "大模", "模型", "手机", "电脑", "笔记",
    "平板", "手表", "耳机", "相机", "屏幕", "电池", "充电", "网络", "数据", "高管", "估值",
    "营收", "财报", "股价", "股票", "爆料", "重磅", "首个", "首款", "首家", "独家", "专访",
    "深度", "评论", "观点", "盘点", "一文", "读懂", "背后", "意味", "时代", "变革", "突破",
    "创新", "加速", "为何", "为什", "哪些", "哪个", "能否", "是否", "正在", "将会", "或将",
    "知情人", "网传", "官方", "否认", "确认", "证实", "完成", "签署", "达成", "合作",
}
# 这些字本身几乎没有信息量（的 / 了 / 在 / 一 …）。只由它们组成的二字组不算「具体片段」：
# 「下一轮技术升级在哪里」和「下一笔生意在哪里」靠「的下」「下一」「在哪里」就能凑出两个片段。
# 三个字以上的词不受影响（「上下文」「任天堂」里有别的字就行），它们照常参与相似度计算。
_WEAK_ZH = set("的了在是有和与及或将把被对从到为以上中下里一这那哪何不也都就还又再等个次"
               "之其于而则每任何所但虽即使已曾未无非没很太极较比让给向呢吧吗啊呀哦哈嘛啦们位名地得着另各某")

# 英文里的泛泛之词。发布类动词（launch / release…）故意保留：它们和版本号一起出现时
# 是判断「同一次发布」的有用线索。
STOP_EN = {
    "a", "an", "the", "to", "of", "in", "on", "for", "and", "or", "is", "are", "was", "were",
    "be", "been", "being", "has", "have", "had", "with", "at", "by", "from", "as", "its", "it",
    "this", "that", "these", "those", "will", "not", "but", "into", "over", "after", "before",
    "more", "most", "than", "up", "out", "new", "say", "just", "how", "why", "what", "you",
    "your", "vs", "via", "amid", "while", "still", "now", "here", "about", "first", "one",
    "two", "may", "can", "could", "would", "should", "do", "does", "did", "no", "so", "if",
    "her", "his", "their", "our", "my", "them", "they", "we", "us", "who", "which", "when",
    "where", "all", "any", "some", "get", "make", "made", "also", "like", "yes", "ok", "yet",
    "per", "off", "says", "said", "report", "reports", "reportedly", "using", "use", "used",
    "update", "updates", "security", "fix", "fixes", "bug", "bugs", "app", "apps", "feature",
    "features", "user", "users", "company", "companies", "deal", "deals", "billion", "million",
    "price", "prices", "free", "plan", "plans", "work", "works", "time", "best", "big", "major",
    "biggest", "tech", "technology", "online", "cloud", "data", "tool", "tools", "service",
    "services", "device", "devices", "phone", "phones", "laptop", "laptops", "watch", "pro",
    "max", "mini", "plus", "ultra", "air", "model", "models", "year", "years", "day", "days",
    "week", "weeks", "way", "ways", "part", "people", "world", "thing", "things", "open",
    "source", "open-source", "code", "test", "tests", "video", "videos", "photo", "photos",
    "game", "games", "player", "ceo", "chief", "court", "law", "lawsuit", "case", "government",
    "federal", "state", "country", "china", "us", "uk", "ai", "artificial", "intelligence",
    "smart", "digital", "future", "real", "human", "humans", "machine", "machines", "power",
    "powerful", "fast", "slow", "cheap", "low", "high", "cost", "costs", "back", "getting",
    "look", "looks", "seems", "got", "isnt", "dont", "cant", "wont", "heres", "theres", "thats", "youre",
    # 常见的虚词、时间副词和泛泛的名词
    "own", "website", "let", "turn", "won", "took", "without", "down", "shut", "soon", "late",
    "early", "around", "again", "away", "along", "upon", "within", "toward", "across", "behind",
    "beyond", "under", "above", "below", "next", "last", "past", "once", "ever", "never", "always",
    "often", "only", "too", "very", "quite", "really", "actually", "apparently", "basically",
    "essentially", "finally", "eventually", "allegedly", "seemingly", "previously", "currently",
    "recently", "earlier", "later", "today", "tonight", "yesterday", "well", "even", "much", "far",
    "long", "against", "between", "though", "although", "instead", "rather", "browser", "menu",
    "bar", "icon", "employee", "site", "web", "blog", "post", "story",
}

_LATIN_RE = re.compile(r"[a-z0-9]+(?:[._+-][a-z0-9]+)*")
_SEP_RE = re.compile(r"[._+-]")
_CJK_RE = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff]+")
_DIGIT_SPLIT_RE = re.compile(r"(?<=[a-z])(?=\d)")


_POSSESSIVE_RE = re.compile(r"['\u2019]s(?![a-z0-9])")


def _normalize(text):
    """全角转半角、转小写，去掉所有格的 's（Anna's → Anna），并把「ios18」写成「ios 18」。"""
    text = unicodedata.normalize("NFKC", text or "").lower()
    text = _POSSESSIVE_RE.sub(" ", text)
    return _DIGIT_SPLIT_RE.sub(" ", text)


def _stem(word):
    """最简单的英文词形还原：launches / launched / launching 都归到 launch，
    shopping / ships 归到 shop，share / sharing 归到 shar。"""
    if len(word) > 5 and word.endswith("ies"):
        word = word[:-3] + "y"
    if len(word) > 4 and word.endswith("sses"):
        word = word[:-2]
    if len(word) > 4 and word.endswith(("ches", "shes", "xes", "zes")):
        word = word[:-2]
    if len(word) > 3 and word.endswith("s") and not word.endswith(("ss", "us", "is")):
        word = word[:-1]
    stripped = False
    if len(word) > 6 and word.endswith("ing"):
        word = word[:-3]
        stripped = True
    if len(word) > 5 and word.endswith("ed"):
        word = word[:-2]
        stripped = True
    # 去掉 ing / ed 之后多出来的那个重复辅音：shopp → shop（install、call 这类不动）
    if stripped and len(word) > 2 and word[-1] == word[-2] and word[-1] not in "aeioulsz":
        word = word[:-1]
    # 词尾不发音的 e 去掉，这样 share 和 sharing 才是同一个词
    if len(word) > 3 and word.endswith("e") and not word.endswith("ee"):
        word = word[:-1]
    return word


def _load_lexicon():
    """把 entities.json 编译成两个正则：中文别名一个，英文别名一个（带单词边界）。"""
    try:
        with open(LEXICON_FILE, encoding="utf-8") as f:
            raw = json.load(f)
    except (OSError, ValueError):
        raw = {}
    cjk, lat, seen = [], [], set()
    zh_names = {}
    big = set()
    for canon, spec in raw.items():
        names = []
        if isinstance(spec, dict):
            if spec.get("zh"):
                zh_names[canon] = spec["zh"]
                names.append(spec["zh"])
            if spec.get("big"):
                big.add("E:" + canon)
            names.extend(spec.get("names") or [])
        elif isinstance(spec, list):
            names.extend(spec)
        for name in names:
            name = _normalize(str(name)).strip()
            if not name or name in seen:
                continue
            seen.add(name)
            if _CJK_RE.search(name):
                cjk.append((name, canon))
            else:
                lat.append((name, canon))
    # 长的别名优先，这样「Apple Watch」不会被拆成「Apple」
    cjk.sort(key=lambda pair: -len(pair[0]))
    lat.sort(key=lambda pair: -len(pair[0]))
    canon_of = {name: canon for name, canon in cjk + lat}
    cjk_re = re.compile("|".join(re.escape(name) for name, _ in cjk)) if cjk else None
    lat_re = None
    if lat:
        lat_re = re.compile(
            r"(?<![a-z0-9])(?:"
            + "|".join(r"\s+".join(re.escape(part) for part in name.split()) for name, _ in lat)
            + r")(?![a-z0-9])"
        )
    return cjk_re, lat_re, canon_of, zh_names, big


_CJK_ALIAS_RE, _LATIN_ALIAS_RE, _CANON_OF, _ENTITY_ZH, _BIG = _load_lexicon()


def reload_lexicon():
    """entities.json 改动后重新加载。"""
    global _CJK_ALIAS_RE, _LATIN_ALIAS_RE, _CANON_OF, _ENTITY_ZH, _BIG
    _CJK_ALIAS_RE, _LATIN_ALIAS_RE, _CANON_OF, _ENTITY_ZH, _BIG = _load_lexicon()


def analyze(title):
    """把标题拆成三部分：

    E  实体集合，形如 "E:apple"
    L  英文 / 数字词元集合（已做词形还原、去过停用词）
    G  中文二元组 -> 出现位置的集合（位置用来把连续的二元组并回一个片段）
    P  英文 / 数字词元 -> 出现位置的集合（第几个词，同样用来把连续的词并回一个片段）
    """
    text = _normalize(title)
    result = {"E": set(), "L": set(), "G": {}, "P": {}}

    def take(match):
        canon = _CANON_OF.get(" ".join(match.group(0).split()))
        if canon:
            result["E"].add("E:" + canon)
        return " "

    if _CJK_ALIAS_RE:
        text = _CJK_ALIAS_RE.sub(take, text)
    if _LATIN_ALIAS_RE:
        text = _LATIN_ALIAS_RE.sub(take, text)

    for order, match in enumerate(_LATIN_RE.finditer(text)):
        word = match.group(0)
        # 「27.3.1」整体保留，同时拆出「27」这样的片段，版本号是最有力的线索之一
        parts = [word] + (_SEP_RE.split(word) if _SEP_RE.search(word) else [])
        for part in parts:
            raw = part
            part = _stem(part)
            if len(part) < 2 or len(part) > 24 or part in STOP_EN or raw in STOP_EN:
                continue
            if part.isdigit() and len(part) > 4:
                continue
            result["L"].add(part)
            result["P"].setdefault(part, set()).add(order)

    for match in _CJK_RE.finditer(text):
        run = match.group(0)
        for i in range(len(run) - 1):
            gram = run[i:i + 2]
            if gram not in STOP_ZH:
                result["G"].setdefault(gram, set()).add(match.start() + i)
    return result


def _tokens(part):
    return part["E"] | part["L"] | set(part["G"])


def _runs(positions):
    """一串位置里有几段是连着的。"""
    positions = sorted(set(positions))
    if not positions:
        return 0
    return 1 + sum(1 for x, y in zip(positions, positions[1:]) if y != x + 1)


def _shared_runs(a, b, field, shared):
    """两条标题里，共同拥有的片段各有几段。

    连续的词属于同一个片段：连续的英文词（按第几个词算），或者连续的中文二元组
    （「塞尔达传说」的四个二字组是一个片段，不是四个）。
    """
    counts = []
    for side in (a, b):
        by_pos = {}
        for token in shared:
            for pos in side[field][token]:
                by_pos.setdefault(pos, []).append(token)
        positions = sorted(by_pos)
        if not positions:
            counts.append(0)
            continue
        runs, start, prev = [], positions[0], positions[0]
        for pos in positions[1:] + [None]:
            if pos != prev + 1:
                runs.append([token for p in range(start, prev + 1) for token in by_pos.get(p, ())])
                start = pos
            prev = pos
        # 全由「的 / 了 / 在」这类字组成的片段（「在哪里」）不算
        counts.append(sum(1 for run in runs if any(set(g) - _WEAK_ZH for g in run)))
    return counts


def _specific_units(a, b):
    """两条标题共有的「具体片段」个数。

    片段数取两条标题里较少的那个：同一段词在一条里连着、在另一条里被拆开，说明
    它们在各说各的事（「Claude Opus 5.6 发布」和「Claude Opus 5.6 默认保留数据」
    共享的就只有产品名这一个片段）。
    """
    units = 0
    shared = a["L"] & b["L"]
    if shared:
        units += min(_shared_runs(a, b, "P", shared))
    grams = a["G"].keys() & b["G"].keys()
    if grams:
        units += min(_shared_runs(a, b, "G", grams))
    return units


def _epoch(iso):
    if not iso:
        return None
    try:
        return datetime.fromisoformat(iso).timestamp()
    except (TypeError, ValueError):
        return None


def _normalize_vec(vector):
    norm = math.sqrt(sum(w * w for w in vector.values()))
    return {t: w / norm for t, w in vector.items()} if norm > 0 else {}


def _cosine(a, b):
    if len(b) < len(a):
        a, b = b, a
    return sum(w * b[t] for t, w in a.items() if t in b)


def _containment(a, b):
    """较短的一条标题里，有多大比重的内容也出现在另一条里（0～1）。"""
    total = min(sum(w * w for w in a["raw"].values()), sum(w * w for w in b["raw"].values()))
    if total <= 0:
        return 0.0
    return sum(w * b["raw"][t] for t, w in a["raw"].items() if t in b["raw"]) / total


def _same_event(a, b, df):
    """两条快讯是不是在讲同一件事。a、b 是 build() 里准备好的条目。"""
    sim = _cosine(a["vec"], b["vec"])
    units = _specific_units(a, b)
    if units >= UNITS_MEDIUM:
        return sim >= SIM_MEDIUM
    if units == 1:
        if a["zh"] != b["zh"]:
            # 一中一英时动词对不上（发布 ↔ releases），共享的那一段往往正是产品名 / 版本号：
            # 只有两条标题讲的主体完全相同（都没提别的公司），才按普通相似度算
            return sim >= SIM_MEDIUM if a["E"] == b["E"] else sim >= SIM_ONE_UNIT
        return sim >= SIM_ONE_UNIT or _containment(a, b) >= CONTAIN_FULL

    # 只共享实体（中英文标题经常只有公司 / 产品名能对上）。要求：
    #   1. 不是大厂 / 大平台——「谷歌每天都有各种新闻」，不能凭它把新闻粘在一起；
    #   2. 这个实体至少是一方标题里唯一的主题（「Starship Caught」只讲星舰）；
    #   3. 两条发布时间相隔不远；
    #   4. 同一种语言本来就该有词能对上，所以再要求这个实体当天只出现这两次；
    #      一中一英时则要求至少一方的标题基本只在讲这个实体。
    shared = a["E"] & b["E"]
    if not shared or (shared & _BIG):
        return False
    if shared != a["E"] and shared != b["E"]:
        return False
    if a["zh"] == b["zh"]:
        if any(df[t] > SAME_LANG_RARE for t in shared):
            return False
    elif max(a["dom"], b["dom"]) < CROSS_LANG_SUBJECT:
        return False
    if a["t"] is not None and b["t"] is not None and abs(a["t"] - b["t"]) > SAME_EVENT_HOURS * 3600:
        return False
    return True


# 「早报｜…」这类汇总标题包含很多关键词，和整组都很像，但不适合当这一组的标题
_DIGEST_RE = re.compile(r"早报|晚报|日报|午报|简报|速报|round\s?up|newsletter|digest|what you need to know", re.I)
_LINK_SOURCES = {"hn", "lobsters", "producthunt"}   # 社区转帖：标题往往比较随意
ZH_LEAD_TOLERANCE = 0.85   # 中文标题只要和「最能代表整组的那条」足够接近，就优先用它


def _pick_lead(members, items, rows, centroid):
    """选一条当这一组的代表标题。

    先按「和整组的质心有多像」排序（汇总类标题靠后，社区转帖的标题略微靠后），
    然后在足够有代表性的那几条里优先选中文的——给中文用户看，中文标题更友好。
    """
    def centrality(i):
        return _cosine(rows[i]["vec"], centroid)

    def rank(i):
        score = centrality(i)
        if _DIGEST_RE.search(items[i].get("title", "")):
            score -= 0.5
        if items[i].get("links") or items[i].get("source") in _LINK_SOURCES:
            score -= 0.12
        return score

    ranked = sorted(members, key=lambda i: (-rank(i), len(items[i].get("title", ""))))
    best = centrality(ranked[0])
    for i in ranked:
        if rows[i]["zh"] and centrality(i) >= best * ZH_LEAD_TOLERANCE:
            return i
    return ranked[0]


def build(items):
    """给一天的快讯聚类。

    返回的每个分组：
        id, rank, n_items, n_sources, sources, lead（代表条目 id）, item_ids,
        first_at, last_at, labels（涉及的实体，最多 3 个）
    分组按「来源数 > 条数 > 最新时间」排序，n_sources >= 2 的就是「多源热点」。
    """
    # 同一篇文章（地址相同）只算一条：社区转帖（Hacker News 等）和原文撞车时保留原文
    unique = {}
    for item in items:
        if not item.get("title"):
            continue
        old = unique.get(item["id"])
        if old is None or (old.get("links") and not item.get("links")):
            unique[item["id"]] = item
    items = list(unique.values())
    if not items:
        return []

    rows = []
    df = Counter()
    for item in items:
        part = analyze(item["title"])
        tokens = _tokens(part)
        df.update(tokens)
        rows.append({
            "item": item, "E": part["E"], "L": part["L"], "G": part["G"], "P": part["P"],
            "t": _epoch(item.get("published")), "zh": item.get("lang") != "en",
            # 实体在标题里占的比重。中文二元组两个一组，所以除以 2。
            "dom": len(part["E"]) / (len(part["E"]) + len(part["L"]) + len(part["G"]) / 2.0 or 1),
        })

    n = len(rows)
    max_df = max(MIN_MAX_DF, int(n * MAX_DF_RATIO))
    idf = {t: math.log((n + 1) / (d + 1)) + 1.0 for t, d in df.items() if d <= max_df}
    for row in rows:
        row["raw"] = {t: idf[t] for t in _tokens(row) if t in idf}
        row["vec"] = _normalize_vec(row["raw"])

    order = sorted(range(n), key=lambda i: -(rows[i]["t"] or 0))
    groups = []    # 每个元素是 {"members": [下标], "cent": 单位质心, "dead": 是否已被并进别的组}
    index = {}     # 词元 -> 含有该词元的分组下标，用来避免两两比较

    def refresh(g):
        """重算质心，并确保组里的每个词元都能在索引里找到这个组。"""
        group = groups[g]
        merged = {}
        for m in group["members"]:
            for t, w in rows[m]["vec"].items():
                merged[t] = merged.get(t, 0.0) + w
        group["cent"] = _normalize_vec(merged)
        for t in group["cent"]:
            bucket = index.setdefault(t, [])
            if g not in bucket:
                bucket.append(g)

    for i in order:
        vector = rows[i]["vec"]
        if not vector:
            continue
        candidates = {g for t in vector for g in index.get(t, ()) if not groups[g]["dead"]}
        # 这条快讯能对上的所有分组（各自取组内最高的相似度）
        matches = []
        for g in candidates:
            best = 0.0
            for m in groups[g]["members"]:
                sim = _cosine(vector, rows[m]["vec"])
                if sim > best and _same_event(rows[i], rows[m], df):
                    best = sim
            if best > 0.0:
                matches.append((best, g))
        if not matches:
            g = len(groups)
            groups.append({"members": [i], "cent": dict(vector), "dead": False})
        else:
            # 同时能对上几个组，说明那几个组讲的也是同一件事，顺势并成一组
            matches.sort(reverse=True)
            g = matches[0][1]
            groups[g]["members"].append(i)
            for _sim, other in matches[1:]:
                groups[g]["members"].extend(groups[other]["members"])
                groups[other]["dead"] = True
            refresh(g)
        for t in vector:
            index.setdefault(t, []).append(g)

    out = []
    for number, group in enumerate((g for g in groups if not g["dead"]), 1):
        members = group["members"]
        sources = []
        for i in members:
            source = items[i].get("pub") or items[i].get("source")
            if source and source not in sources:
                sources.append(source)
        stamps = sorted(t for t in (rows[i]["t"] for i in members) if t)
        lead = _pick_lead(members, items, rows, group["cent"])
        labels = []
        # 标签：大部分条目都提到的实体（同样多时取更少见的那个），
        # 这样早报里顺带提到的「京东」不会盖过真正的主题「星舰」
        coverage = Counter(t for i in members for t in rows[i]["E"])
        need = 2 if len(members) > 2 else 1
        entity_tokens = sorted((t for t in coverage if coverage[t] >= need),
                               key=lambda t: (-coverage[t], df[t]))
        for t in entity_tokens:
            name = _ENTITY_ZH.get(t[2:])
            if name and name not in labels:
                labels.append(name)
            if len(labels) >= 3:
                break
        published = [items[i]["published"] for i in members if items[i].get("published")]
        out.append({
            "id": "c%d" % number,
            "rank": 0,
            "n_items": len(members),
            "n_sources": len(sources),
            "sources": sources,
            "lead": items[lead]["id"],
            "item_ids": [items[i]["id"] for i in members],
            "first_at": min(published, key=_epoch, default=None),
            "last_at": max(published, key=_epoch, default=None),
            "labels": labels,
            "_last": stamps[-1] if stamps else 0.0,
        })
    out.sort(key=lambda c: (-c["n_sources"], -c["n_items"], -c["_last"]))
    for rank, cluster in enumerate(out, 1):
        cluster["rank"] = rank
        del cluster["_last"]
    return out
