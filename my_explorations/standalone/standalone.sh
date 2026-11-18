#!/bin/sh
# 单模块(standalone)部署的一键入口
#
#   my_explorations/standalone/standalone.sh up       # 构建并启动（后台）
#   my_explorations/standalone/standalone.sh build    # 只构建镜像
#   my_explorations/standalone/standalone.sh status
#   my_explorations/standalone/standalone.sh logs     # docker logs -f
#   my_explorations/standalone/standalone.sh restart  # 改完 data/.config.yaml 后
#   my_explorations/standalone/standalone.sh check    # 本地检查配置（不启动容器）
#   my_explorations/standalone/standalone.sh down
#
# 日志面板：my_explorations/log-viewer/log-viewer.sh start

set -eu

HERE=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
REPO=$(CDPATH= cd -- "$HERE/../.." && pwd)
SERVER_DIR="$REPO/main/xiaozhi-server"
COMPOSE_FILE="$HERE/compose.standalone.yml"
CONFIG="$SERVER_DIR/data/.config.yaml"

compose() {
    docker compose --project-name xiaozhi-standalone -f "$COMPOSE_FILE" "$@"
}

need_config() {
    if [ ! -f "$CONFIG" ]; then
        echo "缺少 $CONFIG" >&2
        echo "先执行：cp $HERE/config.example.yaml $CONFIG  然后替换其中的 <...> 占位符" >&2
        exit 1
    fi
    if grep -q 'openssl rand -hex 32 的输出' "$CONFIG"; then
        echo "警告：auth_key 还是占位符，重启后 token 会全部失效（standalone-cloud-auth.md 陷阱 1）" >&2
    fi
}

case "${1:-}" in
    up)
        need_config
        compose up -d --build
        compose ps
        ;;
    build)
        compose build
        ;;
    down)
        compose down
        ;;
    status)
        compose ps
        ;;
    logs)
        compose logs -f --tail=200 xiaozhi-esp32-server
        ;;
    restart)
        need_config
        compose up -d --force-recreate
        ;;
    check)
        # 真正加载一次配置，确认 YAML 可解析、模块名都存在（不启动端口）
        cd "$SERVER_DIR"
        python3 - <<'PY'
import asyncio, sys
sys.path.insert(0, ".")
import config.config_loader as cl
cfg = asyncio.run(cl.load_config())
sel = cfg["selected_module"]
for module, name in sel.items():
    block = cfg.get(module) or {}
    if name not in block:
        sys.exit(f"selected_module.{module}={name} 在 {module} 段里找不到")
print("配置 OK：", ", ".join(f"{k}={v}" for k, v in sel.items()))
PY
        ;;
    *)
        echo "用法: $0 {up|build|down|status|logs|restart|check}" >&2
        exit 2
        ;;
esac
