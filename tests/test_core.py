# -*- coding: utf-8 -*-
"""核心逻辑的单元测试：python -m unittest discover tests

全部离线运行，不访问网络，数据读写都指向临时目录，不会碰真正的 data/。
"""
import json
import os
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import cluster    # noqa: E402
import crawler    # noqa: E402
import server     # noqa: E402
import store      # noqa: E402


def yesterday():
    return (datetime.now() - timedelta(days=1)).strftime("%Y-%m-%d")


def ten_days_ago():
    return (datetime.now() - timedelta(days=10)).strftime("%Y-%m-%d")


# ---------- 测试用的样例 ----------

RSS = """<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0"><channel>
  <title>测试订阅</title><link>https://example.com/</link>
  <item>
    <title><![CDATA[苹果发布 <b>iPhone 18</b>]]></title>
    <link>https://example.com/a?utm_source=rss</link>
    <pubDate>Tue, 22 Dec 2026 10:00:00 GMT</pubDate>
    <description><![CDATA[第一段<br/>第二段]]></description>
  </item>
  <item>
    <title>Solidot | 第二条</title>
    <link>https://example.com/b/</link>
    <pubDate>2026-12-22T18:30:00+08:00</pubDate>
  </item>
  <item>
    <title>Today’s NYT Wordle Hints, Answer for Wednesday</title>
    <link>https://example.com/wordle/</link>
    <pubDate>2026-12-22T20:30:00+08:00</pubDate>
  </item>
</channel></rss>"""

ATOM = """<?xml version="1.0" encoding="utf-8"?>
<feed xmlns="http://www.w3.org/2005/Atom">
  <title>Example Atom</title>
  <entry>
    <title>OpenAI releases GPT-Ada</title>
    <link rel="alternate" href="https://example.com/x"/>
    <updated>2026-12-22T02:00:00Z</updated>
    <summary>Hello &amp; world</summary>
  </entry>
</feed>"""

RDF = """<?xml version="1.0" encoding="UTF-8"?>
<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#" xmlns="http://purl.org/rss/1.0/">
  <channel rdf:about="https://example.com/rss"><title>RDF 测试</title><link>https://example.com/</link></channel>
  <item rdf:about="https://example.com/1">
    <title>RDF 第一条</title><link>https://example.com/1</link>
    <dc:date xmlns:dc="http://purl.org/dc/elements/1.1/">2026-12-22T10:00:00+08:00</dc:date>
  </item>
</rdf:RDF>"""


def news(title, source, lang="en", url=None, published="2026-12-22T12:00:00+08:00", **extra):
    """造一条快讯。没给地址就按「来源 + 标题」生成一个稳定的地址。"""
    url = url or "https://%s.example.com/%s" % (source, abs(hash(title)) % 10 ** 8)
    entry = {"title": title, "url": url}
    when = datetime.fromisoformat(published) if published else None
    spec = {"id": source, "name": source, "lang": lang}
    spec.update(extra)
    return crawler.make_item(spec, dict(entry, published=when))


class TempDataCase(unittest.TestCase):
    """把 data/ 目录指到临时目录。"""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        data = os.path.join(tmp.name, "data")
        patch = mock.patch.multiple(
            store,
            DATA_DIR=data,
            INBOX_DIR=os.path.join(data, "inbox"),
            DAYS_DIR=os.path.join(data, "days"),
            SOURCES_FILE=os.path.join(data, "sources.json"),
            SETTINGS_FILE=os.path.join(data, "settings.json"),
        )
        patch.start()
        self.addCleanup(patch.stop)
        self.addCleanup(tmp.cleanup)
        self.addCleanup(store._json_cache.clear)
        self.addCleanup(store._summary_cache.clear)


# ---------- crawler：解析 ----------

class TestTime(unittest.TestCase):
    def test_iso_with_zone(self):
        when = crawler.parse_time("2026-12-22T02:00:00Z")
        self.assertEqual(when.astimezone(crawler.TZ_CN).hour, 10)
        when = crawler.parse_time("2026-12-22 02:00:00-0500")
        self.assertEqual(when.utcoffset(), timedelta(hours=-5))

    def test_rfc_822(self):
        when = crawler.parse_time("Tue, 22 Dec 2026 10:00:00 GMT")
        self.assertEqual(when.utcoffset(), timedelta(0))
        self.assertEqual(when.astimezone(crawler.TZ_CN).hour, 18)

    def test_without_zone_uses_default(self):
        when = crawler.parse_time("2026-12-22 10:00")
        self.assertEqual(when.utcoffset(), timedelta(hours=8))

    def test_garbage(self):
        self.assertIsNone(crawler.parse_time(""))
        self.assertIsNone(crawler.parse_time("不知道"))
        self.assertIsNone(crawler.parse_time("2026-13-45 99:99"))


class TestFeedParsing(unittest.TestCase):
    def test_rss2_with_cdata(self):
        items, title = crawler.parse_feed(RSS)
        self.assertEqual(title, "测试订阅")
        self.assertEqual(len(items), 3)
        first = items[0]
        self.assertEqual(first["title"], "苹果发布 iPhone 18")
        self.assertEqual(first["snippet"], "第一段 第二段")
        self.assertEqual(first["published"], datetime(2026, 12, 22, 10, 0, tzinfo=timezone.utc))
        self.assertEqual(items[1]["published"].hour, 18)

    def test_strip_prefix_and_time_fix(self):
        items, _title = crawler.parse_feed(RSS, strip=r"^Solidot\s*\|\s*")
        self.assertEqual(items[1]["title"], "第二条")
        # 对方把北京时间标成了 GMT：标着 GMT 的时间要加上 8 小时才是真实时间
        # （10:00 标成 GMT，实际是北京时间 10:00，也就是 UTC 02:00）
        items, _title = crawler.parse_feed(RSS, time_fix={"zone": "GMT", "hours": 8})
        self.assertEqual(items[0]["published"].astimezone(crawler.TZ_CN).hour, 10)
        self.assertEqual(items[1]["published"].astimezone(crawler.TZ_CN).hour, 18)   # 标对了的不受影响

    def test_atom(self):
        items, title = crawler.parse_feed(ATOM)
        self.assertEqual(title, "Example Atom")
        self.assertEqual(items[0]["url"], "https://example.com/x")
        self.assertEqual(items[0]["snippet"], "Hello & world")
        self.assertEqual(items[0]["published"].astimezone(crawler.TZ_CN).hour, 10)

    def test_rss1(self):
        items, title = crawler.parse_feed(RDF)
        self.assertEqual(title, "RDF 测试")
        self.assertEqual([item["url"] for item in items], ["https://example.com/1"])

    def test_html_is_not_a_feed(self):
        self.assertFalse(crawler.looks_like_feed("<!doctype html><html><body>Access denied</body></html>"))


class TestText(unittest.TestCase):
    def test_clean_text(self):
        self.assertEqual(crawler.clean_text("<p>A&nbsp;<b>B</b></p>\u200bC"), "A B C")
        self.assertEqual(crawler.clean_text("  a \n\t b  "), "a b")
        self.assertEqual(crawler.clean_text(None), "")

    def test_snippet_is_cut(self):
        snippet = crawler.make_snippet("x" * 400)
        self.assertEqual(len(snippet), crawler.SNIPPET_LEN + 1)
        self.assertTrue(snippet.endswith("…"))

    def test_normalize_url(self):
        self.assertEqual(crawler.normalize_url("HTTPS://Example.com/a/?utm_source=rss&b=2&c=1#frag"),
                         "https://example.com/a?b=2&c=1")
        self.assertEqual(crawler.normalize_url("https://example.com/x?fbclid=abc"), "https://example.com/x")
        self.assertEqual(crawler.normalize_url("https://example.com/x?b=2&a=1"), "https://example.com/x?a=1&b=2")
        self.assertEqual(crawler.normalize_url("ftp://x/y"), "ftp://x/y")
        self.assertEqual(crawler.normalize_url("not a url"), "not a url")

    def test_same_article_gets_same_id(self):
        one = news("A", "hn", url="https://ex.com/post/?utm_medium=rss")
        two = news("B", "google", url="https://ex.com/post")
        self.assertEqual(one["id"], two["id"])


# ---------- crawler：抓取与归档 ----------

class TestFetchAndFile(TempDataCase):
    def setUp(self):
        super().setUp()
        store.ensure_dirs()

    def test_skip_pattern(self):
        source = {"id": "cnet", "name": "CNET", "lang": "en", "url": "https://example.com/rss", "skip": "^Today.s NYT"}
        with mock.patch.object(crawler, "http_get", return_value=RSS):
            items = crawler.fetch_source(source, 5)
        self.assertEqual([item["title"] for item in items][:2], ["苹果发布 iPhone 18", "Solidot | 第二条"])
        self.assertEqual(len(items), 2)

    def test_file_items_by_publish_date(self):
        def entry(days, hour=10):
            when = datetime.now().replace(hour=hour, minute=0, second=0, microsecond=0) - timedelta(days=days)
            return {"title": "t%d" % days, "url": "https://ex.com/%d" % days, "published": when}
        source = {"id": "s", "name": "S", "lang": "zh"}
        today = datetime.now().strftime("%Y-%m-%d")
        added, skipped = crawler.file_items(
            [(source, [entry(0), entry(1, hour=1), entry(10), {"title": "no time", "url": "https://ex.com/n"}])], today)
        self.assertEqual(skipped, 0)
        self.assertEqual(set(added), {today, yesterday()})
        self.assertEqual(store.load_inbox(ten_days_ago()), None)

    def test_merge_dedupes_same_article_and_prefers_original(self):
        date = yesterday()
        link = news("Google got Gemini back to the frontier", "hn", url="https://blog.example.com/post", links=True)
        original = news("How we got Gemini back to the frontier", "google", url="https://blog.example.com/post/")
        added, sealed = crawler.merge_inbox(date, [link, original])
        self.assertEqual((added, sealed), (1, False))
        inbox = store.load_inbox(date)
        self.assertEqual([item["source"] for item in inbox["items"]], ["google"])
        # 再抓到同一篇也不重复
        self.assertEqual(crawler.merge_inbox(date, [link]), (0, False))

    def test_old_duplicates_are_cleaned_up(self):
        date = yesterday()
        link = news("Google got Gemini back", "hn", url="https://blog.example.com/p", links=True)
        original = news("How we got Gemini back", "google", url="https://blog.example.com/p")
        store.save_inbox(date, {"date": date, "items": [link, original], "clusters": [], "cluster_algo": "v6"})
        added, _sealed = crawler.merge_inbox(date, [])
        self.assertEqual(added, 0)
        self.assertEqual([item["source"] for item in store.load_inbox(date)["items"]], ["google"])

    def test_sealed_day_is_not_touched(self):
        date = yesterday()
        day = store.new_day(date)
        day["status"] = "sealed"
        store.save_day(date, day)
        self.assertEqual(crawler.merge_inbox(date, [news("x", "s", "zh")]), (0, True))


# ---------- cluster：判断「是不是同一件事」 ----------

class TestAnalyze(unittest.TestCase):
    def test_entities(self):
        part = cluster.analyze("苹果发布 iOS 27.4")
        self.assertIn("E:apple", part["E"])
        self.assertIn("E:ios", part["E"])
        self.assertIn("27.4", part["L"])
        self.assertIn("27", part["L"])
        part = cluster.analyze("SpaceX 首次成功回收 Starship 的两级")
        self.assertEqual(part["E"], {"E:spacex", "E:starship"})

    def test_positions(self):
        part = cluster.analyze("Claude Opus 5.6 requires data retention by default")
        self.assertEqual(part["P"]["opus"], {0})
        self.assertEqual(part["P"]["5.6"], {1})
        self.assertEqual(part["P"]["retention"], {4})

    def test_possessive_does_not_split_a_name(self):
        part = cluster.analyze("New tool revives searching the shuttered Anna's Archive")
        self.assertEqual(part["P"]["anna"], {6})
        self.assertEqual(part["P"]["archiv"], {7})

    def test_stopwords_dropped(self):
        part = cluster.analyze("The company says it will make the update for users")
        self.assertEqual(part["L"], set())
        self.assertEqual(part["G"], {})

    def test_stem(self):
        same = [("launches", "launch"), ("launched", "launch"), ("launching", "launch"),
                ("shopping", "shop"), ("ships", "ship"), ("share", "shar"), ("sharing", "shar"),
                ("releases", "releas"), ("device", "devic"), ("devices", "devic"),
                ("installed", "install"), ("called", "call"), ("see", "see")]
        for word, expected in same:
            self.assertEqual(cluster._stem(word), expected, word)


class TestUnits(unittest.TestCase):
    def units(self, a, b):
        return cluster._specific_units(cluster.analyze(a), cluster.analyze(b))

    def test_contiguous_words_are_one_unit(self):
        self.assertEqual(self.units("Anthropic Releases Claude Opus 5.6 and Claude Sonnet 5.6",
                                    "Claude Opus 5.6 requires data retention by default"), 1)

    def test_separate_spans_are_two_units(self):
        self.assertEqual(self.units("U.S. Senate passes overnight chip export control package targeting China",
                                    "Senate approves AI chip export control bills amid Nvidia scandal"), 2)

    def test_split_in_one_title_only(self):
        # 「Opus 5.6」在第二条里被 and 拆开，说明第二条还在讲别的型号
        self.assertEqual(self.units("Claude Opus 5.6 和 Sonnet 5.6 发布", "Anthropic launches Opus 5.6 and Sonnet 5.6"), 1)

    def test_chinese_run_is_one_unit(self):
        self.assertEqual(self.units("任天堂发布《塞尔达传说》真人版的首支预告片",
                                    "《塞尔达传说》真人电影预告公布"), 3)

    def test_function_words_are_not_units(self):
        self.assertEqual(self.units("七成新车搭载 L2，辅助驾驶的下一轮技术升级在哪里",
                                    "2027年，世界经济的下一笔生意在哪里？"), 0)
        # 泛字夹在词的中间不影响：「一塔双捕」里的「一」不会把它拆散
        self.assertEqual(self.units("星舰实现一塔双捕", "一塔双捕成功"), 1)


class TestBuild(unittest.TestCase):
    def clusters_of(self, *items):
        built = cluster.build(list(items))
        grouped = {}
        for group in built:
            for item_id in group["item_ids"]:
                grouped[item_id] = group
        return built, grouped

    def test_cross_language_same_event(self):
        items = [
            news("星舰实现「一塔双捕」，火箭完全复用时代正在到来", "ifanr", "zh",
                 published="2026-12-23T10:00:00+08:00"),
            news("Starship Caught", "hn", published="2026-12-23T09:00:00+08:00"),
            news("SpaceX recovers Starship’s booster and spacecraft for the first time", "cnbc",
                 published="2026-12-23T08:00:00+08:00"),
            news("马斯克再创历史！星舰两级火箭首次完整回收，均可直接复飞", "qbitai", "zh",
                 published="2026-12-23T07:00:00+08:00"),
            news("SpaceX recovered Starship and its booster together for the first time", "techcrunch",
                 published="2026-12-23T06:30:00+08:00"),
        ]
        built, grouped = self.clusters_of(*items)
        group = grouped[items[0]["id"]]
        self.assertEqual(group["n_sources"], 5)
        self.assertEqual(group, grouped[items[4]["id"]])
        self.assertEqual(built[0]["rank"], 1)
        self.assertIn("labels", group)

    def test_same_product_different_stories_stay_apart(self):
        items = [
            news("Anthropic Releases Claude Opus 5.6 and Claude Sonnet 5.6", "cnet"),
            news("Claude Opus 5.6 requires data retention by default", "hn",
                 published="2026-12-23T15:00:00+08:00"),
            news("微软 Copilot 接入 Claude Opus / Sonnet 5.6 模型，Office 应用内也能用", "ithome", "zh",
                 published="2026-12-23T14:00:00+08:00"),
            news("OpenAI’s GPT-6.3-Astra Can Apparently Reconstruct Shredded Documents", "cnet",
                 published="2026-12-23T13:00:00+08:00"),
            news("The new ChatGPT for Financial Services gets smarter with GPT-6.3 Astra", "openai",
                 published="2026-12-23T12:00:00+08:00"),
        ]
        _built, grouped = self.clusters_of(*items)
        groups = {id(grouped[item["id"]]) for item in items}
        self.assertEqual(len(groups), 5)
        self.assertTrue(all(group["n_sources"] == 1 for group in grouped.values()))

    def test_generic_chinese_words_do_not_glue(self):
        items = [
            news("七成新车搭载 L2，辅助驾驶的下一轮技术升级在哪里", "infoq", "zh"),
            news("2027年，世界经济的下一笔生意在哪里？", "tmtpost", "zh", published="2026-12-23T10:00:00+08:00"),
        ]
        _built, grouped = self.clusters_of(*items)
        self.assertNotEqual(grouped[items[0]["id"]], grouped[items[1]["id"]])

    def test_same_release_in_two_languages(self):
        items = [
            news("Claude Opus 5.6 和 Sonnet 5.6 发布，强化编程和复杂任务处理能力", "oschina", "zh"),
            news("Anthropic launches Opus 5.6 and Sonnet 5.6, with cryptography restrictions", "zdnet",
                 published="2026-12-22T10:00:00+08:00"),
        ]
        _built, grouped = self.clusters_of(*items)
        self.assertEqual(grouped[items[0]["id"]], grouped[items[1]["id"]])
        self.assertEqual(grouped[items[0]["id"]]["n_sources"], 2)

    def test_lead_prefers_chinese(self):
        items = [
            news("OpenWrt 25.12.7 fixes critical vulnerability", "hn", links=True),
            news("OpenWrt 25.12.7 释出修复高危漏洞", "solidot", "zh", published="2026-12-22T11:00:00+08:00"),
        ]
        _built, grouped = self.clusters_of(*items)
        self.assertEqual(grouped[items[0]["id"]]["n_sources"], 2)
        self.assertEqual(grouped[items[0]["id"]]["lead"], items[1]["id"])

    def test_link_post_joins_its_story(self):
        # 社区转帖的标题很短，内容全部出现在别人的长标题里：即使相似度不高也算同一件事
        items = [
            news("Moonshot AI launches Kimi K3.2 Flash with support for Huawei and Alibaba chips", "technode"),
            news("Kimi K3.2 Flash", "hn", published="2026-12-22T11:30:00+08:00"),
            news("Nvidia GeForce RTX drivers break video playback on some systems", "tomshardware"),
        ]
        _built, grouped = self.clusters_of(*items)
        self.assertEqual(grouped[items[0]["id"]], grouped[items[1]["id"]])
        self.assertNotEqual(grouped[items[0]["id"]], grouped[items[2]["id"]])

    def test_same_article_counts_once(self):
        same_url = "https://blog.example.com/gemini"
        items = [
            news("Google got Gemini back to the frontier", "hn", url=same_url, links=True),
            news("How we got Gemini back to the frontier", "google", url=same_url),
        ]
        built, _grouped = self.clusters_of(*items)
        self.assertEqual(len(built), 1)
        self.assertEqual((built[0]["n_items"], built[0]["n_sources"]), (1, 1))
        self.assertEqual(built[0]["sources"], ["google"])   # 保留的是原文，不是转帖

    def test_syndicated_feeds_are_one_source(self):
        items = [
            news("Amazon strikes AI shopping deal with Instinct, ending ban on outside agents", "cnbc"),
            news("Amazon’s New AI Agent, Instinct, Can Browse and Shop but Can’t Buy", "wiredgear", pub="wired",
                 published="2026-12-22T11:00:00+08:00"),
            news("Amazon Instinct: what to know about the new shopping agent", "wiredai", pub="wired",
                 published="2026-12-22T11:30:00+08:00"),
        ]
        _built, grouped = self.clusters_of(*items)
        self.assertEqual(grouped[items[0]["id"]]["n_sources"], 2)
        self.assertEqual(grouped[items[0]["id"]]["sources"], ["cnbc", "wired"])

    def test_labels_skip_passing_mentions(self):
        items = [
            news("Moonshot AI launches Kimi K3.2 Flash with support for Huawei and Alibaba chips", "technode"),
            news("Kimi 发布 K3.2 Flash：最高 100 万 tokens 上下文", "oschina", "zh", published="2026-12-22T11:00:00+08:00"),
            news("Kimi K3.2 Flash", "hn", published="2026-12-22T11:30:00+08:00"),
        ]
        _built, grouped = self.clusters_of(*items)
        group = grouped[items[0]["id"]]
        self.assertEqual(group["n_items"], 3)
        self.assertEqual(group["labels"], ["月之暗面"])

    def test_empty(self):
        self.assertEqual(cluster.build([]), [])
        self.assertEqual(cluster.build([{"title": ""}]), [])


# ---------- store ----------

class TestStore(TempDataCase):
    def setUp(self):
        super().setUp()
        store.ensure_dirs()

    def test_day_roundtrip_and_summary(self):
        date = yesterday()
        self.assertIsNone(store.load_day(date))
        day = store.new_day(date)
        day["headline"] = "要点"
        store.save_day(date, day)
        self.assertEqual(store.load_day(date)["headline"], "要点")
        self.assertFalse(store.is_sealed(date))
        store.save_inbox(date, {"items": [{"id": "a", "source": "x"}, {"id": "b", "source": "y"}],
                                 "clusters": [{"n_sources": 2}, {"n_sources": 1}]})
        summary = store.day_summary(date)
        self.assertEqual((summary["items"], summary["sources"], summary["hot"]), (2, 2, 1))
        self.assertEqual(store.all_dates(), [date])

    def test_settings_roundtrip(self):
        self.assertEqual(store.load_settings()["auto_fetch_minutes"], 30)
        settings = store.load_settings()
        settings["auto_fetch_minutes"] = 15
        store.save_settings(settings)
        self.assertEqual(store.load_settings()["auto_fetch_minutes"], 15)

    def test_sources_come_from_template(self):
        sources = store.load_sources()
        ids = [source["id"] for source in sources]
        self.assertFalse(any(sid.startswith("_") for sid in ids))
        self.assertIn("ithome", ids)
        self.assertIn("cnet", ids)
        # 用户关掉一个来源、删掉一个字段：开关保留，缺的字段从模板补回来
        cnet = next(source for source in sources if source["id"] == "cnet")
        cnet["enabled"] = False
        del cnet["home"]
        sources.append({"id": "c_mine", "name": "我的博客", "url": "https://me.example.com/rss",
                        "lang": "zh", "enabled": True, "custom": True})
        store.save_sources(sources)
        again = {source["id"]: source for source in store.load_sources()}
        self.assertFalse(again["cnet"]["enabled"])
        self.assertEqual(again["cnet"]["home"], "https://www.cnet.com/")
        self.assertTrue(again["cnet"].get("skip"))
        self.assertNotIn("note", again["c_mine"])

    def test_template_is_valid_json(self):
        with open(store.SOURCES_TEMPLATE, encoding="utf-8") as handle:
            template = json.load(handle)
        enabled = [entry for entry in template if isinstance(entry, dict) and entry.get("enabled")]
        urls = [entry["url"] for entry in enabled]
        self.assertGreater(len(enabled), 20)
        self.assertEqual(len(urls), len(set(urls)), "来源地址不能重复")
        with open(cluster.LEXICON_FILE, encoding="utf-8") as handle:
            entities = json.load(handle)
        self.assertGreater(len(entities), 100)


# ---------- server 里不依赖网络的部分 ----------

class TestServer(TempDataCase):
    def setUp(self):
        super().setUp()
        store.ensure_dirs()

    def test_save_record(self):
        date = yesterday()
        record = server.save_record(date, {
            "headline": "当日要点",
            "events": [
                {"title": "星舰首次完整回收", "summary": "两级火箭都回收了", "source": "量子位",
                 "url": "https://www.qbitai.com/1.html", "tags": ["航天"], "impact": 3, "time": "09:30"},
                {"title": "影响力超出范围会被拉回", "impact": 9},
                {"title": "没有链接也可以"},
            ],
        })
        self.assertEqual(record["headline"], "当日要点")
        self.assertEqual([event["impact"] for event in record["events"]], [3, 3, 2])
        self.assertTrue(record["events"][0]["id"])
        with self.assertRaises(server.ApiError):
            server.save_record(date, {"events": [{"title": ""}]})
        with self.assertRaises(server.ApiError):
            server.save_record(date, {"events": [{"title": "x", "url": "javascript:alert(1)"}]})
        with self.assertRaises(server.ApiError):
            server.save_record(date, {"events": "不是列表"})

    def test_seal_rules(self):
        with self.assertRaises(server.ApiError) as caught:
            server.seal(store.today(), fetch_first=False)
        self.assertEqual(caught.exception.status, 400)
        date = yesterday()
        result = server.seal(date, fetch_first=False)
        self.assertEqual(result["record"]["status"], "sealed")
        self.assertTrue(store.is_sealed(date))
        self.assertTrue(server.app_day(date)["sealed"])
        self.assertFalse(server.app_day(date)["can_seal"])
        with self.assertRaises(server.ApiError) as caught:
            server.save_record(date, {"events": [{"title": "x"}]})
        self.assertEqual(caught.exception.status, 409)
        server.unseal(date)
        self.assertFalse(store.is_sealed(date))
        with self.assertRaises(server.ApiError):
            server.unseal(date)
        with self.assertRaises(server.ApiError):
            server.app_day("2026-13-40")

    def test_search_without_inbox(self):
        # AI 补录的旧日期只有精选、没有快讯
        date = ten_days_ago()
        server.save_record(date, {"events": [{"title": "某公司发布新芯片", "summary": "性能大幅提升",
                                               "url": "https://ex.com/a"}]})
        store.save_inbox(yesterday(), {"items": [{"id": "1", "title": "新芯片上市", "source": "ithome",
                                                   "source_name": "IT之家"}], "clusters": []})
        hits = server.search("芯片")
        self.assertEqual(sorted(hit["kind"] for hit in hits), ["event", "item"])
        self.assertEqual([hit["date"] for hit in server.search("大幅提升")], [date])
        self.assertEqual(server.search("完全不存在的关键词"), [])
        self.assertEqual(server.search("   "), [])

    def test_settings_keywords(self):
        # 只带关键词时不碰别的设置
        saved = server.save_settings({"keywords": [" OpenAI ", "芯片", "openai", "", "星舰"]})
        self.assertEqual(saved, {"keywords": ["OpenAI", "芯片", "星舰"]})
        settings = store.load_settings()
        self.assertEqual(settings["auto_fetch_minutes"], 30)
        self.assertEqual(server.app_state()["keywords"], ["OpenAI", "芯片", "星舰"])
        # 改自动刷新时不碰关键词
        server.save_settings({"auto_fetch_minutes": 15})
        self.assertEqual(store.load_settings()["keywords"], ["OpenAI", "芯片", "星舰"])
        self.assertEqual(store.load_settings()["auto_fetch_minutes"], 15)
        server.save_settings({"keywords": []})
        self.assertEqual(server.app_state()["keywords"], [])
        for bad in ({"keywords": "芯片"}, {"keywords": ["x" * 31]}, {"keywords": ["k%d" % i for i in range(51)]},
                    {"keywords": [1]}, {"auto_fetch_minutes": "abc"}, {}):
            with self.assertRaises(server.ApiError):
                server.save_settings(bad)

    def test_upgrade_clusters(self):
        old, sealed = yesterday(), ten_days_ago()
        store.save_inbox(old, {"items": [{"id": "a", "title": "苹果发布 iOS 27.4", "source": "macrumors"},
                                         {"id": "b", "title": "苹果 iOS 27.4 首个测试版推出", "source": "ithome"}],
                             "clusters": [], "cluster_algo": "v0"})
        store.save_inbox(sealed, {"items": [{"id": "c", "title": "x", "source": "s"}], "clusters": [], "cluster_algo": "v0"})
        day = store.new_day(sealed)
        day["status"] = "sealed"
        store.save_day(sealed, day)
        server.upgrade_clusters()
        self.assertEqual(store.load_inbox(old)["cluster_algo"], cluster.ALGO)
        self.assertEqual(len(store.load_inbox(old)["clusters"]), 1)
        self.assertEqual(store.load_inbox(sealed)["cluster_algo"], "v0")


# ---------- 访问地址的校验 ----------

class TestHostChecks(unittest.TestCase):
    def setUp(self):
        patcher = mock.patch.object(server, "ALLOWED_HOSTS",
                                    ["nas.local", "*.example.com:8765", "192.168.1.20"])
        patcher.start()
        self.addCleanup(patcher.stop)

    def check(self, headers):
        handler = object.__new__(server.Handler)
        handler.headers = headers
        handler._check_host()
        handler._check_origin()

    def test_default_addresses(self):
        self.assertTrue(server._host_allowed("127.0.0.1:8765"))
        self.assertTrue(server._host_allowed("localhost:8765"))
        self.assertTrue(server._host_allowed("[::1]:8765"))
        self.assertFalse(server._host_allowed("192.168.1.5:8765"))
        self.assertFalse(server._host_allowed("evil.example:8765"))
        self.assertFalse(server._host_allowed(""))

    def test_tailscale_addresses(self):
        # Tailscale 的地址段和设备名默认放行：放在 NAS 上运行时不用配置
        self.assertTrue(server._host_allowed("100.101.102.103:8765"))
        self.assertTrue(server._host_allowed("nas.tail1234.ts.net:8765"))
        self.assertTrue(server._host_allowed("[fd7a:115c:a1e0::1]:8765"))
        # 100.x 不等于 Tailscale：它的地址段是 100.64.0.0 – 100.127.255.255
        self.assertFalse(server._host_allowed("100.128.0.1:8765"))
        self.assertFalse(server._host_allowed("a.ts.net.evil.com:8765"))
        self.assertFalse(server._host_allowed("not-ts.net:8765"))

    def test_extra_rules(self):
        self.assertTrue(server._host_allowed("NAS.local:8765"))
        self.assertTrue(server._host_allowed("nas.local:9000"))       # 规则没写端口，任何端口都行
        self.assertTrue(server._host_allowed("a.example.com:8765"))
        self.assertFalse(server._host_allowed("a.example.com:9000"))   # 规则写了端口，必须一致
        self.assertFalse(server._host_allowed("example.com:8765"))     # *.example.com 不含 example.com 本身
        self.assertTrue(server._host_allowed("192.168.1.20:8765"))

    def test_handler_checks(self):
        self.check({"Host": "127.0.0.1:8765", "Origin": "http://127.0.0.1:8765"})
        self.check({"Host": "100.101.102.103:8765", "Origin": "http://100.101.102.103:8765"})
        self.check({"Host": "nas.local:8765", "Origin": "https://nas.local"})
        self.check({"Host": "127.0.0.1:8765"})                         # 不带 Origin 的请求（curl、脚本）
        with self.assertRaises(server.ApiError):
            self.check({"Host": "evil.example:8765"})
        with self.assertRaises(server.ApiError):
            self.check({"Host": "127.0.0.1:8765", "Origin": "https://evil.example"})
        with self.assertRaises(server.ApiError):
            self.check({"Host": "127.0.0.1:8765", "Origin": "null"})


if __name__ == "__main__":
    unittest.main()
