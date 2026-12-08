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

IMAGE_RULE = (
    "When the user asks you to create, draw, generate or show an image, picture, photo, "
    "illustration or artwork, you MUST call the generate_image tool (or edit_image to change an "
    "existing image). You cannot produce images any other way. Never describe an image as "
    "generated unless generate_image returned success in this turn."
)

OVERRIDES = {
    "qwen": {"name": "qwen", "system": IMAGE_RULE},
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
        form = ModelForm(
            id=model_id,
            base_model_id=None,
            name=existing.name if existing else o["name"],
            meta=existing.meta if existing else ModelMeta(),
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
