#!/bin/zsh
# The deployment target and hostname are stored in this checkout's local Git config.
set -euo pipefail
cd "${0:A:h}"
target=$(git config --local --get gnd.readerHost)
domain=$(git config --local --get gnd.readerDomain)
[[ -n "$target" && -n "$domain" ]] || exit 1
ssh -T -o BatchMode=yes -o StrictHostKeyChecking=yes -o ConnectTimeout=10 "$target" \
    'sudo -n python3 -B /srv/gnd-reader/app/gnd_access.py owner-code' |
  python3 -c 'import json,re,sys
code = json.load(sys.stdin)
if not re.fullmatch(r"[A-Za-z0-9_-]{32}", code):
    raise SystemExit("未取得登录码")
sys.stdout.write(code)' | pbcopy
echo "一次性管理员登录码已复制，10 分钟内有效。请在管理页粘贴并登录。"
open "https://$domain/_admin"
