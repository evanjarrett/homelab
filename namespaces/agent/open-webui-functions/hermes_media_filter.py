"""
title: Hermes media
description: Turn Hermes MEDIA:<path> tags into images in the chat.
version: 0.1.0
license: MIT

Open WebUI Filter function (global, outlet only).

Why: Hermes's API server swaps `MEDIA:/opt/data/hermes/cache/generated/images/<file>` for an
inline image only in NON-streaming replies; Open WebUI streams, so jett's generated images
arrived as a bare server path. Open WebUI can't read Hermes's volume, so the hermes pod runs a
read-only file server for that one directory (sidecar `media`, Service port 8643,
../50-hermes.yaml). After each reply this filter fetches every referenced image from there,
stores it as an Open WebUI file linked to the message (the same way the builtin generate_image
does) and replaces the tag with a short `![image](/api/v1/files/<id>/content)` link, so the
chat history Open WebUI sends back to the model stays small (no base64 blobs).

Only basenames go into the fetch URL (no path traversal), only image extensions are handled,
and anything that fails to fetch is left as it was.

Kept in git at namespaces/agent/open-webui-functions/hermes_media_filter.py and installed by
install_functions.py in the same folder (Open WebUI stores functions in its DB).
"""

import re
import urllib.parse
from typing import Optional

import aiohttp
from pydantic import BaseModel, Field

MEDIA_RE = re.compile(
    r"MEDIA:\s*`?(?P<path>/\S*?/cache/generated/images/(?P<name>[A-Za-z0-9._-]+\.(?:png|jpe?g|webp|gif)))`?",
    re.IGNORECASE,
)
MIME = {"png": "image/png", "jpg": "image/jpeg", "jpeg": "image/jpeg", "webp": "image/webp", "gif": "image/gif"}


class Filter:
    class Valves(BaseModel):
        MEDIA_BASE_URL: str = Field(
            default="http://hermes.agent.svc.cluster.local:8643",
            description="Hermes media sidecar serving $HERMES_HOME/cache/generated/images.",
        )
        MAX_BYTES: int = Field(default=25 * 1024 * 1024, description="Skip larger files.")

    def __init__(self):
        self.valves = self.Valves()

    async def _fetch(self, session: aiohttp.ClientSession, name: str) -> Optional[bytes]:
        url = f"{self.valves.MEDIA_BASE_URL.rstrip('/')}/{urllib.parse.quote(name)}"
        try:
            async with session.get(url) as resp:
                if resp.status != 200:
                    return None
                data = await resp.read()
                return data if 0 < len(data) <= self.valves.MAX_BYTES else None
        except Exception:
            return None

    async def _rewrite(self, text: str, cache: dict, session, request, user, metadata) -> str:
        if not text or "MEDIA:" not in text:
            return text
        from open_webui.routers.images import upload_image

        out, last = [], 0
        for m in MEDIA_RE.finditer(text):
            name = m.group("name")
            if name not in cache:
                data = await self._fetch(session, name)
                link = None
                if data:
                    ext = name.rsplit(".", 1)[-1].lower()
                    try:
                        _, info = await upload_image(
                            request, data, MIME[ext], metadata, user, name=name.rsplit(".", 1)[0])
                        link = f"![image]({info['url']})"
                    except Exception:
                        link = None
                cache[name] = link
            out.append(text[last:m.start()])
            out.append(cache[name] or m.group(0))
            last = m.end()
        out.append(text[last:])
        return "".join(out)

    async def outlet(self, body: dict, __user__: Optional[dict] = None, __request__=None,
                     __metadata__: Optional[dict] = None) -> dict:
        messages = body.get("messages") or []
        if not messages or __request__ is None or not __user__:
            return body
        msg = messages[-1]
        if msg.get("role") != "assistant" or "MEDIA:" not in str(msg.get("content") or msg.get("output") or ""):
            return body

        from open_webui.models.users import Users

        user = await Users.get_user_by_id(__user__["id"])
        meta = {"chat_id": body.get("chat_id") or (__metadata__ or {}).get("chat_id"),
                "message_id": msg.get("id") or body.get("id")}
        cache: dict = {}
        timeout = aiohttp.ClientTimeout(total=60)
        async with aiohttp.ClientSession(timeout=timeout) as session:
            if isinstance(msg.get("content"), str):
                msg["content"] = await self._rewrite(msg["content"], cache, session, __request__, user, meta)
            # Open WebUI 0.13 also keeps Responses-style output items; rewrite their text too so
            # the stored output and content agree.
            for item in msg.get("output") or []:
                for part in item.get("content") or [] if isinstance(item, dict) else []:
                    if isinstance(part, dict) and isinstance(part.get("text"), str):
                        part["text"] = await self._rewrite(part["text"], cache, session, __request__, user, meta)
        return body
