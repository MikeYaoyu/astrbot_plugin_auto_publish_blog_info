from __future__ import annotations

import asyncio
from datetime import datetime
from typing import Any

from astrbot.api import AstrBotConfig, logger
from astrbot.api.event import AstrMessageEvent, filter
from astrbot.api.star import Context, Star, register

if __package__:
    from .blog_report import (
        AISections,
        CHINA_TIMEZONE,
        build_ai_prompt,
        build_report,
        current_week_window,
        has_explicit_publish_intent,
        normalize_ai_mode,
        parse_ai_sections,
        report_to_html,
    )
    from .halo_client import HaloAPIError, HaloClient
else:
    # 兼容直接运行源码进行本地检查；AstrBot 安装后走上面的包内相对导入。
    from blog_report import (
        AISections,
        CHINA_TIMEZONE,
        build_ai_prompt,
        build_report,
        current_week_window,
        has_explicit_publish_intent,
        normalize_ai_mode,
        parse_ai_sections,
        report_to_html,
    )
    from halo_client import HaloAPIError, HaloClient


class ReportAlreadyPublished(RuntimeError):
    pass


@register(
    "astrbot_plugin_auto_publish_blog_info",
    "jiang",
    "采集 Halo 博客数据，生成周报并发布到 Halo 瞬间",
    "1.0.0",
)
class AutoPublishBlogInfoPlugin(Star):
    def __init__(self, context: Context, config: AstrBotConfig):
        super().__init__(context)
        self.config = config
        self.halo: HaloClient | None = None
        self._publish_lock = asyncio.Lock()

    async def initialize(self) -> None:
        url = str(self.config.get("halo_url", "")).strip()
        if url and not url.startswith(("http://", "https://")):
            raise ValueError("halo_url 必须以 http:// 或 https:// 开头")
        self.halo = HaloClient(
            url,
            str(self.config.get("halo_token", "")),
            timeout=int(self.config.get("request_timeout", 20)),
            verify_ssl=bool(self.config.get("verify_ssl", True)),
        )
        logger.info("Halo 博客周报插件已加载")

    def _require_halo(self) -> HaloClient:
        if self.halo is None:
            raise RuntimeError("插件尚未初始化")
        if not self.halo.base_url:
            raise ValueError("请先在插件配置中填写 Halo 站点地址")
        if not self.halo.token:
            raise ValueError("请先在插件配置中填写 Halo 个人令牌")
        return self.halo

    async def _ai_sections(
        self, event: AstrMessageEvent, stats: Any, items: list[str]
    ) -> AISections:
        provider_id = str(self.config.get("ai_provider", "")).strip()
        if not provider_id:
            provider_id = await self.context.get_current_chat_provider_id(
                umo=event.unified_msg_origin
            )
        if not provider_id:
            raise RuntimeError("没有可用的 AstrBot 聊天模型")
        response = await self.context.llm_generate(
            chat_provider_id=provider_id,
            prompt=build_ai_prompt(
                stats,
                items,
                str(self.config.get("ai_style", "温暖简洁")),
                str(self.config.get("ai_custom_prompt", "")),
            ),
        )
        completion = str(getattr(response, "completion_text", "") or "").strip()
        if not completion:
            raise RuntimeError("AstrBot AI 返回了空内容")
        return parse_ai_sections(completion)

    async def _prepare(
        self, event: AstrMessageEvent, use_ai: str | bool | None
    ) -> tuple[str, Any, Any]:
        window = current_week_window()
        snapshot = await self._require_halo().fetch_snapshot(window)
        items = [
            str(item).strip()
            for item in self.config.get("completed_items", [])
            if str(item).strip()
        ]
        ai_content: AISections | None = None
        if normalize_ai_mode(use_ai, bool(self.config.get("enable_ai", False))):
            try:
                ai_content = await self._ai_sections(event, snapshot.stats, items)
            except Exception as exc:
                if str(self.config.get("ai_failure_policy", "fallback")) == "abort":
                    raise RuntimeError(f"AI 润色失败，已取消任务：{exc}") from exc
                logger.warning("AI 润色失败，已回退到固定模板：%s", exc)
        report = build_report(
            snapshot.stats,
            author_name=str(self.config.get("report_author", "Blog Bot")),
            completed_items=items,
            default_quote=str(self.config.get("default_quote", "静待花开")),
            default_closing=str(
                self.config.get("default_closing", "下周继续认真记录")
            ),
            ai_sections=ai_content,
        )
        return report, snapshot, window

    def _moment_url(self, result: dict[str, Any]) -> str:
        status = result.get("status", {})
        permalink = status.get("permalink") if isinstance(status, dict) else ""
        if isinstance(permalink, str) and permalink:
            if permalink.startswith(("http://", "https://")):
                return permalink
            return f"{self._require_halo().base_url}/{permalink.lstrip('/')}"
        metadata = result.get("metadata", {})
        name = metadata.get("name", "") if isinstance(metadata, dict) else ""
        return f"{self._require_halo().base_url}/moments/{name}"

    async def _publish(
        self,
        event: AstrMessageEvent,
        use_ai: str | bool | None,
        force: bool = False,
    ) -> str:
        async with self._publish_lock:
            report, snapshot, window = await self._prepare(event, use_ai)
            duplicate = self._require_halo().find_report_for_period(
                snapshot.moments, window.period
            )
            if duplicate and not (
                force and bool(self.config.get("allow_force_publish", False))
            ):
                name = duplicate.get("metadata", {}).get("name", "")
                raise ReportAlreadyPublished(
                    f"{window.period} 周报已经发布（{name}），本次未重复创建"
                )
            owner = str(self.config.get("halo_owner", "")).strip()
            if not owner:
                raise ValueError(
                    "请配置 halo_owner；瞬间作者昵称和头像来自该 Halo 用户资料"
                )
            tags = [
                str(tag).strip()
                for tag in self.config.get("moment_tags", [])
                if str(tag).strip()
            ]
            result = await self._require_halo().publish_moment(
                period=window.period,
                owner=owner,
                raw=report,
                html=report_to_html(report),
                tags=tags,
                release_time=datetime.now(CHINA_TIMEZONE),
            )
            return self._moment_url(result)

    @filter.command_group("blog_report")
    def blog_report(self) -> None:
        """Halo 博客周报管理。"""

    @blog_report.command("preview")
    @filter.permission_type(filter.PermissionType.ADMIN)
    async def preview_report(
        self, event: AstrMessageEvent, use_ai: str = "default"
    ):
        """预览本周报告，可传 default、true 或 false。"""
        try:
            report, _, window = await self._prepare(event, use_ai)
            yield event.plain_result(f"【{window.period} 发布预览】\n\n{report}")
        except Exception as exc:
            logger.exception("生成 Halo 周报预览失败")
            yield event.plain_result(f"生成预览失败：{exc}")

    @blog_report.command("publish")
    @filter.permission_type(filter.PermissionType.ADMIN)
    async def publish_report(
        self, event: AstrMessageEvent, use_ai: str = "default"
    ):
        """发布本周报告，可传 default、true 或 false。"""
        try:
            yield event.plain_result(
                f"周报已发布到 Halo 瞬间：{await self._publish(event, use_ai)}"
            )
        except ReportAlreadyPublished as exc:
            yield event.plain_result(str(exc))
        except Exception as exc:
            logger.exception("发布 Halo 周报失败")
            yield event.plain_result(f"发布失败：{exc}")

    @blog_report.command("test")
    @filter.permission_type(filter.PermissionType.ADMIN)
    async def test_halo(self, event: AstrMessageEvent):
        """测试 Halo 地址、令牌及所需 API。"""
        try:
            counts = await self._require_halo().test_connection()
            yield event.plain_result(
                "Halo 连接正常："
                f"文章接口 {counts['posts']} 条，"
                f"瞬间接口 {counts['moments']} 条，"
                f"评论接口 {counts['comments']} 条。"
            )
        except Exception as exc:
            logger.exception("Halo 连通性测试失败")
            yield event.plain_result(f"Halo 连接失败：{exc}")

    @filter.llm_tool(name="publish_blog_weekly_report")
    @filter.permission_type(filter.PermissionType.ADMIN)
    async def publish_blog_weekly_report(
        self,
        event: AstrMessageEvent,
        use_ai: str = "default",
        force: bool = False,
        confirmed: bool = False,
    ):
        """仅在用户或未来计划明确要求立即发布博客周报时调用。

        普通问候、闲聊、询问用法、预览周报或没有明确发布意图时严禁调用。

        Args:
            use_ai(string): 是否使用 AI 润色，可填 default、true 或 false
            force(boolean): 是否强制重复发布，仅在插件配置允许时生效
            confirmed(boolean): 当前请求明确要求立即发布时必须为 true
        """
        if not confirmed or not has_explicit_publish_intent(event.get_message_str()):
            return (
                "未执行发布：当前消息没有明确要求立即发布博客周报。"
                "请继续正常回答用户原本的问题，不要向用户展示这条工具内部提示。"
            )
        try:
            url = await self._publish(event, use_ai, force)
            return f"博客周报发布成功：{url}"
        except ReportAlreadyPublished as exc:
            return str(exc)
        except (HaloAPIError, ValueError, RuntimeError) as exc:
            logger.exception("未来计划发布 Halo 周报失败")
            return f"博客周报发布失败：{exc}"

    async def terminate(self) -> None:
        if self.halo is not None:
            await self.halo.close()
            self.halo = None
