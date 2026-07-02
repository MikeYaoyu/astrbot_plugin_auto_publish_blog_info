from __future__ import annotations

import asyncio
from dataclasses import dataclass
from datetime import datetime
from typing import Any
from uuid import uuid4

import aiohttp

if __package__:
    from .blog_report import BlogStats, WeekWindow, is_in_window
else:
    # 兼容从插件源码目录直接运行测试。
    from blog_report import BlogStats, WeekWindow, is_in_window


POSTS_PATH = "/apis/content.halo.run/v1alpha1/posts"
MOMENTS_PATH = "/apis/moment.halo.run/v1alpha1/moments"
COMMENTS_PATH = "/apis/content.halo.run/v1alpha1/comments"
REPORT_PERIOD_ANNOTATION = "astrbot-plugin-auto-publish/report-period"


class HaloAPIError(RuntimeError):
    pass


@dataclass(frozen=True)
class HaloSnapshot:
    stats: BlogStats
    moments: list[dict[str, Any]]


def _resource(item: dict[str, Any], wrapper: str) -> dict[str, Any]:
    nested = item.get(wrapper)
    return nested if isinstance(nested, dict) else item


def _metadata(item: dict[str, Any]) -> dict[str, Any]:
    value = item.get("metadata", {})
    return value if isinstance(value, dict) else {}


def _spec(item: dict[str, Any]) -> dict[str, Any]:
    value = item.get("spec", {})
    return value if isinstance(value, dict) else {}


def _not_deleted(item: dict[str, Any]) -> bool:
    return not _metadata(item).get("deletionTimestamp")


def _published_post(item: dict[str, Any]) -> bool:
    post = _resource(item, "post")
    spec = _spec(post)
    return _not_deleted(post) and spec.get("publish", True) is not False


def _public_moment(item: dict[str, Any]) -> bool:
    moment = _resource(item, "moment")
    spec = _spec(moment)
    return (
        _not_deleted(moment)
        and spec.get("approved", True) is not False
        and str(spec.get("visible", "PUBLIC")).upper() == "PUBLIC"
    )


def _approved_comment(item: dict[str, Any]) -> bool:
    comment = _resource(item, "comment")
    spec = _spec(comment)
    return (
        _not_deleted(comment)
        and spec.get("approved", True) is not False
        and spec.get("hidden", False) is not True
    )


def _post_time(item: dict[str, Any]) -> Any:
    post = _resource(item, "post")
    return _spec(post).get("publishTime") or _metadata(post).get("creationTimestamp")


def _moment_time(item: dict[str, Any]) -> Any:
    moment = _resource(item, "moment")
    return _spec(moment).get("releaseTime") or _metadata(moment).get(
        "creationTimestamp"
    )


def _comment_time(item: dict[str, Any]) -> Any:
    comment = _resource(item, "comment")
    return _metadata(comment).get("creationTimestamp")


def calculate_snapshot(
    posts: list[dict[str, Any]],
    moments: list[dict[str, Any]],
    comments: list[dict[str, Any]],
    window: WeekWindow,
) -> HaloSnapshot:
    published_posts = [item for item in posts if _published_post(item)]
    public_moments = [item for item in moments if _public_moment(item)]
    approved_comments = [item for item in comments if _approved_comment(item)]
    return HaloSnapshot(
        stats=BlogStats(
            posts_total=len(published_posts),
            posts_new=sum(
                is_in_window(_post_time(item), window) for item in published_posts
            ),
            moments_total=len(public_moments),
            moments_new=sum(
                is_in_window(_moment_time(item), window) for item in public_moments
            ),
            comments_total=len(approved_comments),
            comments_new=sum(
                is_in_window(_comment_time(item), window)
                for item in approved_comments
            ),
        ),
        moments=public_moments,
    )


class HaloClient:
    def __init__(
        self,
        base_url: str,
        token: str,
        *,
        timeout: int = 20,
        verify_ssl: bool = True,
        session: aiohttp.ClientSession | None = None,
    ):
        self.base_url = base_url.rstrip("/")
        self.token = token.strip()
        self.verify_ssl = verify_ssl
        self._owns_session = session is None
        self.session = session or aiohttp.ClientSession(
            timeout=aiohttp.ClientTimeout(total=max(5, timeout))
        )

    async def close(self) -> None:
        if self._owns_session and not self.session.closed:
            await self.session.close()

    async def _request_json(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        body: dict[str, Any] | None = None,
    ) -> Any:
        headers = {
            "Accept": "application/json",
            "Authorization": f"Bearer {self.token}",
        }
        if body is not None:
            headers["Content-Type"] = "application/json"
        try:
            async with self.session.request(
                method,
                f"{self.base_url}{path}",
                params=params,
                json=body,
                headers=headers,
                ssl=self.verify_ssl,
            ) as response:
                text = await response.text()
                if response.status < 200 or response.status >= 300:
                    raise HaloAPIError(
                        f"Halo API {method} {path} 返回 {response.status}: "
                        f"{text[:300]}"
                    )
                if not text.strip():
                    return {}
                try:
                    return await response.json(content_type=None)
                except (ValueError, aiohttp.ContentTypeError) as exc:
                    raise HaloAPIError(
                        f"Halo API {method} {path} 返回了非 JSON 内容"
                    ) from exc
        except asyncio.TimeoutError as exc:
            raise HaloAPIError(f"Halo API {method} {path} 请求超时") from exc
        except aiohttp.ClientError as exc:
            raise HaloAPIError(f"无法连接 Halo：{exc}") from exc

    async def list_all(self, path: str) -> list[dict[str, Any]]:
        items: list[dict[str, Any]] = []
        page = 1
        size = 100
        while True:
            payload = await self._request_json(
                "GET", path, params={"page": page, "size": size}
            )
            if isinstance(payload, list):
                return [item for item in payload if isinstance(item, dict)]
            if not isinstance(payload, dict):
                raise HaloAPIError(f"Halo API {path} 返回格式无法识别")
            batch = payload.get("items", [])
            if not isinstance(batch, list):
                raise HaloAPIError(f"Halo API {path} 缺少 items 列表")
            items.extend(item for item in batch if isinstance(item, dict))
            total = payload.get("total")
            has_next = payload.get("hasNext")
            if has_next is False:
                break
            if isinstance(total, int) and len(items) >= total:
                break
            if len(batch) < size:
                break
            page += 1
            if page > 1000:
                raise HaloAPIError(f"Halo API {path} 分页数量异常")
        return items

    async def fetch_snapshot(self, window: WeekWindow) -> HaloSnapshot:
        posts, moments, comments = await asyncio.gather(
            self.list_all(POSTS_PATH),
            self.list_all(MOMENTS_PATH),
            self.list_all(COMMENTS_PATH),
        )
        return calculate_snapshot(posts, moments, comments, window)

    async def test_connection(self) -> dict[str, int]:
        posts, moments, comments = await asyncio.gather(
            self.list_all(POSTS_PATH),
            self.list_all(MOMENTS_PATH),
            self.list_all(COMMENTS_PATH),
        )
        return {
            "posts": len(posts),
            "moments": len(moments),
            "comments": len(comments),
        }

    @staticmethod
    def find_report_for_period(
        moments: list[dict[str, Any]], period: str
    ) -> dict[str, Any] | None:
        for item in moments:
            moment = _resource(item, "moment")
            annotations = _metadata(moment).get("annotations", {})
            if (
                isinstance(annotations, dict)
                and annotations.get(REPORT_PERIOD_ANNOTATION) == period
            ):
                return moment
        return None

    async def publish_moment(
        self,
        *,
        period: str,
        owner: str,
        raw: str,
        html: str,
        tags: list[str],
        release_time: datetime,
    ) -> dict[str, Any]:
        name = (
            f"astrbot-blog-report-{period.lower()}-"
            f"{uuid4().hex[:8]}"
        )
        body = {
            "apiVersion": "moment.halo.run/v1alpha1",
            "kind": "Moment",
            "metadata": {
                "name": name,
                "annotations": {REPORT_PERIOD_ANNOTATION: period},
            },
            "spec": {
                "content": {"raw": raw, "html": html, "medium": []},
                "releaseTime": release_time.isoformat(),
                "visible": "PUBLIC",
                "owner": owner,
                "tags": [tag for tag in tags if tag],
                "approved": True,
            },
        }
        result = await self._request_json("POST", MOMENTS_PATH, body=body)
        if not isinstance(result, dict):
            raise HaloAPIError("Halo 创建瞬间后返回格式无法识别")
        return result
