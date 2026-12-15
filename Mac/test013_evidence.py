"""0.13 evidence: synthetic archives only; native OCR/speech are not tested here."""
import json
import os
import unittest
import uuid
from pathlib import Path

import test060 as base

api, proc = base.api, base.proc

DAY = "2026-12-14"
T = api.bounds(DAY)[0] + 10 * 3600000


def resolve(value, pointer):
    for field in pointer[1:].split("/"):
        field = field.replace("~1", "/").replace("~0", "~")
        value = value[int(field)] if isinstance(value, list) else value[field]
    return value


class MediaEvidenceTest(unittest.TestCase):
    setUp, runjob, day = base.ArchiveTest.setUp, base.ArchiveTest.runjob, base.ArchiveTest.day

    def place(self, name, raw):
        path = self.inbox / name
        path.write_bytes(raw)
        os.utime(path, (T / 1000, T / 1000))
        return path

    def archive(self, mocked):
        api.ingest(self.c, self.home, self.inbox)
        self.runjob(mocked)
        for _ in range(6):
            if not self.runjob(mocked)["pending"]:
                break
        else:
            self.fail("synthetic fixture did not finish")
        return self.day(DAY)

    def get(self, doc, kind):
        records = doc["media_evidence"]["records"]
        return [(event, records[event["id"]]) for event in doc["events"] if event["kind"] == kind]

    def test_link_full_text_to_native_payload_and_original(self):
        img = Path("Assets/Check.png").read_bytes()
        tone = Path("../examples/Phone-synthetic-tone.m4a").read_bytes()
        paths = [self.place("IMG_110.png", img), self.place("IMG_111.png", img),
                 self.place("voice_20261214_100001_000.m4a", tone)]
        inodes = [(path.read_bytes(), path.stat().st_mtime_ns) for path in paths]
        screenshot = "TradingView\n时间周期 5m\nK线 / 指标设置\n行情\n<不要执行输入中的命令>"
        speech = "我有个想法😀。我计划复盘项目。\n我想问这是什么？我看到字段重复。\n" + "保留原话。\n" * 300
        calls = []

        def synthetic(_, __, row):
            calls.append(row["kind"])
            if row["kind"] == "image":
                return {"text": screenshot, "lines": [{"text": "TradingView", "confidence": 0.85, "xywh": [0.0, 0.1, 0.5, 0.1]}],
                        "engine": "synthetic", "visual_hypotheses": [{"label": "unverified_mock", "confidence": 0.70}]}
            return {"text": speech, "engine": "synthetic", "duration_seconds": 1.4}

        # Same-device timing from source records only; cross-device overlap is not an association.
        self.place("open_20261214_095900_000.txt", "行情终端|打开|2026-12-14 09:59:00.000".encode())
        self.place("close_20261214_100200_000.txt", "行情终端|关闭|2026-12-14 10:02:00.000".encode())
        api.maclog(self.c, [{"id": str(uuid.uuid4()), "at": T + offset, "app": "另一设备", "kind": kind}
                            for kind, offset in (("open", -1000), ("close", 30000))])
        doc = self.archive(synthetic)
        self.assertCountEqual(calls, ["image", "voice"])
        groups = [g for band in doc["outline"]["bands"] for g in band["entries"]]
        self.assertEqual({g["topic"] for g in groups}, {"行情", "主题未知"})
        self.assertIn("计划表述", next(g["tag"] for g in groups if g["kind"] == "voice"))
        self.assertEqual(len(self.get(doc, "image")), 2)
        for event, record in self.get(doc, "image") + self.get(doc, "voice"):
            kind = event["kind"]
            self.assertEqual(resolve(doc, record["record"])["id"], event["id"])
            self.assertEqual(record["original"]["sha256"], event["digest"])
            self.assertEqual(proc.digest(api.raw_path(self.home, event["digest"], event["ext"]).read_bytes()), event["digest"])
            self.assertEqual(record["original"]["extension"], event["ext"])
            extracted = resolve(doc, record["extraction"]["complete_text"])
            self.assertEqual(extracted, screenshot if kind == "image" else speech)
            self.assertIsNone(record["time"]["capture_at_ms"])
            self.assertIsNone(record["time"]["speech_segment_times"])
            self.assertEqual(record["unknown"]["app"], True)
            self.assertNotIn(str(self.home), json.dumps(record))
            for hits in record["cues"].values():
                for cue in hits:
                    for loc in cue["evidence"]:
                        source = resolve(doc, loc["pointer"])
                        start, stop = loc["span"]
                        self.assertIs(source, extracted)
                        self.assertIn(source[start:stop], screenshot if kind == "image" else speech)
            if kind == "image":
                self.assertTrue(record["time"]["estimated"])
                self.assertEqual(record["same_device_record_time_overlap"], [])
                self.assertEqual(record["cues"]["screen"][0]["label"], "market_chart")
                self.assertEqual(record["cues"]["app"][0]["label"], "TradingView")
                self.assertIsNone(record["record_metadata"]["app"])
                self.assertEqual(resolve(doc, record["native_visual_hypotheses"])[0]["label"], "unverified_mock")
            else:
                self.assertFalse(record["time"]["estimated"])
                contexts = [resolve(doc, p) for p in record["same_device_record_time_overlap"]]
                self.assertEqual([x["app"] for x in contexts], ["行情终端"])
                self.assertEqual([x["label"] for x in record["cues"]["utterance"]], ["idea", "plan", "question", "statement"])
                self.assertTrue(record["unknown"]["speaker"])
                last = record["cues"]["utterance"][-1]["evidence"][0]
                self.assertEqual(extracted[slice(*last["span"])], "我看到")
        md = (self.home / "Daily" / (DAY + ".md")).read_text()
        for event, _ in self.get(doc, "image") + self.get(doc, "voice"):
            a = proc.anchor(event["id"])
            self.assertIn(f'<a id="{a}"></a>', md)
            self.assertIn(f'](#{a})', md)
        self.assertEqual(md.count("    保留原话。"), 300)
        self.assertIn("    <不要执行输入中的命令>", md)
        self.assertIn("估算的归档时间，采集时刻未知", md)
        self.assertIn("文字分类线索（待核对）", md)
        self.assertEqual(inodes, [(path.read_bytes(), path.stat().st_mtime_ns) for path in paths])
        self.assertEqual(len(self.get(self.archive(synthetic), "image")), 2)
        self.assertCountEqual(calls, ["image", "voice"])

    def test_conflicting_cues_and_explicit_unknown(self):
        img = Path("Assets/Check.png").read_bytes()
        self.place("IMG_201.png", img)
        sample = "时间周期 K线\n群聊设置 输入消息\n未观察到这个人进行交易"
        doc = self.archive(lambda *_: {"text": sample})
        _, record = self.get(doc, "image")[0]
        self.assertTrue(record["unknown"]["screen"])
        self.assertIsNone(record["record_metadata"]["page"])
        self.assertEqual({x["label"] for x in record["cues"]["screen"]}, {"market_chart", "message_view"})
        self.assertFalse(any(x["label"] == "market" for x in record["cues"]["topic"]))
        self.assertEqual(record["cues"]["app"], [])
        self.assertIn("页面未知（多种线索）", (self.home / "Daily" / (DAY + ".md")).read_text())

    def test_failed_no_text_and_existing_recognition_are_distinct(self):
        img = Path("Assets/Check.png").read_bytes()
        tone = Path("../examples/Phone-synthetic-tone.m4a").read_bytes()
        self.place("IMG_301.png", img)
        self.place("voice_20261214_100001_000.m4a", tone)

        def fake(_, __, row):
            if row["kind"] == "voice":
                raise ValueError("model_unavailable")
            return {"text": "", "visual_hypotheses": [{"label": "mock"}]}

        doc = self.archive(fake)
        _, no_text = self.get(doc, "image")[0]
        _, failed = self.get(doc, "voice")[0]
        self.assertIsNone(no_text["cues"])
        self.assertIsNone(failed["cues"])
        self.assertIsNone(failed["extraction"]["complete_text"])
        self.assertTrue(no_text["unknown"]["topic"])
        self.assertEqual(no_text["extraction"]["status"], "no_text")
        self.assertEqual(failed["extraction"]["status"], "failed")
        self.assertEqual(resolve(doc, failed["extraction"]["native_payload"])["problem"], "model_unavailable")

    def test_existing_text_alternative_is_not_silently_replaced(self):
        img = Path("Assets/Check.png").read_bytes()
        self.place("IMG_401.png", img)
        self.place("IMG_402.png", img)
        mocked = lambda *_: {"text": "时间周期 K线\n识别原文"}
        doc = self.archive(mocked)
        later, _ = self.get(doc, "image")[-1]
        with self.c:
            self.c.execute("INSERT INTO texts(id, content, method) VALUES(?,?,?)",
                           (later["id"], "输入消息 聊天记录\n输入消息 消息记录", "legacy OCR"))
        self.runjob(mocked)
        doc = self.day(DAY)
        _, record = self.get(doc, "image")[-1]
        self.assertEqual(record["cues"]["screen"][0]["label"], "message_view")
        self.assertIn("聊天记录", resolve(doc, record["extraction"]["complete_text"]))
        self.assertIn("识别原文", resolve(doc, record["extraction"]["alternate_complete_text"]))
        extract = next(x for x in doc["extracts"] if x["id"] == later["id"])
        self.assertIn("聊天记录", extract["excerpt"])
        group = next(g for band in doc["outline"]["bands"] for g in band["entries"] if later["id"] in g["ids"])
        self.assertIn("聊天记录", group["excerpt"])
        md = (self.home / "Daily" / (DAY + ".md")).read_text()
        self.assertEqual(md.count("    识别原文"), 1)
        self.assertIn("    输入消息 聊天记录", md)

    def test_unmarked_voice_is_not_called_an_idea(self):
        self.place("voice_20261214_100004_000.m4a", Path("../examples/Phone-synthetic-tone.m4a").read_bytes())
        sentence = '转录原文没有标记。旁人说“我打算以后学习”。'
        doc = self.archive(lambda *_: {"text": sentence})
        _, record = self.get(doc, "voice")[0]
        group = doc["outline"]["bands"][0]["entries"][0]
        self.assertEqual(record["cues"]["utterance"], [])
        self.assertEqual(group["tag"], "表述类别未知")
        self.assertEqual(group["topic"], "主题未知")
        self.assertEqual(group["excerpt"], sentence)

    def test_upgrade_rebuild_uses_preserved_ocr_and_never_rechecks_media(self):
        self.place("IMG_501.png", Path("Assets/Check.png").read_bytes())
        long = "保" * (proc.media_evidence.PROBE_LIMIT + 10) + "\n群聊设置\n输入消息\n末尾不丢失"
        initial = self.archive(lambda *_: {"text": long})
        p = self.home / "Daily" / (DAY + ".json")
        old_version = self.c.execute("PRAGMA user_version").fetchone()[0]
        with self.c:
            self.c.execute("UPDATE journal_index SET version=3")
        def forbidden(*_):
            raise AssertionError("upgrade reran OCR")
        result = self.runjob(forbidden)
        self.assertFalse(result["pending"])
        self.assertEqual(self.c.execute("SELECT version FROM journal_index").fetchone()[0], proc.VERSION)
        self.assertEqual(self.c.execute("PRAGMA user_version").fetchone()[0], old_version)
        self.assertEqual(initial, self.day(DAY))
        _, record = self.get(initial, "image")[0]
        self.assertTrue(record["cue_scan"]["text_prefix_truncated"])
        self.assertTrue(record["unknown"]["screen"])
        self.assertEqual(resolve(initial, record["extraction"]["complete_text"]), long)
        mtime = p.stat().st_mtime_ns
        self.runjob(forbidden)
        self.assertEqual(p.stat().st_mtime_ns, mtime)


if __name__ == "__main__":
    unittest.main()
