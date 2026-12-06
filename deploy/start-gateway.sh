#!/bin/sh
set -eu

# 在进程启动时生成静态入口，Caddy 可继续发送 ETag 与 Last-Modified。
# 预览地址写进双引号属性，替换前先转义 HTML 特殊字符。
export PREVIEW_ORIGIN="${PREVIEW_ORIGIN:-http://localhost:18081}"
origin="${WORKBENCH_ORIGIN:-http://localhost:18080}"
host="${origin#*://}"
export TRIAL_BASE="${host%%:*}"
# 公网使用按需签发的单域名证书；本机的 *.localhost 走预览端口。
if [ "${origin%%:*}" = https ]; then
    cat > /etc/caddy/trial-site.caddy <<'CADDY'
https:// {
    tls {
        on_demand
    }
    @trial host *.{$TRIAL_BASE}
    handle @trial {
        import serve_trial
    }
    handle {
        respond 404
    }
}
CADDY
else
    cat > /etc/caddy/trial-site.caddy <<'CADDY'
http://*.{$TRIAL_BASE}:8081, http://*.{$TRIAL_BASE}:80 {
    import serve_trial
}
CADDY
fi
awk '
BEGIN {
    marker = "__ATOMS_PREVIEW_ORIGIN__"
    origin = ENVIRON["PREVIEW_ORIGIN"]
    gsub(/&/, "\\&amp;", origin)
    gsub(/"/, "\\&quot;", origin)
    gsub(/</, "\\&lt;", origin)
    gsub(/>/, "\\&gt;", origin)
}
{
    pos = index($0, marker)
    if (pos) print substr($0, 1, pos - 1) origin substr($0, pos + length(marker))
    else print
}' /etc/caddy/workbench.html > /srv/index.html
exec "$@"
