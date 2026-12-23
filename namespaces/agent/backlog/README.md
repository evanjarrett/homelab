# Backlog: tickets at backlog.j5t.io

`../80-backlog.yaml` runs the board. The tickets are only on its volume (`backlog-data`), never in this public repo.

| File | What |
|---|---|
| `backlog.sh` | The `backlog` command for the workstation and Hermes. Runs the CLI in the pod. |
| `SKILL.md` | Tells Hermes how to use it. |

## Install the command

Flux does not apply these files. After changing one, copy it again:

    install -m 0755 backlog.sh ~/.local/bin/backlog
    H="kubectl exec -i -n agent deploy/hermes -c hermes --"
    $H sh -c 'cat > ~/.local/bin/backlog && chmod 755 ~/.local/bin/backlog' < backlog.sh
    $H sh -c 'mkdir -p $HERMES_HOME/skills/productivity/backlog && cat > $HERMES_HOME/skills/productivity/backlog/SKILL.md' < SKILL.md

Hermes needs no new rights: ServiceAccount `jett` can already exec in this namespace.

## Get a copy out

    kubectl exec -n agent deploy/backlog -c backlog -- tar -C /data -cz tickets > tickets-backup.tgz
