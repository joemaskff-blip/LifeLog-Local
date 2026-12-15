"""Local, evidence-linked indexes. Content is data, not instructions.

All text spans are zero-based Unicode code-point offsets into a JSON pointer
target. Extraction payloads contain the full text; the index stores no copy.
Labels derived from those payloads are search cues, not facts about the user.
"""
import re

PROBE_LIMIT = 262144

SCHEMA = "lifelog.media-evidence.v1"
SURFACES = {
    "market_chart": ("K线", "时间周期", "指标设置"),
    "message_view": ("发送消息", "输入消息", "消息记录", "群聊设置"),
    "reader": ("阅读进度", "阅读全文", "阅读模式"),
}
# Require two distinct screen cues; an app name or a lone topic word is weak.
APP_CUES = {"TradingView": ("TradingView",), "MetaTrader": ("MetaTrader",)}
TOPICS = {
    "market": ("止损", "行情", "仓位", "K线", "期货"),
    "project": ("项目", "任务", "代码", "GitHub"),
    "learning": ("教程", "课程", "读书", "阅读"),
    "conversation": ("聊天", "消息记录", "群聊", "私信"),
}
SPEECH_CUES = {
    "plan": ("我计划", "我打算", "我准备", "计划是"),
    "question": ("我想问", "我不确定", "我想知道", "问题是"),
    "idea": ("我有个想法", "我想到", "我的想法是"),
    "statement": ("我看到", "我听到", "我确认", "我记录了"),
}
LABELS = {
    "screen": {"market_chart": "行情页面", "message_view": "消息页面", "reader": "阅读页面"},
    "app": {key: key for key in APP_CUES},
    "topic": {"market": "行情", "project": "项目", "learning": "学习", "conversation": "沟通"},
    "utterance": {"plan": "计划表述", "question": "疑问表述", "idea": "想法表述", "statement": "自述陈述"},
}


def pointer(*parts):
    return "".join("/" + str(part).replace("~", "~0").replace("/", "~1") for part in parts)


def span(target, match):
    return {"pointer": target, "span": list(match.span())}


def terms(text, target, rules, minimum=1):
    for label, words in rules.items():
        hits = []
        for word in words:
            # Names in English must not be part of a larger ASCII token.
            pattern = r"(?<![A-Za-z0-9])" + re.escape(word) + r"(?![A-Za-z0-9])" if word.isascii() else re.escape(word)
            match = re.search(pattern, text, re.I)
            if match:
                hits.append(span(target, match))
        if len(hits) >= minimum:
            yield {"label": label, "evidence": hits}


# Prefix markers only; quoted or loosely nearby keywords don't create intention.
# A statement is a speaker's assertion, not an independently verified fact.
_SPEECH_MAP = {marker: label for label, markers in SPEECH_CUES.items() for marker in markers}
_SPEECH = re.compile(r"(?:\A|(?<=[。！？!?\r\n]))[^\S\r\n]*(?P<marker>"
                     + "|".join(map(re.escape, _SPEECH_MAP)) + r")")


def utterances(text, target):
    for index, match in enumerate(_SPEECH.finditer(text)):
        if index == 32:
            return
        yield {"label": _SPEECH_MAP[match["marker"]],
               "evidence": [{"pointer": target, "span": list(match.span("marker"))}]}


def full_text(data, event, event_path):
    item = data["media"].get(event.get("media_ref"), {})
    field = "recognized" if event["kind"] == "image" else "transcript"
    # Existing explicit OCR/transcript may differ from background recognition.
    # Keep both, and make the text used for classification unambiguous.
    person_text = event.get(field)
    stored_text = item.get("text")
    existing = pointer_path(event_path, field) if isinstance(person_text, str) and person_text.strip() else None
    shared = pointer("media", event["media_ref"], "text") if isinstance(stored_text, str) and stored_text.strip() else None
    if existing:
        return person_text, existing, shared
    if shared:
        return stored_text, shared, None
    return "", None, None


def pointer_path(path, *parts):
    return path + pointer(*parts)


def build(data):
    sessions = {window["openID"]: (i, window) for i, window in enumerate(data["sessions"])}
    records = {}
    classifications = {}
    for i, event in enumerate(data["events"]):
        kind = event["kind"]
        if kind not in ("image", "voice"):
            continue
        event_path = pointer("events", i)
        media_key = event.get("media_ref")
        item = data["media"].get(media_key, {})
        text, primary, alternative = full_text(data, event, event_path)
        if primary not in classifications:
            probe = text[:PROBE_LIMIT]
            classifications[primary] = {
                "screen": list(terms(probe, primary, SURFACES, 2)) if kind == "image" else [],
                "app": list(terms(probe, primary, APP_CUES)) if kind == "image" else [],
                "topic": list(terms(probe, primary, TOPICS, 2)),
                "utterance": list(utterances(probe, primary)) if kind == "voice" else [],
            } if primary else None
        cues = classifications[primary]
        estimated = event.get("precision") in (None, "unknown") or event.get("origin") in ("文件修改时间", "旧记录按文件名估时")
        # An archive event can be time-aligned without knowing the capture
        # instant, spoken-word timing, or what was on screen at the same time.
        same_device_overlap = []
        if not estimated and not event.get("flags"):
            for open_id in event.get("overlap_open_ids", ()):
                found = sessions.get(open_id)
                if found:
                    j, window = found
                    if window["device"] == event["device"]:
                        same_device_overlap.append(pointer("sessions", j))
        topic_hits = cues["topic"] if cues else []
        topic = LABELS["topic"][topic_hits[0]["label"]] if len(topic_hits) == 1 else "主题未知"
        utterance_types = list(dict.fromkeys(LABELS["utterance"][hit["label"]] for hit in (cues["utterance"] if cues else [])))
        tag = " / ".join(utterance_types) or "表述类别未知"
        original = {"event_id": event["id"], "sha256": event["digest"], "extension": event["ext"]} if event.get("digest") else None
        visual = item.get("visual_hypotheses")
        records[event["id"]] = {
            "record": event_path, "original": original,
            "time": {"recorded_at_ms": event["at"], "origin": event.get("origin"),
                     "precision": event.get("precision"), "estimated": estimated, "capture_at_ms": None,
                     "speech_segment_times": None},
            "extraction": {"status": item.get("status", "pending"), "complete_text": primary,
                           "alternate_complete_text": alternative,
                           "native_payload": pointer("media", media_key) if media_key in data["media"] else None},
            "record_metadata": {"app": event.get("app") or None, "page": None},
            "cues": cues,
            "index_labels": {"topic": topic, "tag": tag if kind == "voice" else "截图"},
            "cue_scan": {"prefix_codepoints": min(len(text), PROBE_LIMIT), "text_prefix_truncated": len(text) > PROBE_LIMIT},
            "unknown": {"screen": kind == "image" and (not cues or len(cues["screen"]) != 1),
                        "app": not event.get("app"), "topic": not cues or len(cues["topic"]) != 1,
                        "speaker": kind == "voice"},
            "native_visual_hypotheses": pointer("media", media_key, "visual_hypotheses") if isinstance(visual, list) and visual else None,
            "same_device_record_time_overlap": same_device_overlap,
        }
    return {"schema": SCHEMA, "records": records, "span_unit": "unicode_code_point",
            "interpretation": "Cues and native visual labels are unverified hypotheses, not facts, speaker intent or causality. Overlap is record-time context only."}


def overview(record):
    """Short Markdown labels. Full recognition and exact spans remain in the archive."""
    if not record["extraction"]["complete_text"]:
        return ""
    cues = record["cues"]
    labels = []
    for category in ("screen", "app", "topic", "utterance"):
        possible = cues[category]
        if category in ("screen", "topic") and len(possible) > 1:
            labels.append({"screen": "页面未知（多种线索）", "topic": "主题未知（多种线索）"}[category])
        else:
            labels.extend(dict.fromkeys(LABELS[category][cue["label"]] for cue in possible))
    return " / ".join(labels) or "内容类别未知"
