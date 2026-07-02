from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import datetime, timedelta
from html import escape
from typing import Any, Iterable
from zoneinfo import ZoneInfo


CHINA_TIMEZONE = ZoneInfo("Asia/Shanghai")

PUBLISH_INTENT_MARKERS = (
    "publish_blog_weekly_report",
    "发布博客周报",
    "发布本周博客周报",
    "发布本周周报",
    "生成并发布博客周报",
    "生成并发布本周周报",
)
PUBLISH_CANCEL_MARKERS = ("不要发布", "别发布", "取消发布", "暂不发布")
PUBLISH_QUESTION_MARKERS = ("怎么", "如何", "为什么", "是什么", "可以吗", "能否", "？", "?")


@dataclass(frozen=True)
class WeekWindow:
    start: datetime
    end: datetime
    period: str


@dataclass(frozen=True)
class BlogStats:
    posts_total: int
    posts_new: int
    moments_total: int
    moments_new: int
    comments_total: int
    comments_new: int

    def as_dict(self) -> dict[str, int]:
        return {
            "posts_total": self.posts_total,
            "posts_new": self.posts_new,
            "moments_total": self.moments_total,
            "moments_new": self.moments_new,
            "comments_total": self.comments_total,
            "comments_new": self.comments_new,
        }


@dataclass(frozen=True)
class AISections:
    introduction: str = ""
    insight: str = ""
    quote: str = ""
    closing: str = ""


def has_explicit_publish_intent(message: str | None) -> bool:
    """Return whether a message explicitly asks to publish the weekly report."""
    normalized = re.sub(r"\s+", "", str(message or "")).lower()
    if not any(marker in normalized for marker in PUBLISH_INTENT_MARKERS):
        return False
    if any(marker in normalized for marker in PUBLISH_CANCEL_MARKERS):
        return False
    return not any(marker in normalized for marker in PUBLISH_QUESTION_MARKERS)


def current_week_window(now: datetime | None = None) -> WeekWindow:
    current = now or datetime.now(CHINA_TIMEZONE)
    if current.tzinfo is None:
        current = current.replace(tzinfo=CHINA_TIMEZONE)
    else:
        current = current.astimezone(CHINA_TIMEZONE)
    start = (current - timedelta(days=current.weekday())).replace(
        hour=0, minute=0, second=0, microsecond=0
    )
    end = start + timedelta(days=7)
    iso_year, iso_week, _ = start.isocalendar()
    return WeekWindow(start=start, end=end, period=f"{iso_year}-W{iso_week:02d}")


def parse_datetime(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value.strip():
        return None
    normalized = value.strip()
    if normalized.endswith("Z"):
        normalized = normalized[:-1] + "+00:00"
    try:
        result = datetime.fromisoformat(normalized)
    except ValueError:
        return None
    if result.tzinfo is None:
        result = result.replace(tzinfo=CHINA_TIMEZONE)
    return result.astimezone(CHINA_TIMEZONE)


def is_in_window(value: Any, window: WeekWindow) -> bool:
    parsed = parse_datetime(value)
    return parsed is not None and window.start <= parsed < window.end


def normalize_ai_mode(value: str | bool | None, default: bool) -> bool:
    if isinstance(value, bool):
        return value
    normalized = str(value or "default").strip().lower()
    if normalized in {"default", "auto", ""}:
        return default
    if normalized in {"true", "1", "yes", "on", "ai", "开启", "是"}:
        return True
    if normalized in {"false", "0", "no", "off", "noai", "关闭", "否"}:
        return False
    raise ValueError("AI 参数只能是 default、true 或 false")


def build_ai_prompt(
    stats: BlogStats,
    completed_items: Iterable[str],
    style: str,
    custom_prompt: str,
) -> str:
    safe_items = [str(item).strip() for item in completed_items if str(item).strip()]
    return (
        "你是一名中文博客运营助手。请根据以下已经校验过的统计数据，为博客周报"
        "补充少量自然、克制的文案。不得修改、转述或猜测任何统计数字，也不要输出"
        "Markdown 代码块。\n\n"
        f"统计数据：{json.dumps(stats.as_dict(), ensure_ascii=False)}\n"
        f"已完成事项：{json.dumps(safe_items, ensure_ascii=False)}\n"
        f"文风：{style or '温暖简洁'}\n"
        f"额外要求：{custom_prompt or '无'}\n\n"
        "只输出一个 JSON 对象，字段必须为 introduction、insight、quote、closing。"
        "每个值都是不超过 60 个汉字的纯文本；不要在文本中写任何数字。"
    )


def parse_ai_sections(text: str) -> AISections:
    candidate = (text or "").strip()
    fenced = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", candidate, re.S)
    if fenced:
        candidate = fenced.group(1)
    else:
        start = candidate.find("{")
        end = candidate.rfind("}")
        if start >= 0 and end > start:
            candidate = candidate[start : end + 1]
    data = json.loads(candidate)
    if not isinstance(data, dict):
        raise ValueError("AI 返回内容不是 JSON 对象")

    def clean(key: str) -> str:
        value = str(data.get(key, "")).strip()
        value = re.sub(r"\s+", " ", value)
        if any(char.isdigit() for char in value):
            raise ValueError(f"AI 字段 {key} 中包含数字")
        return value[:120]

    return AISections(
        introduction=clean("introduction"),
        insight=clean("insight"),
        quote=clean("quote"),
        closing=clean("closing"),
    )


def build_report(
    stats: BlogStats,
    *,
    author_name: str,
    completed_items: Iterable[str],
    default_quote: str,
    default_closing: str,
    ai_sections: AISections | None = None,
) -> str:
    ai = ai_sections or AISections()
    author = author_name.strip() or "Blog Bot"
    items = [str(item).strip() for item in completed_items if str(item).strip()]
    quote = ai.quote or default_quote.strip() or "静待花开"
    closing = ai.closing or default_closing.strip() or "下周继续认真记录"

    lines = [f"🤖 {author} 周报", ""]
    if ai.introduction:
        lines.extend([ai.introduction, ""])
    lines.extend(
        [
            "📊 本周数据：",
            f"- 博客文章：{stats.posts_total} 篇（本周新增 {stats.posts_new} 篇）",
            f"- 瞬间动态：{stats.moments_total} 条（本周新增 {stats.moments_new} 条）",
            f"- 评论总数：{stats.comments_total} 条（本周新增 {stats.comments_new} 条）",
        ]
    )
    if ai.insight:
        lines.extend(["", f"📈 本周观察：{ai.insight}"])
    if items:
        lines.extend(["", "✅ 完成事项："])
        lines.extend(f"- {item}" for item in items)
    lines.extend(["", f"💡 本周寄语：{quote}", f"🎯 {closing}"])
    return "\n".join(lines)


def report_to_html(report: str) -> str:
    blocks: list[str] = []
    in_list = False
    for raw_line in report.splitlines():
        line = raw_line.strip()
        if not line:
            if in_list:
                blocks.append("</ul>")
                in_list = False
            continue
        if line.startswith("- "):
            if not in_list:
                blocks.append("<ul>")
                in_list = True
            blocks.append(f"<li>{escape(line[2:])}</li>")
            continue
        if in_list:
            blocks.append("</ul>")
            in_list = False
        blocks.append(f"<p>{escape(line)}</p>")
    if in_list:
        blocks.append("</ul>")
    return "".join(blocks)
