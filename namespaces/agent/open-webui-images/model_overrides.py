"""Give Open WebUI's `qwen` model a system prompt that makes it call the image tools.

Why: with Open WebUI's ~40 native builtin tools offered, qwen answered image requests with a
made-up description ("I've generated an image...") instead of calling generate_image in ~70% of
turns (measured 3/10 tool calls on two real prompts with the builtin tool list). One short
system instruction took that to 10/10. A model override (a `model` row with the same id as the
upstream model) is how Open WebUI attaches a system prompt to an external model.

Run inside the pod (no restart needed; the model list is re-read on the next page load):

  kubectl -n agent cp namespaces/agent/open-webui-images/model_overrides.py <open-webui pod>:/tmp/model_overrides.py
  kubectl -n agent exec deploy/open-webui -- sh -c \
    'cd /app/backend && PYTHONPATH=/app/backend WEBUI_SECRET_KEY="$(cat data/.webui_secret_key)" python3 /tmp/model_overrides.py'

The override also turns the Image toggle on by default in new qwen chats (meta
defaultFeatureIds). Open WebUI only offers generate_image when the chat request carries
features.image_generation, i.e. that toggle, and it resets to off on every new chat. With it
off, qwen answers "I don't have an image tool" (seen 2026-12-12). qwen uses native function
calling, so the toggle only offers the tool; it does not force a generation per message (that
happens only with function_calling=legacy).

Takes a consistent SQLite backup first (data/webui.db.bak-<timestamp>-models). Re-running
updates the prompt in place. Edits made in Admin > Models > qwen are kept in the same row, so
pull them back here before re-running.
"""
import asyncio
import sqlite3
import time

from open_webui.models.models import ModelForm, ModelMeta, ModelParams, Models
from open_webui.models.users import Users

DB = "/app/backend/data/webui.db"
PUBLIC = [{"principal_type": "user", "principal_id": "*", "permission": "read"}]

# v0.14.1 merged edit_image into generate_image (image_urls). Measured 2026-12-22 on a real
# failed chat, with the exact tool list (33 tools, image + memory toggles on): the previous text
# got a tool call 10/12 times on the first message and 5/12 after an earlier refusal in the chat;
# this one 31/32 and 17/20. Temperature 0.3 and a "you have a working generator" wording were worse.
IMAGE_RULE = (
    "When the user asks you to create, draw, generate, show or edit an image, picture, photo, "
    "illustration or artwork, call the generate_image tool. To change an existing image, pass its "
    "URL in image_urls. You cannot produce images any other way. The image service is working: "
    "never say it is unavailable unless generate_image returned an error in this turn, and never "
    "describe an image as generated unless generate_image returned success in this turn. If an "
    "earlier reply in this chat said images are unavailable, that was wrong; call the tool."
)

OVERRIDES = {
    "qwen": {"name": "qwen", "system": IMAGE_RULE, "default_features": ["image_generation"]},
}


async def main() -> None:
    backup = f"{DB}.bak-{time.strftime('%Y%m%d-%H%M%S')}-models"
    src = sqlite3.connect(DB)
    dst = sqlite3.connect(backup)
    src.backup(dst)
    dst.close()
    src.close()
    print(f"backup: {backup}")

    admin = next(u for u in (await Users.get_users())["users"] if u.role == "admin")
    for model_id, o in OVERRIDES.items():
        existing = await Models.get_model_by_id(model_id)
        params = dict(existing.params.model_dump() if existing else {})
        params["system"] = o["system"]
        meta = existing.meta.model_dump() if existing else {}
        if "default_features" in o:
            meta["defaultFeatureIds"] = o["default_features"]
        form = ModelForm(
            id=model_id,
            base_model_id=None,
            name=existing.name if existing else o["name"],
            meta=ModelMeta(**meta),
            params=ModelParams(**params),
            access_grants=PUBLIC,
            is_active=True,
        )
        if existing:
            res = await Models.update_model_by_id(model_id, form, user_id=admin.id)
        else:
            res = await Models.insert_new_model(form, admin.id)
        print(f"{'updated' if existing else 'created'} {model_id}: {bool(res)}")


asyncio.run(main())
