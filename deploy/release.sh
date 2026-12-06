#!/usr/bin/env bash
# 由专用 SSH 密钥的强制命令调用。主机上的此文件由 root 持有。
set -euo pipefail
umask 077
release_pattern='deploy ([0-9a-f]{40}) (sha256:[0-9a-f]{64}) (sha256:[0-9a-f]{64}) (sha256:[0-9a-f]{64})'
if [[ $# != 1 || ! $1 =~ ^${release_pattern}$ ]]; then
    echo "Expected a release SHA and three image digests" >&2
    exit 2
fi
sha=${BASH_REMATCH[1]}
digests=("${BASH_REMATCH[2]}" "${BASH_REMATCH[3]}" "${BASH_REMATCH[4]}")
services=(gateway api agent)
project=/opt/atmos-demo
state=/var/lib/atmos-demo/deploy
install -d -m 700 "$state/releases"
exec 9>"$state/lock"
flock -w 600 9

compose() {
    local release=$1
    shift
    DEPLOY_REVISION="$(cat "$release/revision")" docker compose -p atmos-demo \
        --env-file "$project/.env" -f "$release/compose.yaml" -f "$release/images.yaml" "$@"
}

make_release() {
    local revision=$1 dir
    dir=$(mktemp -d "$state/releases/release.XXXXXXXX")
    git -C "$project" archive "$revision" | tar -x -C "$dir" || return 1
    printf '%s\n' "$revision" > "$dir/revision"
    printf 'services:\n' > "$dir/images.yaml"
    printf '%s\n' "$dir"
}

record_image() {
    printf '  %s:\n    image: "%s"\n' "$2" "$3" >> "$1/images.yaml"
    printf '%s\n' "$3" >> "$1/images"
}

point_to() {
    ln -sfn "$2" "$state/$1.new"
    mv -Tf "$state/$1.new" "$state/$1"
}

start_release() {
    compose "$1" up -d --no-build --pull never --remove-orphans --wait --wait-timeout 120
}

check_public() {
    local dir=$1 expected=$2 origins
    origins=$(compose "$dir" exec -T api python -c 'import os; print(os.environ["WORKBENCH_ORIGIN"]); print(os.environ["PREVIEW_ORIGIN"])') || return 1
    mapfile -t endpoints <<< "$origins"
    python3 - "$expected" "${endpoints[@]}" <<'PY'
import json, sys, time
from urllib.request import urlopen

revision, workbench, preview = sys.argv[1:]
def get(url):
    with urlopen(url, timeout=6) as response:
        return response.read()

for attempt in range(8):
    try:
        health = json.loads(get(workbench + "/api/health"))
        runtime = json.loads(get(workbench + "/api/runtime"))
        if health.get("status") != "ok" or health.get("storage") != "sqlite":
            raise ValueError("SQLite health check failed")
        if revision != "bootstrap" and health.get("revision") != revision:
            raise ValueError("Public revision differs from expected commit")
        if runtime.get("status") != "ready" or not runtime.get("key_configured"):
            raise ValueError("Pi runtime is unavailable")
        if b'id="root"' not in get(preview + "/"):
            raise ValueError("Preview entry point unavailable")
        break
    except Exception:
        if attempt == 7:
            raise
        time.sleep(2)
PY
}

# 同一个 Compose 项目名继续使用原有卷。首次切换前为正在服务的镜像保存独立标签。
cd "$project"
if [[ ! -L $state/current ]]; then
    initial=$(make_release "$(git rev-parse HEAD)")
    for service in "${services[@]}"; do
        container=$(docker compose -p atmos-demo ps -q "$service")
        image=$(docker inspect -f '{{.Image}}' "$container")
        tag="atmos-bootstrap-$service:$(cat "$initial/revision")"
        docker tag "$image" "$tag"
        record_image "$initial" "$service" "$tag"
    done
    touch "$initial/bootstrap"
    point_to current "$initial"
fi

old=$(readlink -e "$state/current")
recover() {
    local expected
    expected=$(cat "$old/revision")
    if [[ -f $old/bootstrap ]]; then expected=bootstrap; fi
    start_release "$old" && check_public "$old" "$expected"
}

# 若 SSH 或宿主机在切换中断开，下一次发布先恢复最近一次已验收的版本。
if [[ -f $state/pending ]]; then
    recover
    rm -f "$state/pending"
fi

latest_main() {
    git fetch --quiet origin refs/heads/main:refs/remotes/origin/main || return 2
    [[ $(git rev-parse refs/remotes/origin/main) == "$sha" ]]
}

skip_if_superseded() {
    local status=0
    latest_main || status=$?
    case "$status" in
        0) ;;
        1) echo "Superseded by a newer main commit; skipped $sha"; exit 0 ;;
        *) exit "$status" ;;
    esac
}

skip_if_superseded
git diff --quiet && git diff --cached --quiet || { echo "Tracked deployment checkout has local changes" >&2; exit 1; }
git merge-base --is-ancestor HEAD "$sha"
IFS= read -r actor
IFS= read -r registry_token
[[ -n $actor && $actor != -* && ${#actor} -le 100 && -n $registry_token ]] || { echo "Missing registry credentials" >&2; exit 2; }
export DOCKER_CONFIG
DOCKER_CONFIG=$(mktemp -d /run/atmos-registry.XXXXXXXX)
on_exit() {
    local status=$?
    trap - EXIT HUP INT TERM
    if [[ -f $state/pending ]]; then
        if recover; then
            rm -f "$state/pending"
            echo "Restored previous release" >&2
        else
            echo "Rollback needs operator attention" >&2
        fi
        status=1
    fi
    rm -rf -- "$DOCKER_CONFIG"
    exit "$status"
}
trap on_exit EXIT
trap 'exit 1' HUP INT TERM
printf '%s' "$registry_token" | docker login ghcr.io -u "$actor" --password-stdin >/dev/null
unset registry_token
candidate=$(make_release "$sha")
for i in "${!services[@]}"; do
    service=${services[$i]}
    image="ghcr.io/bigdoggle/atoms-demo-$service@${digests[$i]}"
    docker pull "$image" >/dev/null
    record_image "$candidate" "$service" "$image"
done
compose "$candidate" config --quiet
skip_if_superseded
touch "$state/pending"
start_release "$candidate"
check_public "$candidate" "$sha"
git merge --ff-only --quiet "$sha"
point_to previous "$old"
point_to current "$candidate"
rm -f "$state/pending"
echo "Deployed and verified $sha"

# 保留当前及上一版。仅清理本发布器记录的旧目录和镜像引用。
for dir in "$state"/releases/release.*; do
    [[ $dir == "$old" || $dir == "$candidate" ]] && continue
    if [[ -f $dir/images ]]; then
        while IFS= read -r ref; do
            if ! grep -Fxq "$ref" "$old/images" "$candidate/images"; then
                docker image rm "$ref" >/dev/null 2>&1 || true
            fi
        done < "$dir/images"
    fi
    rm -rf -- "$dir"
done
