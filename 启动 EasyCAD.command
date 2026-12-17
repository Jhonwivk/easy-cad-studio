#!/bin/zsh
set -eu
cd -- "$(dirname "$0")"
export PATH="$HOME/.local/bin:/opt/homebrew/bin:/usr/local/bin:$PATH"
if ! command -v codex >/dev/null && [[ -x /Applications/Codex.app/Contents/Resources/codex ]]; then
    export PATH="$PATH:/Applications/Codex.app/Contents/Resources"
fi
if ! command -v node >/dev/null; then
    for dir in "$HOME"/.nvm/versions/node/v24*/bin(N/); do
        export PATH="$dir:$PATH"
    done
fi
url="http://127.0.0.1:8767"
ready() {
    /usr/bin/curl --max-time 15 -fs "$url/api/state" | /usr/bin/grep -q '"project"'
}
if ready; then
    open "$url/"
    exit 0
fi
if [[ ! -x .venv/bin/python ]]; then
    uv sync --frozen
fi
if [[ ! -f dist/index.html ]] || [[ -n "$(find web index.html -newer dist/index.html -print -quit)" ]]; then
    [[ -d node_modules ]] || pnpm install --frozen-lockfile
    pnpm build
fi
echo '正在打开 EasyCAD，关闭本窗口会停止本地服务。'
(
    for n in {1..120}; do
        if ready; then
            open "$url/"
            exit 0
        fi
        sleep 0.5
    done
) &
exec .venv/bin/python -m studio
