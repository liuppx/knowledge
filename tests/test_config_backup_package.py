from __future__ import annotations

import os
import io
import shutil
import subprocess
import tarfile
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[1]


def test_config_backup_script_has_valid_bash_syntax():
    result = subprocess.run(
        ["bash", "-n", str(ROOT / "scripts/config_backup.sh")],
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 0, result.stderr


def _backup_fixture(tmp_path: Path) -> tuple[Path, dict[str, str]]:
    release = tmp_path / "knowledge-service-v0.1.0-abcdef0"
    scripts = release / "scripts"
    scripts.mkdir(parents=True)
    source = (ROOT / "scripts/config_backup.sh").read_text()
    replacements = {
        "/data/${MODULE_NAME}": f"{tmp_path}/data/${{MODULE_NAME}}",
        "/opt/backup": f"{tmp_path}/backup",
        "/opt/logs": f"{tmp_path}/logs",
        "/etc/nginx/conf.d/knowledge.conf": f"{tmp_path}/nginx/knowledge.conf",
    }
    for original, replacement in replacements.items():
        source = source.replace(original, replacement)
    script = scripts / "config_backup.sh"
    script.write_text(source)

    gpg_dir = tmp_path / "bin"
    gpg_dir.mkdir()
    fake_gpg = gpg_dir / "gpg"
    fake_gpg.write_text(
        "#!/bin/bash\n"
        "set -eu\n"
        "output=\n"
        "while [[ $# -gt 0 ]]; do\n"
        "  if [[ $1 == -o ]]; then output=$2; shift 2; else shift; fi\n"
        "done\n"
        "[[ -n $output ]]\n"
        "cat > \"$output\"\n"
    )
    fake_gpg.chmod(0o755)
    env = os.environ.copy()
    env["PATH"] = f"{gpg_dir}:{env['PATH']}"
    env["COPYFILE_DISABLE"] = "1"

    data_dir = tmp_path / "data/knowledge"
    data_dir.mkdir(parents=True)
    (data_dir / "backup.conf").write_text(
        'BACKUP_CONF_FLAG="True"\n'
        'BACKUP_CONF_PREFIX=""\n'
        'BACKUP_CONF_SUFFIX=".conf.tar.gz.gpg"\n'
    )
    (data_dir / ".passphrase-file").write_text("test-only-secret\n")
    (release / "knowledge.toml").write_text('[application]\napp_name = "test"\n')
    nginx_dir = tmp_path / "nginx"
    nginx_dir.mkdir()
    (nginx_dir / "knowledge.conf").write_text("server { # test fixture }\n")
    return script, env


def test_config_backup_creates_private_archive_with_runtime_config(tmp_path: Path):
    script, env = _backup_fixture(tmp_path)

    result = subprocess.run(["bash", str(script)], capture_output=True, text=True, env=env)

    assert result.returncode == 0, result.stderr
    archive = tmp_path / "backup/knowledge-service-v0.1.0-abcdef0.conf.tar.gz.gpg"
    assert archive.is_file()
    assert archive.stat().st_mode & 0o777 == 0o600
    listing = subprocess.run(
        ["tar", "-tzf", str(archive)], capture_output=True, text=True, check=True
    ).stdout.splitlines()
    assert "knowledge.toml" in listing
    assert "knowledge.conf" in listing


def test_config_backup_round_trips_with_gpg(tmp_path: Path):
    real_gpg = shutil.which("gpg")
    if real_gpg is None:
        pytest.skip("gpg is unavailable")
    script, env = _backup_fixture(tmp_path)
    (tmp_path / "bin/gpg").unlink()

    result = subprocess.run(["bash", str(script)], capture_output=True, text=True, env=env)

    assert result.returncode == 0, result.stderr
    archive = tmp_path / "backup/knowledge-service-v0.1.0-abcdef0.conf.tar.gz.gpg"
    decrypted = subprocess.run(
        [
            real_gpg,
            "--batch",
            "--yes",
            "--pinentry-mode",
            "loopback",
            "--passphrase",
            "test-only-secret",
            "--decrypt",
            str(archive),
        ],
        capture_output=True,
        check=False,
    )
    assert decrypted.returncode == 0, decrypted.stderr.decode(errors="replace")
    with tarfile.open(fileobj=io.BytesIO(decrypted.stdout), mode="r:gz") as tar:
        assert {Path(name).name for name in tar.getnames()} == {"knowledge.toml", "knowledge.conf"}


def test_config_backup_skips_when_disabled_without_passphrase(tmp_path: Path):
    script, env = _backup_fixture(tmp_path)
    backup_conf = tmp_path / "data/knowledge/backup.conf"
    backup_conf.write_text('BACKUP_CONF_FLAG="False"\n')
    (tmp_path / "data/knowledge/.passphrase-file").unlink()

    result = subprocess.run(["bash", str(script)], capture_output=True, text=True, env=env)

    assert result.returncode == 0, result.stderr
    assert "BACKUP_CONF_FLAG=False" in result.stdout
    assert not (tmp_path / "backup").exists()


def test_config_backup_fails_clearly_without_passphrase(tmp_path: Path):
    script, env = _backup_fixture(tmp_path)
    (tmp_path / "data/knowledge/.passphrase-file").unlink()

    result = subprocess.run(["bash", str(script)], capture_output=True, text=True, env=env)

    assert result.returncode != 0
    assert "GPG passphrase file is missing or empty" in result.stderr


def test_service_package_includes_required_config_backup_assets():
    required_files = (
        "config_backup.sh",
        "backup.conf.template",
        ".passphrase-file.template",
    )
    for filename in required_files:
        assert (ROOT / "scripts" / filename).is_file()

    package_script = (ROOT / "scripts/package.sh").read_text()
    package_common = (ROOT / "scripts/package-common.sh").read_text()
    assert 'package_copy_scripts "$PACKAGE_DIR/scripts"' in package_script
    assert 'for file in config_backup.sh backup.conf.template .passphrase-file.template' in package_script
    assert 'cp -R "$PACKAGE_ROOT_DIR/scripts/." "$destination/"' in package_common


def test_config_backup_encrypts_the_runtime_toml():
    script = (ROOT / "scripts/config_backup.sh").read_text()

    assert 'CONFIG_FILE="${MODULE_DIR}/knowledge.toml"' in script
    assert 'PASSPHRASE_FILE="/data/${MODULE_NAME}/.passphrase-file"' in script
    assert "--cipher-algo AES256" in script
    assert "knowledge.toml" in script
