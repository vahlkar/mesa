## Base image (`base` / `latest`)

This layer is included in every built-in mesa image, in addition to the standard Arch Linux base utilities.

- **Shell and terminal:** `fish`, `bash`, `vim`, `tmux`, `less`, `jq`, and `man` (`man-db`, with Linux manual pages from `man-pages`).
- **Files and search:** `git`, `file`, `ripgrep` (`rg`), `fd`, `unzip`, and `7zip` (`7z`, `7za`, and `7zr`). Standard Arch archive tools such as `tar`, `gzip`, `bzip2`, and `xz` are also present.
- **Network:** `openssh` (`ssh`, `scp`, and `sftp`), `curl`, `wget`, and `bind` utilities including `dig`, `host`, and `nslookup`.
- **Clipboards:** `xclip` and `wl-clipboard` (`wl-copy` and `wl-paste`). Using them requires the appropriate host GUI integration.
- **Python:** `python`, `python-pipx` (`pipx`), `uv`, and `uvx`; `python-filelock` is installed for pipx compatibility.
- **User tooling:** dotfiles are cloned into `~/.dotfiles`. Mistral Vibe is installed as a uv tool and provides the `vibe` command. User executables under `~/.local/bin` are on `PATH`.
