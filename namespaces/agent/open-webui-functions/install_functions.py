"""Install or update Open WebUI functions from this folder (Open WebUI keeps them in its DB).

Currently: hermes_media_filter.py as a global, active filter. Run inside the pod:

  kubectl -n agent cp namespaces/agent/open-webui-functions/hermes_media_filter.py <open-webui pod>:/tmp/hermes_media_filter.py
  kubectl -n agent cp namespaces/agent/open-webui-functions/install_functions.py <open-webui pod>:/tmp/install_functions.py
  kubectl -n agent exec deploy/open-webui -- sh -c \
    'cd /app/backend && PYTHONPATH=/app/backend WEBUI_SECRET_KEY="$(cat data/.webui_secret_key)" python3 /tmp/install_functions.py'
  kubectl -n agent rollout restart deploy/open-webui   # drops the running server's cached module

Takes a consistent SQLite backup first (data/webui.db.bak-<timestamp>-functions).
"""
import asyncio
import sqlite3
import time

from open_webui.models.functions import FunctionForm, FunctionMeta, Functions
from open_webui.models.users import Users
from open_webui.utils.plugin import load_function_module_by_id, replace_imports

DB = "/app/backend/data/webui.db"
FUNCTIONS = [
    # (id, file, name, description, global)
    ("hermes_media", "/tmp/hermes_media_filter.py", "Hermes media",
     "Turn Hermes MEDIA:<path> tags into images in the chat.", True),
]


async def main() -> None:
    backup = f"{DB}.bak-{time.strftime('%Y%m%d-%H%M%S')}-functions"
    src, dst = sqlite3.connect(DB), sqlite3.connect(backup)
    src.backup(dst)
    dst.close()
    src.close()
    print(f"backup: {backup}")

    admin = next(u for u in (await Users.get_users())["users"] if u.role == "admin")
    for fid, path, name, desc, is_global in FUNCTIONS:
        content = replace_imports(open(path).read())
        module, ftype, frontmatter, _ = await load_function_module_by_id(fid, content=content)
        form = FunctionForm(id=fid, name=name, content=content,
                            meta=FunctionMeta(description=desc, manifest=frontmatter))
        form.meta.toggle = ftype == "filter" and bool(getattr(module, "toggle", False))
        if await Functions.get_function_by_id(fid):
            await Functions.update_function_by_id(fid, form.model_dump(exclude={"commit_message"}), user_id=admin.id,
                                                  module=module)
            print(f"updated {fid} ({ftype})")
        else:
            await Functions.insert_new_function(admin.id, ftype, form, module=module)
            print(f"created {fid} ({ftype})")
        await Functions.update_function_by_id(fid, {"is_active": True, "is_global": is_global}, user_id=admin.id)
        f = await Functions.get_function_by_id(fid)
        print(f"  active={f.is_active} global={f.is_global}")


asyncio.run(main())
