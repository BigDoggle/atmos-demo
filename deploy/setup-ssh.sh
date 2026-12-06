#!/usr/bin/env bash
# 在 ECS 上以 root 执行一次；stdin 只读入专用 Ed25519 公钥。
set -euo pipefail
[[ $EUID == 0 ]]
IFS= read -r public_key
[[ $public_key =~ ^ssh-ed25519\ ([A-Za-z0-9+/=]+)(\ .*)?$ ]]
key="ssh-ed25519 ${BASH_REMATCH[1]}"
account=atoms-deploy
account_dir=/var/lib/atoms-ci-ssh
if id "$account" >/dev/null 2>&1; then
    [[ $(getent passwd "$account" | cut -d: -f6-7) == "$account_dir:/bin/sh" ]]
else
    useradd --system --no-create-home --home-dir "$account_dir" --shell /bin/sh "$account"
fi
install -d -m 755 -o root -g root "$account_dir" "$account_dir/.ssh"
entry='restrict,command="/usr/bin/sudo -n /usr/local/sbin/atoms-release \"$SSH_ORIGINAL_COMMAND\""'
entry="$entry $key"
auth="$account_dir/.ssh/authorized_keys"
if [[ -e $auth && $(cat "$auth") != "$entry" ]]; then
    echo "Existing deployment key differs; rotate it explicitly" >&2
    exit 1
fi
script_dir=$(cd "$(dirname "$0")" && pwd)
bash -n "$script_dir/release.sh"
rule=$(mktemp)
trap 'rm -f "$rule"' EXIT
printf '%s ALL=(root) NOPASSWD:NOSETENV: /usr/local/sbin/atoms-release\n' "$account" > "$rule"
visudo -cf "$rule"
install -o root -g root -m 0755 "$script_dir/release.sh" /usr/local/sbin/atoms-release.new
mv -fT /usr/local/sbin/atoms-release.new /usr/local/sbin/atoms-release
install -o root -g root -m 0440 "$rule" /etc/sudoers.d/atoms-deploy
printf '%s\n' "$entry" > "$auth"
chmod 644 "$auth"
echo "Installed restricted deployment key"
