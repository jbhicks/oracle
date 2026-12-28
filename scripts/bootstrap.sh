#!/usr/bin/env bash
# Oracle bootstrap (Linux). Windows twin: scripts/bootstrap.ps1
# Creates $ORACLE_HOME (default ~/oracle) folders, installs aria2/python3/git/curl via the distro package manager
# (asks for sudo) and kiwix-tools as a portable tarball (md5-checked). Does NOT install models or Lemonade.
# Usage: scripts/bootstrap.sh [--skip-tools]
set -eu
OH="${ORACLE_HOME:-$HOME/oracle}"; export ORACLE_HOME="$OH"
mkdir -p "$OH"/{corpus,logs,models,tools,index,local}
echo "ORACLE_HOME=$OH   (add 'export ORACLE_HOME=$OH' to your shell profile to make it permanent)"
[ "${1:-}" = "--skip-tools" ] && exit 0
if ! command -v aria2c >/dev/null || ! command -v python3 >/dev/null || ! command -v git >/dev/null; then
  if   command -v apt-get >/dev/null; then sudo apt-get update && sudo apt-get install -y aria2 python3 python3-venv git curl
  elif command -v dnf     >/dev/null; then sudo dnf install -y aria2 python3 git curl
  elif command -v pacman  >/dev/null; then sudo pacman -S --needed --noconfirm aria2 python git curl
  elif command -v zypper  >/dev/null; then sudo zypper install -y aria2 python3 git curl
  else echo "Unknown package manager: install aria2, python3, git, curl yourself." >&2; fi
else echo "aria2/python3/git: present"; fi
if ! command -v kiwix-serve >/dev/null && ! find "$OH/tools" -name kiwix-serve -type f | grep -q .; then
  v=3.8.2; base=https://download.kiwix.org/release/kiwix-tools; arch=$(uname -m)
  f="kiwix-tools_linux-${arch}-musl-$v.tar.gz"
  curl -fL -o "$OH/tools/$f" "$base/$f" && {
    want=$(curl -fsSL "$base/$f.md5" | awk '{print $1}'); got=$(md5sum "$OH/tools/$f" | awk '{print $1}')
    [ "$want" = "$got" ] && tar -xzf "$OH/tools/$f" -C "$OH/tools" && echo "kiwix-tools installed under $OH/tools" || echo "kiwix-tools md5 mismatch; not extracted" >&2
  } || echo "No kiwix-tools tarball for $arch; try your distro package (kiwix-tools)." >&2
else echo "kiwix-serve: present"; fi
echo "Next: scripts/download.sh -t 1   (then scripts/status.sh, scripts/serve.sh)"
echo "LLM runtime: Lemonade (Linux packages: deb/rpm/PPA) or llama.cpp (Vulkan or ROCm build); see README."
