"""Point Open WebUI's web search at the in-cluster SearXNG (../70-searxng.yaml).

Open WebUI saved every web-search setting with its default on first boot (persistent
config), so env vars are ignored and these settings are written into its DB directly.
Same pattern as ../open-webui-images/apply.py. Run inside the pod, then restart:

  kubectl -n agent cp namespaces/agent/open-webui-websearch/apply.py <open-webui pod>:/tmp/websearch.py
  kubectl -n agent exec deploy/open-webui -- python3 /tmp/websearch.py
  kubectl -n agent rollout restart deploy/open-webui

Takes a consistent SQLite backup first (data/webui.db.bak-<timestamp>-websearch).
Afterwards the globe toggle appears in the chat input. Admin > Settings > Web Search
shows the same values; edits made there land in the same rows, so pull them back here.
"""
import json, sqlite3, time

DB = "/app/backend/data/webui.db"

values = {
    "web.search.enable": True,
    "web.search.engine": "searxng",
    # Open WebUI adds format=json itself; SearXNG has json enabled in its settings.
    "web.search.searxng_query_url": "http://searxng.agent.svc.cluster.local:8080/search?q=<query>",
    # Default 3 is thin. Each result is fetched and chunked into the RAG embedder.
    "web.search.result_count": 5,
}

src = sqlite3.connect(DB)
bak = sqlite3.connect(f"{DB}.bak-{time.strftime('%Y%m%d-%H%M%S')}-websearch")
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
