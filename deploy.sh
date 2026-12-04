#!/bin/sh
# Copy the Anker Solix control files into a Home Assistant config folder.
#
# Usage:
#   ./deploy.sh <config_dir> [packages_dir]              # on the HA host (e.g. after git pull)
#   ./deploy.sh <user@host:config_dir> [packages_dir]    # from another machine, over SSH
#
#   config_dir    host folder mounted as /config in the HA container
#   packages_dir  packages folder inside config_dir (default: packages)
#
# First time: delete the old "Anker smart control" automation in the UI,
# restart HA, check the settings, then switch on input_boolean.anker_setting_control_enabled.
# Package changes need a YAML reload or restart; pyscript files reload on their own.
set -eu

[ $# -ge 1 ] || { sed -n '2,13p' "$0"; exit 1; }
target=$1
packages=${2:-packages}
root=$(cd "$(dirname "$0")" && pwd)

# local file : path relative to the config folder
files="
anker_smart_control_package.yaml:$packages/anker_smart_control_package.yaml
pyscript/apps/anker_solix_control/__init__.py:pyscript/apps/anker_solix_control/__init__.py
pyscript/modules/anker_solix_control_core.py:pyscript/modules/anker_solix_control_core.py
"

case $target in
  *:*) host=${target%%:*}; dir=${target#*:} ;;   # remote
  *)   host=;              dir=$target ;;        # local
esac

for entry in $files; do
  src=$root/${entry%%:*}
  dst=$dir/${entry#*:}
  echo "${entry%%:*} -> ${host:+$host:}$dst"
  if [ -n "$host" ]; then
    ssh "$host" "mkdir -p '$(dirname "$dst")'"
    scp -q "$src" "$host:$dst"
  else
    mkdir -p "$(dirname "$dst")"
    cp "$src" "$dst"
  fi
done
echo "Done. First time: delete the old automation, restart HA, then switch the control on."
