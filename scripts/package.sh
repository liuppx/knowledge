#!/usr/bin/env bash
set -euo pipefail
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
source "$SCRIPT_DIR/package-common.sh"
package_common_init knowledge "$@"
for command_name in npm uv; do command -v "$command_name" >/dev/null 2>&1 || package_fail "$command_name is required"; done
(cd "$PACKAGE_ROOT_DIR" && uv lock --check)
(cd "$PACKAGE_ROOT_DIR/web" && npm install --no-audit --no-fund && npm run build)
[[ -f "$PACKAGE_ROOT_DIR/web/dist/index.html" ]] || package_fail 'web build output is missing'
package_make_root knowledge-service
for directory in knowledge docs migrations; do [[ ! -d "$PACKAGE_ROOT_DIR/$directory" ]] || cp -R "$PACKAGE_ROOT_DIR/$directory" "$PACKAGE_DIR/$directory"; done
for file in alembic.ini pyproject.toml uv.lock requirements.txt knowledge.toml.template; do [[ ! -f "$PACKAGE_ROOT_DIR/$file" ]] || cp "$PACKAGE_ROOT_DIR/$file" "$PACKAGE_DIR/"; done
package_copy_scripts "$PACKAGE_DIR/scripts"
for file in config_backup.sh backup.conf.template .passphrase-file.template; do
  [[ -f "$PACKAGE_DIR/scripts/$file" ]] || package_fail "service package is missing scripts/$file"
done
package_strip_build_files "$PACKAGE_DIR"
find "$PACKAGE_DIR" -type d -name __pycache__ -prune -exec rm -rf {} +
package_finish_artifact service knowledge

package_make_root knowledge-web
PACKAGE_HEALTH_PATH=/index.html
cp -R "$PACKAGE_ROOT_DIR/web/dist/." "$PACKAGE_DIR/"
package_finish_artifact static
package_finish
