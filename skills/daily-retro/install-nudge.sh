#!/bin/bash
# Registers the daily-retro SessionStart nudge in the user's global Claude Code settings.
set -euo pipefail
S=~/.claude/settings.json
if [ -f "$S" ]; then
  cp "$S" "$S.bak-$(date +%Y%m%d)"
else
  mkdir -p "$(dirname "$S")"
  echo '{}' > "$S"
fi
python3 - "$S" <<'EOF'
import json, sys
p = sys.argv[1]
s = json.load(open(p))
cmd = 'python3 ~/.ashborn/skills/daily-retro/retro-nudge.py'
hooks = s.setdefault('hooks', {}).setdefault('SessionStart', [])
if not any(h.get('command') == cmd for e in hooks for h in e.get('hooks', [])):
    hooks.append({'hooks': [{'type': 'command', 'command': cmd, 'timeout': 10}]})
json.dump(s, open(p, 'w'), indent=2)
open(p, 'a').write('\n')
print('SessionStart retro nudge registered in', p)
EOF
