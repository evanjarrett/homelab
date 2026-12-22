"""Write Open WebUI's image-generation settings into its DB (persistent config).

Open WebUI persisted every image setting with its default on first boot, so env
vars are ignored; this writes the values directly. Run inside the pod, then
restart Open WebUI:

  for f in flux3_t2i.json flux3_edit.json zimage_t2i.json ming_transparent_t2i.json image_prompt_template.txt apply.py; do
    kubectl -n agent cp namespaces/agent/open-webui-images/$f <open-webui pod>:/tmp/$f; done
  kubectl -n agent exec deploy/open-webui -- sh -c \
    'cd /app/backend && WEBUI_SECRET_KEY="$(cat data/.webui_secret_key)" python3 /tmp/apply.py'
  kubectl -n agent rollout restart deploy/open-webui

Takes a consistent SQLite backup first (data/webui.db.bak-<timestamp>-imagegen).
"""
import json, sqlite3, time

from open_webui.utils.images.connections import get_image_model_ref, normalize_image_connection

DB = "/app/backend/data/webui.db"
URL = "http://comfyui.llm.svc.cluster.local:8188"
PUBLIC = [{"principal_type": "user", "principal_id": "*", "permission": "read"}]


def wf(name):
    return open(f"/tmp/{name}.json").read()


def gen_nodes():
    # Node ids match the workflow files: 4 prompt, 6 empty latent, 8 KSampler.
    return [
        {"type": "prompt", "key": "text", "node_ids": ["4"]},
        {"type": "width", "key": "width", "node_ids": ["6"]},
        {"type": "height", "key": "height", "node_ids": ["6"]},
        {"type": "n", "key": "batch_size", "node_ids": ["6"]},
        {"type": "seed", "key": "seed", "node_ids": ["8"]},
    ]


flux = normalize_image_connection({
    "id": "flux3-klein", "name": "FLUX 3 Klein", "type": "comfyui", "url": URL, "key": "",
    "config": {
        "enable": True, "auth_type": "none", "access_grants": PUBLIC, "size": "1024x1024",
        "capabilities": {"image_generation": True, "image_edit": True},
        "workflow": wf("flux3_t2i"), "nodes": gen_nodes(),
        # Edit: 11 LoadImage (Open WebUI uploads the chat image), output size follows it at ~1 MP.
        "edit_workflow": wf("flux3_edit"),
        "edit_nodes": [
            {"type": "prompt", "key": "text", "node_ids": ["4"]},
            {"type": "image", "key": "image", "node_ids": ["11"]},
            {"type": "seed", "key": "seed", "node_ids": ["8"]},
        ],
    },
})
zimg = normalize_image_connection({
    "id": "z-image-turbo", "name": "Z-Image Turbo", "type": "comfyui", "url": URL, "key": "",
    "config": {
        "enable": True, "auth_type": "none", "access_grants": PUBLIC, "size": "1024x1024",
        "capabilities": {"image_generation": True, "image_edit": False},
        "workflow": wf("zimage_t2i"), "nodes": gen_nodes(),
    },
})
# Ming-Image 0.2 Design: native RGBA. 12 steps, w4a8 text encoder. Its transparency trigger
# phrase is built into the workflow (node 11 prepends it), so the prompt goes to 11, not 4.
ming = normalize_image_connection({
    "id": "ming-transparent", "name": "Ming Design (transparent)", "type": "comfyui", "url": URL, "key": "",
    "config": {
        "enable": True, "auth_type": "none", "access_grants": PUBLIC, "size": "1024x1024",
        "capabilities": {"image_generation": True, "image_edit": False},
        "workflow": wf("ming_transparent_t2i"),
        "nodes": [
            {"type": "prompt", "key": "string_b", "node_ids": ["11"]},
            # ModelSamplingFlux (7) derives its shift from the size.
            {"type": "width", "key": "width", "node_ids": ["6", "7"]},
            {"type": "height", "key": "height", "node_ids": ["6", "7"]},
            {"type": "n", "key": "batch_size", "node_ids": ["6"]},
            {"type": "seed", "key": "seed", "node_ids": ["8"]},
        ],
    },
})
values = {
    "images.connections": [flux, zimg, ming],
    "image_generation.enable": True,
    "image_generation.default_model": get_image_model_ref("flux3-klein", ""),
    # The task model (TASK_MODEL_EXTERNAL=qwen -> Radiance) writes the image prompt
    # from the chat using BFL's FLUX 3 upsampler instructions.
    "image_generation.prompt.enable": True,
    "system_model.image.prompt_template": open("/tmp/image_prompt_template.txt").read(),
    "images.edit.enable": True,
    "images.edit.default_model": get_image_model_ref("flux3-klein", ""),
}

src = sqlite3.connect(DB)
bak = sqlite3.connect(f"{DB}.bak-{time.strftime('%Y%m%d-%H%M%S')}-imagegen")
src.backup(bak)
bak.close()
now = int(time.time())
for k, v in values.items():
    src.execute(
        "insert into config(key, value, updated_at) values(?,?,?) "
        "on conflict(key) do update set value=excluded.value, updated_at=excluded.updated_at",
        (k, json.dumps(v), now),
    )
src.commit()
print("wrote", ", ".join(values))
