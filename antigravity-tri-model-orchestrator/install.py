#!/usr/bin/env python3
"""Cross-platform installer for the Antigravity Tri-Model Orchestrator plugin.

Installs the plugin into ~/.gemini/config/plugins/tri-model-orchestrator (or a custom
target directory), preserves any existing .env file, creates an isolated Python venv,
installs dependencies, and writes a machine-local mcp_config.json.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

PLUGIN_DIR_NAME = "tri-model-orchestrator"


def _default_plugin_root() -> Path:
    return Path.home() / ".gemini" / "config" / "plugins" / PLUGIN_DIR_NAME


def _venv_python(venv_dir: Path) -> Path:
    if os.name == "nt":
        return venv_dir / "Scripts" / "python.exe"
    return venv_dir / "bin" / "python"


def _copy_plugin_files(src_plugin: Path, dst_plugin: Path, dry_run: bool) -> None:
    rel_files = [
        "plugin.json",
        ".env.example",
        "README.md",
        "rules/AGENTS.md",
        "skills/tri-model-orchestrate/SKILL.md",
        "server/orchestrator_mcp.py",
        "server/prompts.py",
        "server/requirements.txt",
    ]
    for rel in rel_files:
        src = src_plugin / rel
        dst = dst_plugin / rel
        if not src.exists():
            raise FileNotFoundError(f"Missing expected source file: {src}")
        print(f"  copy  {rel} -> {dst}")
        if not dry_run:
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)


def _backup_existing(dst_plugin: Path, dry_run: bool) -> Path | None:
    if not dst_plugin.exists():
        return None
    stamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    # Place backups outside the plugins/ directory so Antigravity never discovers them as duplicate plugins.
    backup_dir = dst_plugin.parent.parent / "plugin-backups" / f"{dst_plugin.name}-{stamp}"
    print(f"Backing up existing plugin config (excluding .venv) to: {backup_dir}")
    if not dry_run:
        backup_dir.parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(
            dst_plugin,
            backup_dir,
            ignore=shutil.ignore_patterns(".venv", "__pycache__", "*.pyc"),
        )
    return backup_dir


def _setup_venv(dst_plugin: Path, python_exe: str, dry_run: bool) -> Path:
    venv_dir = dst_plugin / "server" / ".venv"
    venv_py = _venv_python(venv_dir)
    req_file = dst_plugin / "server" / "requirements.txt"

    uv_bin = shutil.which("uv")
    if uv_bin:
        venv_cmd = [uv_bin, "venv", str(venv_dir), "--python", python_exe]
        install_cmd = [uv_bin, "pip", "install", "--python", str(venv_py), "-r", str(req_file)]
    else:
        venv_cmd = [python_exe, "-m", "venv", str(venv_dir)]
        install_cmd = [str(venv_py), "-m", "pip", "install", "-r", str(req_file)]

    print(f"Creating virtual environment: {' '.join(venv_cmd)}")
    if not dry_run:
        subprocess.run(venv_cmd, check=True)

    print(f"Installing dependencies: {' '.join(install_cmd)}")
    if not dry_run:
        subprocess.run(install_cmd, check=True)

    return venv_py


def _write_mcp_config(
    dst_plugin: Path,
    venv_py: Path,
    luna_model: str,
    sol_model: str,
    dry_run: bool,
) -> Path:
    server_script = dst_plugin / "server" / "orchestrator_mcp.py"
    # Keep the server key short: Antigravity prefixes plugin MCP tools as
    # `mcp_<pluginName>_<serverKey>_<toolName>` with a 64-character max.
    cfg = {
        "mcpServers": {
            "mcp": {
                "command": venv_py.as_posix(),
                "args": [server_script.as_posix()],
                "env": {
                    "LUNA_MODEL": luna_model,
                    "SOL_MODEL": sol_model,
                },
            }
        }
    }
    out_path = dst_plugin / "mcp_config.json"
    print(f"Writing MCP config: {out_path}")
    if not dry_run:
        out_path.write_text(json.dumps(cfg, indent=2) + "\n", encoding="utf-8")
    return out_path


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Install or update the Antigravity Tri-Model Orchestrator plugin."
    )
    parser.add_argument(
        "--target",
        type=Path,
        default=_default_plugin_root(),
        help="Destination plugin directory (default: ~/.gemini/config/plugins/tri-model-orchestrator)",
    )
    parser.add_argument(
        "--python",
        dest="python_exe",
        default=sys.executable,
        help="Python executable used to create the plugin virtual environment (default: current Python)",
    )
    parser.add_argument(
        "--luna-model",
        default="gpt-6-luna",
        help="Model ID for the Main Worker (default: gpt-6-luna)",
    )
    parser.add_argument(
        "--sol-model",
        default="gpt-6.2-sol",
        help="Model ID for the Reviewer & Complex Worker (default: gpt-6.2-sol)",
    )
    parser.add_argument(
        "--skip-venv",
        action="store_true",
        help="Copy files and update mcp_config.json without recreating the virtual environment.",
    )
    parser.add_argument(
        "--no-backup",
        action="store_true",
        help="Do not create a backup directory if the destination already exists.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Print planned actions without writing files or installing packages.",
    )
    args = parser.parse_args()

    repo_bundle_dir = Path(__file__).resolve().parent
    src_plugin = repo_bundle_dir / "plugin"
    dst_plugin = args.target.expanduser().resolve()

    print(f"Source bundle : {src_plugin}")
    print(f"Target plugin : {dst_plugin}")
    if args.dry_run:
        print("Mode          : DRY RUN (no changes will be made)")

    if not args.no_backup:
        _backup_existing(dst_plugin, dry_run=args.dry_run)

    _copy_plugin_files(src_plugin, dst_plugin, dry_run=args.dry_run)

    venv_py = _venv_python(dst_plugin / "server" / ".venv")
    if not args.skip_venv:
        venv_py = _setup_venv(dst_plugin, args.python_exe, dry_run=args.dry_run)

    _write_mcp_config(
        dst_plugin=dst_plugin,
        venv_py=venv_py,
        luna_model=args.luna_model,
        sol_model=args.sol_model,
        dry_run=args.dry_run,
    )

    env_path = dst_plugin / ".env"
    print("\nInstallation complete!")
    if env_path.exists():
        print(f"Existing credentials preserved at: {env_path}")
    else:
        print(
            "Next step: configure your OpenAI-compatible credentials by copying\n"
            f"  {dst_plugin / '.env.example'}\n"
            f"to\n"
            f"  {env_path}\n"
            "and setting EXTERNAL_API_BASE_URL and EXTERNAL_API_KEY "
            "(or export them as user/system environment variables)."
        )
    print(
        "\nThen open Antigravity and ask:\n"
        '  "Check Tri-Model Orchestrator status and verify API connectivity"'
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
