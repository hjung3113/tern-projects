#!/usr/bin/env bash
# Run from WSL. Install a local copy with no git origin or runtime builder.
set -euo pipefail
umask 077
cd "$(dirname "$0")/.."
[[ "${WSL_DISTRO_NAME:-}" =~ ^[A-Za-z0-9_.-]+$ ]] || { echo 'Run inside WSL' >&2; exit 1; }
plugins="$(tern plugin dir | tr -d '\r')"
[[ "$plugins" =~ ^[A-Za-z]: ]] || { echo 'Expected the Windows tern.com wrapper' >&2; exit 1; }
plugins="$(wslpath -u "$plugins")"
prefix="$HOME/.local/lib/tern-projects"
data="$HOME/.local/share/tern-projects"
check_protocol() {
    "$1" --db "$data/index.sqlite" library <<<'{"op":"local-tools","action":"check"}' |
        python3 -I -c 'import json,sys
if json.load(sys.stdin) != {"backend":"offline-wsl","protocol":1}:
    raise SystemExit("Unexpected Projects backend")
print("Projects offline-wsl protocol 1 OK")'
}
case "${1:-}" in
  --check)
    cmp scripts/project_team.py "$prefix/project_team.py"
    cmp scripts/conductor_bridge.py "$prefix/conductor_bridge.py"
    /usr/bin/python3 -I "$prefix/conductor_bridge.py" <<<'{"action":"board"}' >/dev/null
    cmp plugin.toml "$plugins/tern-projects/plugin.toml"
    cmp lib/conductor.luau "$plugins/tern-projects/lib/conductor.luau"
    cmp blocks/board.luau "$plugins/tern-projects/blocks/board.luau"
    cmp blocks/panel.luau "$plugins/tern-projects/blocks/panel.luau"
    cmp lib/wsl.luau "$plugins/tern-projects/lib/wsl.luau"
    [[ ! -f "$plugins/tern-projects/.tern-origin.json" ]] || { echo "Unexpected plugin origin" >&2; exit 1; }
    check_protocol "$prefix/tern-projects"
    exit ;;
  --replace) options=(--force) ;;
  "") options=()
      if [[ -e "$plugins/tern-projects" || -e "$prefix/tern-projects" ]]; then
          echo 'Back up Projects data and close active operations before re-running with --replace.' >&2
          exit 1
      fi ;;
  *) echo 'Usage: bash scripts/install-wsl.sh [--check|--replace]' >&2; exit 2 ;;
esac
[[ ! -e "$plugins/tern-projects.path" ]] || { echo 'Unlink the existing Projects plugin first.' >&2; exit 1; }
binary="${TERN_PROJECTS_BINARY:-indexer/target/release/tern-projects}"
if [[ -z "${TERN_PROJECTS_BINARY:-}" ]]; then
    cargo build --manifest-path indexer/Cargo.toml --release --frozen
fi
[[ -x "$binary" ]] || { echo "Missing prebuilt WSL indexer" >&2; exit 1; }
mkdir -p "$prefix" "$data"
check_protocol "$binary"
stage="$(mktemp -d)"
trap 'rm -rf -- "$stage"' EXIT
mkdir "$stage/tern-projects"
cp -R plugin.toml LICENSE host.luau window.luau styles.css lib blocks locales "$stage/tern-projects/"
python3 -I - "$stage/tern-projects/lib/wsl-settings.luau" <<'PY'
import json, os, sys
from pathlib import Path
home = str(Path.home())
paths = [p for p in os.environ['PATH'].split(':') if p.startswith('/') and not p.startswith(('/mnt/', '//'))]
if not all(s.isprintable() for s in [home,*paths]):
    raise SystemExit("Invalid WSL path")
cfg = dict(distro=os.environ['WSL_DISTRO_NAME'], home=home, path=':'.join(paths))
Path(sys.argv[1]).write_text('--!strict\nreturn {'+', '.join(k+' = '+json.dumps(v,ensure_ascii=False) for k,v in cfg.items())+'}\n')
PY
if [[ -e "$prefix/project_team.py" ]]; then cp "$prefix/project_team.py" "$stage/team"; fi
install -m 600 scripts/project_team.py "$prefix/project_team.py.new"
if [[ -e "$prefix/conductor_bridge.py" ]]; then cp "$prefix/conductor_bridge.py" "$stage/bridge"; fi
install -m 600 scripts/conductor_bridge.py "$prefix/conductor_bridge.py.new"
if [[ -e "$prefix/tern-projects" ]]; then cp "$prefix/tern-projects" "$stage/backup"; fi
install -m 700 "$binary" "$prefix/tern-projects.new"
mv -f "$prefix/tern-projects.new" "$prefix/tern-projects"
mv -f "$prefix/project_team.py.new" "$prefix/project_team.py"
mv -f "$prefix/conductor_bridge.py.new" "$prefix/conductor_bridge.py"
if ! tern plugin install "${options[@]}" "$(wslpath -w "$stage/tern-projects")"; then
    if [[ -f "$stage/team" ]]; then install -m 600 "$stage/team" "$prefix/project_team.py"
    else rm -f "$prefix/project_team.py"; fi
    if [[ -f "$stage/bridge" ]]; then install -m 600 "$stage/bridge" "$prefix/conductor_bridge.py"
    else rm -f "$prefix/conductor_bridge.py"; fi
    if [[ -f "$stage/backup" ]]; then install -m 700 "$stage/backup" "$prefix/tern-projects"
    else rm -f "$prefix/tern-projects"; fi
    exit 1
fi
echo 'Installed local tern-projects. Run bash scripts/install-wsl.sh --check'
