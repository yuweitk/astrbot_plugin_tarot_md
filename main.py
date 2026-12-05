"""塔罗牌 Markdown 图文 + 内联按钮插件。

复用 astrbot_plugin_tarot 的牌库与图片资源，发送"图片 + 牌意 + 按钮"一体的
QQ 官方 Markdown 消息，不依赖 astrbot_plugin_qqofficial_buttons。

关键点：QQ 的 markdown 图片必须是可访问资源。本插件把本地图上传成临时素材，
拿到 qqbot-media:// 链接后，在发送 payload 里带上 force_verify_image_resource，
让 QQ 服务端自行转存——少了这个参数就是裂图。
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import random
from pathlib import Path
from typing import Any

import aiohttp
from astrbot.api import AstrBotConfig, logger
from astrbot.api.event import AstrMessageEvent, filter
from astrbot.api.star import Context, Star, register
from astrbot.api.message_components import ActionRow, Button

from .buttons import is_own_button

IMAGE_TYPES = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".gif": "image/gif",
    ".webp": "image/webp",
}
MAX_IMAGE_BYTES = 10 * 1024 * 1024
# QQ markdown 正文上限约 5KB，留一点余量给转义和表情，按 4500 字符控制。
MAX_MARKDOWN_CHARS = 4500
# 图片和牌名部分不能截断，截断只作用于后面的解读文本。
READING_TRUNCATE_SUFFIX = "\n\n*（解析较长，已省略部分内容）*"
DEFAULT_BUTTONS = [
    {
        "__template_key": "button",
        "id": "again",
        "label": "再抽一张",
        "action": "command",
        "value": "/塔罗牌",
        "style": "primary",
        "row": 0,
    },
    {
        "__template_key": "button",
        "id": "spread",
        "label": "塔罗牌阵",
        "action": "command",
        "value": "/塔罗牌阵",
        "style": "success",
        "row": 0,
    },
    {
        "__template_key": "button",
        "id": "ask",
        "label": "追问一句",
        "action": "input",
        "value": "帮我解读一下这个卦象",
        "style": "default",
        "row": 1,
    },
]


@register(
    "astrbot_plugin_tarot_md",
    "提亚马特",
    "塔罗牌抽牌，图片+牌意+按钮一体发送",
    "v0.1.1",
)
class TarotMd(Star):
    def __init__(self, context: Context, config: AstrBotConfig | None = None):
        super().__init__(context)
        # 框架在插件没有配置文件时只传 context，这里必须允许 config 为空。
        self.config = config if config is not None else {}
        self.cards: dict[str, Any] = {}
        self._apply_config()

    # ---------- 配置与牌库 ----------

    def _apply_config(self) -> None:
        """定位塔罗资源目录；配置里的路径不存在时自动回退到已知位置。"""
        candidates = [
            self.config.get("tarot_plugin_dir"),
            "/root/AstrBot/data/plugins/astrbot_plugin_tarot",
            "/home/yuwei/桌面/AstrBot/data/plugins/astrbot_plugin_tarot",
        ]
        chosen = None
        for item in candidates:
            if not item:
                continue
            root = Path(item)
            if (root / "tarot.json").is_file():
                chosen = root
                break
        self.tarot_root = chosen or Path(
            self.config.get(
                "tarot_plugin_dir",
                "/root/AstrBot/data/plugins/astrbot_plugin_tarot",
            )
        )
        self.tarot_json = self.tarot_root / "tarot.json"
        self.resource_path = self.tarot_root / self.config.get(
            "resource_dir", "resources"
        )
        logger.info(f"[塔罗MD] 资源根目录：{self.tarot_root}")
        self._load_cards()

    def _load_cards(self) -> None:
        if not self.tarot_json.is_file():
            logger.error(f"[塔罗MD] 牌库缺失：{self.tarot_json}")
            return
        try:
            with open(self.tarot_json, "r", encoding="utf-8") as handle:
                data = json.load(handle)
            self.cards = data.get("cards") or {}
            self.formations = data.get("formations") or {}
            logger.info(
                f"[塔罗MD] 加载牌库 {len(self.cards)} 张，"
                f"牌阵 {len(self.formations)} 种"
            )
        except Exception as exc:
            logger.error(f"[塔罗MD] 牌库读取失败：{exc}")

    # ---------- 抽牌 ----------

    def _themes(self) -> list[str]:
        if not self.resource_path.is_dir():
            return []
        return [p.name for p in self.resource_path.iterdir() if p.is_dir()]

    def _pick_card(self) -> tuple[dict[str, Any], str, bool]:
        """随机抽一张牌，返回 (牌信息, 图片绝对路径, 是否正位)。"""
        themes = self._themes()
        if not themes:
            raise RuntimeError(f"找不到塔罗牌资源目录：{self.resource_path}")
        pool = [card for card in self.cards.values() if card.get("type")]
        if not pool:
            raise RuntimeError("牌库为空，请检查 tarot.json")

        card = random.choice(pool)
        is_upright = random.random() < 0.5
        pic = card.get("pic") or ""

        # 某个主题可能缺这张牌，换主题重试，避免整次抽牌失败。
        for theme in random.sample(themes, len(themes)):
            img_dir = self.resource_path / theme / card["type"]
            if not img_dir.is_dir():
                continue
            hits = list(img_dir.glob(f"{pic}.*"))
            if not hits:
                continue
            img_path = hits[0]
            if not is_upright:
                rotated = img_dir / f"{pic}_rotated.png"
                if not rotated.exists():
                    try:
                        from PIL import Image as PILImage

                        with PILImage.open(img_path) as raw:
                            raw.rotate(180).save(rotated, format="png")
                    except Exception as exc:
                        logger.warning(f"[塔罗MD] 逆位图生成失败，改用正位：{exc}")
                        return card, str(img_path), True
                img_path = rotated
            return card, str(img_path), is_upright

        raise RuntimeError(f"所有主题都找不到 {card['type']}/{pic} 的图片")

    # ---------- 牌阵 ----------

    def _pick_formation(self, hint: str = "") -> tuple[str, dict[str, Any], list[str]]:
        """选一个牌阵，返回 (名称, 牌阵定义, 位置标签)。

        先按关键词匹配，匹配不到就随机挑一个，行为与原塔罗插件一致。
        """
        if not self.formations:
            raise RuntimeError("牌阵数据为空，请检查 tarot.json")

        keyword_map = {
            "情感": ("爱情", "感情", "关系"),
            "事业": ("事业", "工作", "职业"),
            "未来": ("未来", "发展", "预测"),
        }
        picked = ""
        text = (hint or "").strip()
        if text:
            for group, words in keyword_map.items():
                if any(w in text for w in words):
                    for name, definition in self.formations.items():
                        labels = " ".join(
                            " ".join(rep)
                            for rep in definition.get("representations") or []
                        )
                        if any(w in labels for w in words):
                            picked = name
                            break
                if picked:
                    break
            # 没匹配到就用输入里出现的牌阵名
            if not picked:
                for name in self.formations:
                    if name in text or name.replace("牌阵", "") in text:
                        picked = name
                        break
        if not picked:
            picked = random.choice(list(self.formations))

        definition = self.formations[picked]
        reps = definition.get("representations") or [[]]
        labels = random.choice(reps)
        return picked, definition, list(labels)

    def _pick_cards(
        self, count: int
    ) -> list[tuple[dict[str, Any], str, bool]]:
        """抽 count 张不重复的牌，每张返回 (牌信息, 图片路径, 是否正位)。"""
        themes = self._themes()
        if not themes:
            raise RuntimeError(f"找不到塔罗牌资源目录：{self.resource_path}")
        pool = [card for card in self.cards.values() if card.get("type")]
        if len(pool) < count:
            raise RuntimeError("牌库数量不足以组成该牌阵")
        chosen = random.sample(pool, count)

        results = []
        for card in chosen:
            # 复用单张抽牌里的正逆位与图片查找逻辑。
            img_path, is_upright = self._resolve_card_image(card, themes)
            results.append((card, img_path, is_upright))
        return results

    def _resolve_card_image(
        self, card: dict[str, Any], themes: list[str]
    ) -> tuple[str, bool]:
        """找到某张牌的图片（含逆位旋转），返回 (路径, 是否正位)。"""
        is_upright = random.random() < 0.5
        pic = card.get("pic") or ""
        for theme in random.sample(themes, len(themes)):
            img_dir = self.resource_path / theme / card["type"]
            if not img_dir.is_dir():
                continue
            hits = list(img_dir.glob(f"{pic}.*"))
            if not hits:
                continue
            img_path = hits[0]
            if not is_upright:
                rotated = img_dir / f"{pic}_rotated.png"
                if not rotated.exists():
                    try:
                        from PIL import Image as PILImage

                        with PILImage.open(img_path) as raw:
                            raw.rotate(180).save(rotated, format="png")
                    except Exception as exc:
                        logger.warning(f"[塔罗MD] 逆位图生成失败，改用正位：{exc}")
                        return str(img_path), True
                img_path = rotated
            return str(img_path), is_upright
        raise RuntimeError(f"所有主题都找不到 {card['type']}/{pic} 的图片")

    # ---------- QQ 素材上传 ----------

    @staticmethod
    def _media_route(method: str, path: str, **params: Any) -> Any:
        from botpy.http import Route

        class MediaRoute(Route):
            # 素材管理接口按官方文档走 api.bot.qq.com，而不是默认的 sgroup 域名。
            DOMAIN = "api.bot.qq.com"

        return MediaRoute(method, path, **params)

    def _bot_api(self, event: AstrMessageEvent) -> Any:
        bot = getattr(event, "bot", None)
        api = getattr(bot, "api", None)
        if api is None:
            raise RuntimeError("QQ 官方 Bot API 未就绪")
        return api

    async def _upload_image(
        self, event: AstrMessageEvent, img_path: str
    ) -> tuple[str, str]:
        """把本地图上传为临时素材，返回 (markdown 可用链接, image_id)。"""
        data = Path(img_path).read_bytes()
        if len(data) > MAX_IMAGE_BYTES:
            raise RuntimeError("图片超过 10MB")
        suffix = Path(img_path).suffix.lower()
        content_type = IMAGE_TYPES.get(suffix)
        if content_type is None:
            raise RuntimeError(f"不支持的图片格式：{suffix}")

        http = self._bot_api(event)._http
        md5 = hashlib.md5(data).hexdigest()
        prepare = await http.request(
            self._media_route("POST", "/v2/media-images/prepare"),
            json={
                "file_name": Path(img_path).name,
                "file_size": len(data),
                "content_type": content_type,
                "md5": md5,
                "sha1": hashlib.sha1(data).hexdigest(),
            },
        )
        timeout = aiohttp.ClientTimeout(total=60)
        async with aiohttp.ClientSession(timeout=timeout) as session:
            async with session.put(
                prepare["presigned_url"],
                data=data,
                headers={"Content-Type": content_type},
            ) as response:
                if response.status >= 300:
                    raise RuntimeError(f"图片上传失败：HTTP {response.status}")
                etag = str(response.headers.get("ETag") or "").strip('"') or md5
        done = await http.request(
            self._media_route("POST", "/v2/media-images/complete"),
            json={"upload_id": prepare["upload_id"], "md5": etag},
        )
        return done["url"], str(done.get("image_id") or "")

    async def _delete_image(self, event: AstrMessageEvent, image_id: str) -> None:
        """删除临时素材；素材库上限 100 张，不删会攒满。"""
        if not image_id:
            return
        try:
            await self._bot_api(event)._http.request(
                self._media_route(
                    "DELETE",
                    "/v2/media-images/{image_id}/delete",
                    image_id=image_id,
                )
            )
        except Exception as exc:
            logger.warning(f"[塔罗MD] 临时素材 {image_id} 清理失败：{exc}")

    # ---------- 组装与发送 ----------

    def _build_action_rows(self, buttons: Any = None) -> list[ActionRow]:
        """用框架原生组件构造按钮行，这条路验证过可以正常显示。"""
        from .buttons import group_buttons

        raw = buttons if buttons is not None else self.config.get("buttons")
        rows = group_buttons(raw) or group_buttons(DEFAULT_BUTTONS)

        action_rows: list[ActionRow] = []
        for row in rows:
            items: list[Button] = []
            for pos, item in enumerate(row):
                if not isinstance(item, dict):
                    continue
                label = str(item.get("label") or "").strip()
                if not label:
                    continue
                # 兼容旧字段
                value = str(item.get("value") or item.get("command") or "").strip()
                if not value:
                    continue

                btn_id = f"tarot_{item.get('id') or pos}"
                if str(item.get("action") or "callback") == "link":
                    if not value.startswith("https://"):
                        continue
                    action = Button.UrlAction(url=value)
                else:
                    action = Button.CallbackAction(data={"c": value})

                items.append(
                    Button(
                        id=btn_id,
                        label=label,
                        style=str(item.get("style") or "default"),
                        action=action,
                    )
                )
            if items:
                action_rows.append(ActionRow(buttons=items, action_timeout=3600))
        return action_rows

    # 各牌组的领域释义：本地解析按此给出分场景启示。
    SUIT_FALLBACK = {
        "MajorArcana": (
            "大阿卡纳代表人生中影响深远的课题，通常指向较长周期的心境或转折，"
            "它的出现往往意味着某件重要的事正在成形。"
        ),
        "Cups": "圣杯牌组对应情感、关系与内心感受，重点在你怎么感受、怎么表达。",
        "Pentacles": "星币牌组对应现实、物质与身体层面，关注收入、健康与踏实的积累。",
        "Swords": "宝剑牌组对应思维、沟通与冲突，留意判断、言语和内在的纠结。",
        "Wands": "权杖牌组对应行动、热情与创造力，看的是动力、方向与执行力。",
    }

    # 分场景启示模板：{focus} 会被替换成本次牌面的关键词。
    SCENE_HINTS = {
        "MajorArcana": (
            "感情上，它提示你留意这段关系是否触及了你真正在意的东西；",
            "事业上，它更像一个阶段的标记，提醒你判断方向而不只是赶进度；",
            "自我层面，它指向一次内在的整合，允许自己慢一点想清楚。",
        ),
        "Cups": (
            "感情上，它直接映照你的情绪状态，留意你是真的想靠近，还是只是怕孤单；",
            "事业上，它提示合作与沟通中的氛围比条款更值得关注；",
            "自我层面，它鼓励你承认自己的感受，而不是先判断它对不对。",
        ),
        "Pentacles": (
            "感情上，它看的是实际付出与陪伴的质量，而非嘴上说了什么；",
            "事业上，它指向收入、资源与长期积累，稳比快更重要；",
            "自我层面，它提醒你照顾身体和日常，基础扎实了心才稳。",
        ),
        "Swords": (
            "感情上，它提示沟通方式可能比内容本身更容易伤人；",
            "事业上，它指向判断、决策与信息差，先厘清事实再行动；",
            "自我层面，它让你留意反复盘旋的念头，想太多也是一种消耗。",
        ),
        "Wands": (
            "感情上，它反映热情与主动性，愿不愿意先迈出那一步是关键；",
            "事业上，它指向动力与执行力，是适合推进新计划的时机；",
            "自我层面，它提醒你别让热情只停在想象里，落地才算数。",
        ),
    }

    def _fallback_reading(
        self, card: dict[str, Any], is_upright: bool, keywords: str
    ) -> str:
        """本地解析：不依赖模型，按牌组、正逆位与关键词拼出完整解读。"""
        name_cn = card.get("name_cn") or "这张牌"
        card_type = card.get("type") or ""
        position = "正位" if is_upright else "逆位"
        suit_hint = self.SUIT_FALLBACK.get(card_type, "这张牌指向你当下的某个课题。")
        scenes = self.SCENE_HINTS.get(card_type, ())
        words = [w.strip() for w in keywords.replace("、", ",").split(",") if w.strip()]
        focus = "、".join(words[:3]) if words else "当下的状态"

        if is_upright:
            tone = (
                "正位意味着这股力量正在明面上展开，你比较容易察觉它的存在，"
                f"也更有条件主动去用它。眼下的课题是 {focus}。"
            )
            advice = "顺着这个势头往前走一步，不必急着推翻重来。"
        else:
            tone = (
                "逆位不等于坏，它更像是这股力量被卡住了，或者你还没准备好面对。"
                f"眼下的 {focus} 可能以受阻、延迟或反向的形式出现。"
            )
            advice = "先停下来看看卡在哪，把节奏放慢比硬推更有效。"

        parts = [
            f"**{name_cn}（{position}）**",
            "",
            f"{suit_hint}{tone}",
        ]
        if scenes:
            parts.append("")
            parts.append("**分场景启示**")
            parts.extend(f"- {item}" for item in scenes)
        parts.extend(
            [
                "",
                f"**关键词**：{keywords}",
                "",
                f"**给你的建议**：{advice}",
            ]
        )
        return "\n".join(parts)

    @staticmethod
    def _truncate_reading(head: str, reading: str, limit: int) -> str:
        """只截断解读正文，保证图片语法和牌名始终完整。

        markdown 里一旦把 ![](url) 切坏，QQ 会直接拒发整条消息，
        所以 head（含图片）必须原样保留，只在超长时收缩 reading 部分。
        """
        budget = limit - len(head)
        if budget <= 0:
            # 极端情况：头部本身已经超限，退化成只保留头部。
            return head
        if len(reading) <= budget:
            return head + reading
        keep = budget - len(READING_TRUNCATE_SUFFIX)
        if keep <= 0:
            return head
        return head + reading[:keep].rstrip() + READING_TRUNCATE_SUFFIX

    async def _build_content(self, event: AstrMessageEvent) -> tuple[str, list[str]]:
        """抽单张牌、上传图、拼 markdown，返回 (正文, 临时素材 image_id 列表)。

        解读完全由本地生成，不调用模型，所以整条消息可以一次发完，
        不存在按钮 event_id 过期的问题。
        """
        card, img_path, is_upright = self._pick_card()
        url, image_id = await self._upload_image(event, img_path)

        name_cn = card.get("name_cn") or ""
        name_en = card.get("name_en") or ""
        meaning = (card.get("meaning") or {}).get("up" if is_upright else "down", "")
        position = "正位" if is_upright else "逆位"
        width = self.config.get("image_width", 300)
        height = self.config.get("image_height", 500)

        # 头部：牌名 + 英文名 + 图片 + 关键词，这部分绝不截断。
        head = (
            f"### {name_cn} · {position}\n"
            f"> {name_en}\n\n"
            f"![{name_cn} #{width}px #{height}px]({url})\n\n"
            f"**牌面关键词**：{meaning}\n"
        )

        reading = self._fallback_reading(card, is_upright, meaning)
        limit = int(self.config.get("max_markdown_chars", MAX_MARKDOWN_CHARS))
        body = f"\n**详细解读**\n\n{reading}\n"
        ids = [image_id] if image_id else []
        return self._truncate_reading(head, body, limit), ids

    async def _build_spread_content(
        self, event: AstrMessageEvent, hint: str = ""
    ) -> tuple[str, list[str]]:
        """多牌牌阵：抽一组牌、逐张上传、拼成一条长 markdown。

        返回 (正文, 临时素材 image_id 列表)，所有素材发完统一清理。
        """
        name, definition, labels = self._pick_formation(hint)
        count = int(definition.get("cards_num") or len(labels) or 3)
        is_cut = bool(definition.get("is_cut"))
        drawn = self._pick_cards(count)

        width = self.config.get("image_width", 300)
        height = self.config.get("image_height", 500)
        ids: list[str] = []

        parts = [f"### {name}\n"]
        summary_lines = []

        for index, (card, img_path, is_upright) in enumerate(drawn):
            url, image_id = await self._upload_image(event, img_path)
            if image_id:
                ids.append(image_id)

            position = "正位" if is_upright else "逆位"
            name_cn = card.get("name_cn") or ""
            meaning = (card.get("meaning") or {}).get(
                "up" if is_upright else "down", ""
            )
            # 切牌：最后一张单独标注，和原插件保持一致。
            if is_cut and index == count - 1:
                label = f"切牌「{labels[index] if index < len(labels) else '潜在影响'}」"
            else:
                label = labels[index] if index < len(labels) else f"第 {index + 1} 张"

            parts.append(
                f"\n**{label}** · {name_cn}（{position}）\n\n"
                f"![{name_cn} #{width}px #{height}px]({url})\n\n"
                f"{meaning}\n"
            )
            summary_lines.append(f"- {label}：{name_cn}{position} —— {meaning}")

        # 整体提示：用牌阵名 + 每张牌的位置串成一段总结。
        if summary_lines:
            parts.append(f"\n**牌阵概览**\n\n" + "\n".join(summary_lines) + "\n")

        content = "".join(parts)
        limit = int(self.config.get("max_markdown_chars", MAX_MARKDOWN_CHARS))
        if len(content) > limit:
            # 牌阵多图时优先保证图片完整，超长就在末尾提示。
            keep = limit - len(READING_TRUNCATE_SUFFIX)
            if keep > 0:
                content = content[:keep].rstrip() + READING_TRUNCATE_SUFFIX
        return content, ids

    async def _send(
        self,
        event: AstrMessageEvent,
        content: str,
        buttons: Any = None,
    ) -> None:
        """直接调 botpy 发 markdown + 键盘。

        注意区分两种来源：普通消息用 msg_id 被动回复；按钮点击是 Interaction，
        只认 event_id，传 msg_id 会被 QQ 拒绝（msg_id 无效或越权）。
        """
        raw = getattr(getattr(event, "message_obj", None), "raw_message", None)
        if raw is None:
            raise RuntimeError("无法读取 QQ 消息上下文")
        api = self._bot_api(event)

        group_openid = getattr(raw, "group_openid", None)
        author = getattr(raw, "author", None)
        user_openid = getattr(raw, "user_openid", None) or getattr(
            author, "user_openid", None
        )

        payload: dict[str, Any] = {
            "markdown": {
                "content": content,
                # 没有这个参数，qqbot-media:// 不会被转存，群里看到的就是裂图。
                "force_verify_image_resource": True,
            },
            "msg_type": 2,
            "msg_seq": random.randint(1, 10000),
        }

        # 被动回复优先用 msg_id（5 分钟内有效）。
        # 注意 BaseMessage 也带 event_id 属性，若优先用它，QQ 会拒绝：
        # "请求参数event_id对应事件不能回复消息"。
        message_id = str(
            getattr(getattr(event, "message_obj", None), "message_id", None)
            or getattr(raw, "id", None)
            or ""
        )
        if message_id:
            payload["msg_id"] = message_id
        else:
            event_id = str(getattr(raw, "event_id", None) or "")
            if event_id:
                payload["event_id"] = event_id

        # 键盘用框架组件转出来的结构，这条路径验证过能正常显示
        from astrbot.api.event import MessageChain
        from astrbot.core.platform.sources.qqofficial.qqofficial_message_event import (
            QQOfficialMessageEvent,
        )

        rows = self._build_action_rows(buttons)
        if rows:
            probe = MessageChain().message("")
            for row in rows:
                probe.chain.append(row)
            try:
                keyboard = QQOfficialMessageEvent._parse_keyboard(probe)
                if keyboard and keyboard.get("content", {}).get("rows"):
                    payload["keyboard"] = keyboard
            except Exception as exc:
                logger.warning(f"[塔罗MD] 键盘构造失败，仅发正文：{exc}")

        if group_openid:
            await self._post_with_fallback(
                api.post_group_message, group_openid=group_openid, **payload
            )
        elif user_openid:
            await self._post_with_fallback(
                api.post_c2c_message, openid=user_openid, **payload
            )
        else:
            raise RuntimeError("无法识别 QQ 会话场景（既不是群聊也不是私聊）")

        try:
            event._has_send_oper = True
        except Exception:
            pass

    async def _post_with_fallback(self, send_func: Any, **payload: Any) -> None:
        """发送失败时按 QQ 的错误码降级重试。

        按钮点击的 event_id 有效期很短，上传图片 + AI 解析很容易把它耗光，
        这时 QQ 返回 40034027「event_id 对应事件不能回复消息」。
        遇到这种情况去掉 event_id / msg_id，改走主动消息，至少把牌发出去。
        """
        try:
            await send_func(**payload)
            return
        except Exception as exc:
            text = str(exc)
            retryable = (
                "40034027" in text
                or "不能回复消息" in text
                or "msg_id" in text
                or "事件不能回复" in text
            )
            if not retryable:
                raise
            logger.warning(
                f"[塔罗MD] 被动回复被拒（{text[:80]}），降级为主动消息重试"
            )

        retry_payload = dict(payload)
        retry_payload.pop("event_id", None)
        retry_payload.pop("msg_id", None)
        retry_payload["msg_seq"] = random.randint(1, 10000)
        try:
            await send_func(**retry_payload)
        except Exception as exc:
            logger.error(f"[塔罗MD] 降级为主动消息仍失败：{exc}")
            raise

    async def _run(self, event: AstrMessageEvent) -> None:
        """抽一张牌并发出去，随后清理临时素材。"""
        content, image_ids = await self._build_content(event)
        try:
            await self._send(event, content)
        finally:
            for image_id in image_ids:
                asyncio.create_task(self._delete_image(event, image_id))

    async def _run_spread(self, event: AstrMessageEvent, hint: str = "") -> None:
        """多牌牌阵占卜，一次发一条长消息。"""
        content, image_ids = await self._build_spread_content(event, hint)
        try:
            await self._send(event, content)
        finally:
            for image_id in image_ids:
                asyncio.create_task(self._delete_image(event, image_id))

    # ---------- 指令 ----------

    @filter.command("塔罗牌")
    async def tarot_md(self, event: AstrMessageEvent, text: str = ""):
        """抽一张塔罗牌，图片、牌意和按钮一起发。"""
        event.stop_event()
        if "帮助" in text:
            yield event.plain_result(
                "塔罗牌 Markdown 版\n"
                "/塔罗牌 抽一张牌，图文 + 按钮一起发\n"
                "/塔罗牌阵 多张牌的牌阵占卜，可加关键词（如 塔罗牌阵 情感）\n"
                "按钮可直接再抽一张，或切换到牌阵"
            )
            return
        try:
            await self._run(event)
        except Exception as exc:
            logger.error(f"[塔罗MD] 抽牌失败：{exc}")
            yield event.plain_result(f"抽牌失败：{exc}")

    @filter.command("塔罗牌阵")
    async def tarot_spread(self, event: AstrMessageEvent, text: str = ""):
        """多牌牌阵占卜：按牌阵抽 3-8 张牌，逐张给位置和牌意。"""
        event.stop_event()
        if "帮助" in text:
            names = "、".join(self.formations.keys()) or "暂无"
            yield event.plain_result(
                f"可用牌阵（共 {len(self.formations)} 种）：\n{names}\n\n"
                "用法：/塔罗牌阵 [关键词]\n"
                "关键词可以是 情感、事业、未来，或直接写牌阵名"
            )
            return
        try:
            await self._run_spread(event, text)
        except Exception as exc:
            logger.error(f"[塔罗MD] 牌阵占卜失败：{exc}")
            yield event.plain_result(f"牌阵占卜失败：{exc}")

    # ---------- 按钮回调 ----------

    @filter.button_action()
    async def on_button(self, event: AstrMessageEvent):
        """按钮点击：再抽一张 / 切到牌阵，都在本插件内处理。"""
        interaction = event.get_button_interaction()
        if interaction is None:
            return
        # 这个 handler 会收到所有按钮点击，只认自己发出去的按钮，
        # 其他插件的按钮必须放行，不能 stop_event 拦掉。
        if not is_own_button(interaction.action_id, "tarot"):
            return
        event.stop_event()
        data = interaction.data or {}
        command = str(data.get("c") or "").strip()
        if not command:
            return
        try:
            if command.startswith("/塔罗牌阵"):
                hint = command[len("/塔罗牌阵"):].strip()
                await self._run_spread(event, hint)
            elif command.startswith("/塔罗牌"):
                await self._run(event)
            else:
                yield event.plain_result(f"未知按钮指令：{command}")
        except Exception as exc:
            logger.error(f"[塔罗MD] 按钮处理失败：{exc}")
            yield event.plain_result(f"执行失败：{exc}")

    async def terminate(self):
        logger.info("[塔罗MD] 插件已停止")
