#!/usr/bin/env bash
# Select a supported Node without depending on T3's cached shell PATH.
pi_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
pi_node=""
for candidate in "${PI_NODE:-}" /opt/homebrew/bin/node /usr/local/bin/node "$(command -v node || true)"; do
  if [[ -x "$candidate" ]] && "$candidate" -e 'const [major, minor] = process.versions.node.split(".").map(Number); process.exit(major > 22 || (major === 22 && minor >= 19) ? 0 : 1)' 2>/dev/null; then
    pi_node="$candidate"
    break
  fi
done
if [[ -z "$pi_node" ]]; then
  echo "Pi requires Node >=22.19. Set PI_NODE to a supported Node executable." >&2
  exit 1
fi
export PATH="$(dirname "$pi_node"):$PATH"
