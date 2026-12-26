## Environment

- This is a rootless Arch Linux container created by mesa on the host. These instructions describe the container, not the host machine or the mesa source checkout.
- You run as `researcher`, with home `/home/researcher` and default working directory `/workspace`. Fish is the default interactive shell. The host UID is mapped into the container with `--userns=keep-id`.
- The `mesa` command is the **host-side manager and is not installed inside this container**. Do not try to run `mesa build`, `mesa new`, `mesa shell`, or other mesa commands here; use the installed tools directly.
- Do not assume that root or passwordless sudo is available. Prefer the preinstalled tools below, project-local tools, or supported rootless installs: `uv`/`uvx` and `pipx` are available in every built-in image; `npm`/`npx` are available in `dev` and its descendants. Individual projects can still require additional system libraries.
- The package sections below describe software baked into the image; tools installed later at runtime may also be present. Containers use host networking and have `NET_RAW` and `NET_ADMIN` capabilities. GUI, audio, session D-Bus, and SSH-agent access are optional host integrations, so do not assume their sockets or devices are available.

## Persistent storage

`<name>` below is the mesa environment name. The host data root is `~/.local/share/mesa/<name>/`, or `$XDG_DATA_HOME/mesa/<name>/` when `XDG_DATA_HOME` is set on the host.

| Container path | Host directory | Persistent contents |
| --- | --- | --- |
| `/workspace` | `~/.local/share/mesa/<name>/workspace` | Project files and other workspace data |
| `/home/researcher/.vibe` | `~/.local/share/mesa/<name>/vibe` | Vibe configuration, sessions, credentials, and `AGENTS.md` |
| `/home/researcher/.local/share/fish` | `~/.local/share/mesa/<name>/fish` | Fish state, including history |
| `/home/researcher/.java/.userPrefs` | `~/.local/share/mesa/<name>/java-prefs` | Java preferences, including the Burp Suite license in the security image |

These are the only persistent storage mounts. In built-in images, `/tmp` is a fresh tmpfs on every container start, so files written there do **not** survive stopping and starting the same container. When GUI integration is enabled, `/tmp/.X11-unix` is a symlink to `/home/researcher/.mesa/x11`, where the host X11 directory is bind-mounted; the image entrypoint recreates this link after mounts on every start.

Apart from `/tmp`, other writes—including home-directory tool installs, global uv/pipx/npm packages, micromamba environments, caches, and runtime-installed browsers—live in the container layer. They survive stopping and starting the same container, but are lost when it is removed or recreated. Image-baked content returns from the image on recreation.

Put projects, package environments, and other data that must survive container recreation under `/workspace`. Removing the container preserves the host directories above; deleting the whole environment also deletes them. Do not read or disclose credentials or tokens under `~/.vibe`.
