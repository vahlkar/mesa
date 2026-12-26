# mesa

Manage disposable, GUI-capable Podman work environments with a single command.

`mesa` wraps Podman to build and run isolated Arch Linux containers with a
persistent, host-mounted workspace. Each environment gets its own container
and workspace directory — so you can experiment freely, throw the container
away, and keep your files (or wipe everything with one command).

## What's in the box

- `mesa` — the manager script (build, create, attach, destroy environments)
- `Dockerfile` — the **base** image: a lean Arch Linux with `fish`, `tmux`,
  `vim`, `python` (plus `pipx`, `uv`), `git`, `openssh`, `curl`/`wget`,
  `ripgrep`, `fd`, `jq`, `less`, `file`, `bind` (dig/dns), `unzip`/`7zip`,
  `man-db`/`man-pages`, your dotfiles, and the Mistral Vibe coding agent
- `images/` — image variants, stacked: `dev` (build/debug toolchain:
  `base-devel`, `gdb`, Node.js/`npm`/`npx`, `github-cli`/`glab`, micromamba)
  on the base; `security` (offensive and reverse-engineering tools plus Burp
  Suite Professional) and `ide` (VS Code, `jdk-openjdk`, Playwright with
  Chromium) on `dev`
- Rootless containers with `--userns=keep-id`, so bind-mounted files are owned
  by your host user instead of root
- GUI support: the `--gui` socket set grafts your Wayland/X11 sockets and
  `/dev/dri` (the default set), so graphical apps run inside the container;
  audio, session D-Bus, and the SSH agent are opt-in grafts
- `micromamba` (aliased to `m`) in the `dev` variant, the Mistral Vibe coding
  agent (`vibe`, installed as a uv tool under `~/.local/bin`), dotfiles, and
  `fish` preinstalled in the image
- Node.js, `npm`, and `npx` in `dev` (and therefore `ide`/`security`); npm's
  global prefix is `~/.local`, so global installs work without root

## Requirements

- Python 3 (the `mesa` script)
- Podman (rootless)
- A Wayland or X11 session on the host (for GUI apps)

## Quick start

```sh
# Build the image (required once, and after any Dockerfile change)
./mesa build

# Start a fresh environment (named "default")
./mesa new

# Attach to it
./mesa shell
```

Named environments are fully isolated from each other:

```sh
./mesa new lab          # creates container "mesa-lab"
./mesa shell lab        # attaches to it
./mesa stop lab         # stops the container (data is kept)
./mesa rm lab           # removes the container, keeps data
```

## Commands

| Command | Usage | Description |
| --- | --- | --- |
| `build` | `mesa build [name] [flags]` | Build an image: the base `Dockerfile` (tagged `localhost/mesa:latest` and `localhost/mesa:base`; `mesa build` and `mesa build base` are equivalent), or `images/<name>/Dockerfile` as `localhost/mesa:<name>`; `--no-cache` rebuilds without the layer cache |
| `new` | `mesa new [name] [flags]` | Create a fresh environment (refuses if it already exists) |
| `shell` | `mesa shell [name] [flags]` | Attach to the environment (starts or recreates the container if needed) |
| `stop` | `mesa stop [name]` | Stop the environment's container (environment and data are kept) |
| `gui` | `mesa gui [name] <cmd...>` | Launch a graphical app inside it |
| `rm` | `mesa rm [name] [-a] [-f]` | Remove the container, keep data (`-a`/`--all`: also destroy all data; `-f`/`--force`: skip confirmation) |
| `logs` | `mesa logs [name]` | Show the container logs |
| `ls` | `mesa ls` | List environments, their status, image, and socket set |
| `config` | `mesa config [key] [value]` | Show settings, or set one (keys: `default`, `image`, `sockets`) |

Running `mesa` with no arguments prints the help.

An environment exists as long as its data workspace exists
(`~/.local/share/mesa/<name>/workspace`). Containers are disposable:

- `mesa shell` attaches and never needs to be told twice — a stopped container
  is started automatically, and a missing container is recreated from the
  environment's image, mounting the existing data. You are only asked for
  confirmation when the environment itself does not exist yet (`y` runs the
  equivalent of `mesa new <name>` and then attaches).
- `mesa stop` leaves the container in a stopped state, so anything installed
  inside the container outside `/workspace` (system packages, conda
  environments, home-directory changes) survives and is back when you attach
  again. The exception is `/tmp` in built-in images: it is a tmpfs recreated
  on every container start.
- `mesa rm <name>` removes the container and keeps all data — the next
  `mesa shell <name>` recreates a pristine container from the environment's
  image and mounts the existing data. State inside the container itself is
  lost, including home-directory changes; image-baked home content (dotfiles,
  micromamba) comes back with the fresh container. It asks for confirmation
  unless `-f`/`--force` is given.
- `mesa rm -a <name>` (`--all`) is the only command that removes the
  environment. It asks for confirmation and then deletes the container and all
  data under `~/.local/share/mesa/<name>/`; `-f`/`--force` skips the prompt.
- `mesa ls` lists every environment with its status: `running`, `stopped`,
  or `data only` (no container at the moment), plus the image and socket set
  it was created with.

Containers are created with Podman's `--init`, which supplies Catatonit as PID 1
to forward signals and reap children. Without it, `sleep infinity` runs as PID 1
and ignores SIGTERM, making `podman stop` wait ten seconds before using SIGKILL.
Containers created before this change must be recreated once to get the init
process; this does **not** require an image rebuild and `mesa rm <name>` keeps
the environment's persistent data.

If no name is given, the configured default is used (`mesa config default <name>`,
stored under `~/.config/mesa/config`); it falls back to `default` when unset.

### Rebuilding all images and containers

```sh
./rebuild-all          # show the plan and ask for confirmation
./rebuild-all --yes    # skip the confirmation prompt
```

The script builds the base image and every variant under `images/` in local
dependency order. All `FROM` stages are inspected, including `--platform` forms.
Dynamic image references or continued `FROM` lines, escape directives,
unsupported `FROM` options, and invalid or reserved variant names (`base` and
`latest`) are rejected before anything is built. It then recreates every running
or stopped container without attaching an interactive shell. Each container
keeps its **recorded** image, socket flags, and running/stopped status, which is
verified after replacement. Custom images are not rebuilt, but containers using
them are recreated from their recorded image reference. Manual Podman
customizations not recorded by Mesa are not reconstructed.

Confirmation is required even when no containers are eligible; `--yes` skips
it. Persistent host data is kept, but container-layer changes are lost and
running containers are interrupted. Entries with missing image or socket
metadata are skipped rather than assigned current defaults. A build failure
prevents all recreation; individual recreation failures are reported after the
remaining containers have been attempted. Skipped entries or failures produce
a nonzero exit status.

Replacement is **not transactional**: Podman may remove the old container before
a failed replacement, and a stop failure can leave the replacement running.
The script reports these failures and whether the current container is running,
stopped, or missing when that can be determined; persistent host directories
are not deleted.

### Running GUI apps

```sh
./mesa gui default code --no-sandbox
```

This execs into the container with your host's `DISPLAY`/`WAYLAND_DISPLAY`
forwarded, so the app appears on your desktop.

### Host session sockets

Every container gets a private, writable runtime dir (a tmpfs mounted at
`/run/user/<uid>` inside the container, owned by the container user), so tools
like `tmux` work out of the box. Host session sockets are **not** shared by default — each one is
only bind-mounted ("grafted") into the container when you ask for it, on
`mesa new` and `mesa shell`:

| Flag | Grafted into the container | What it enables |
| --- | --- | --- |
| `--gui` | Wayland socket, X11 directory (linked at `/tmp/.X11-unix`), `/dev/dri` (GPU) | Graphical apps, hardware-accelerated rendering |
| `--audio` | `pipewire-0`, `pulse/native` | Host audio |
| `--bus` | session D-Bus (`bus`) | Portals, notifications — and everything else on your session bus |
| `--ssh-agent` | `ssh` | Host SSH agent (your host keys become usable from inside) |

Built-in images also mount a fresh tmpfs at `/tmp` on every container start.
To avoid depending on nested mount order, the host X11 directory is bind-mounted
at `/home/researcher/.mesa/x11`, outside every tmpfs. The image entrypoint then
creates `/tmp/.X11-unix` as a symlink to that directory after all mounts are
established, preserving the standard X11 path. Custom images retain the previous
direct-bind behavior and do not get the `/tmp` tmpfs.

This arrangement requires rebuilding the base image and every variant, then
recreating existing containers; older built-in images do not contain the
entrypoint.

Each flag has a `--no-...` negation for switching a set on recreate, e.g.
`--no-gui --audio`. New environments use the configured default set
(`mesa config sockets <list>`, initially `gui`; `none` for none), and —
like the image — every environment remembers its socket set in its `env`
metadata, so recreated containers keep it. `mesa shell` applies new flags
only when it has to create a container; an existing container keeps what it
was created with (the command prints a hint). `mesa gui` refuses with a
clear error if the environment was created without `--gui`.

Security notes:

- The default `gui` set exposes your screens (screen capture) and GPU to
  the container — inherent to running GUI apps.
- `--bus` is the broadest grant: the session bus fronts most of your user
  session, including the Secret Service, the user systemd instance, and
  every other session app. Prefer running without it when you can.
- `--ssh-agent` reverses mesa's earlier "never forward the host agent"
  stance: it is opt-in only, and anything inside the container can then
  sign with your host SSH keys.
- The keyring and user systemd instance are never exposed.

Caveat: bind-mounted sockets are pinned to the socket that existed when
the container was created. If the host daemon restarts and recreates its
socket (Wayland compositor, PipeWire, D-Bus), the container keeps the
stale one and connections fail. Fix it by recreating the container — the
data survives:

```sh
./mesa rm <name> && ./mesa shell <name>
```

## Data layout

Environment data lives under `~/.local/share/mesa/` (respects `XDG_DATA_HOME`):

```
~/.local/share/mesa/<name>/workspace   # mounted at /workspace in the container
~/.local/share/mesa/<name>/vibe        # mounted at /home/researcher/.vibe in the container
~/.local/share/mesa/<name>/fish        # mounted at /home/researcher/.local/share/fish in the container
~/.local/share/mesa/<name>/java-prefs  # mounted at /home/researcher/.java/.userPrefs in the container
~/.local/share/mesa/<name>/env         # environment metadata (its image, socket set)
```

Settings live in `~/.config/mesa/config` (respects `XDG_CONFIG_HOME`).

This data is the environment. It survives stopped, destroyed, or recreated
containers, and only `mesa rm -a <name>` deletes it. The container's home
directory is not mounted: it lives in the container layer, so image-baked
content (dotfiles, micromamba) is always present, and only `/workspace` data
survives container removal — with three exceptions, bind-mounted from
alongside the workspace so they too survive recreation: the Vibe agent's
home (`~/.vibe` — config, session history, API key), the fish shell
history (`~/.local/share/fish`), and Burp Suite's license
(`~/.java/.userPrefs` — the Java preferences). The list of persistent mounts lives in the
`PERSISTENT_MOUNTS` table in the `mesa` script; only add directories that
hold runtime-created state alone — a mount over a directory containing
image-baked content (dotfiles symlinks, tool installs) shadows it and
breaks the image.

## AI agent instructions

For built-in images, creating or recreating a container renders
`agent-instructions/common.md` and the appropriate inherited image layers into
a managed block in `~/.local/share/mesa/<name>/vibe/AGENTS.md`. That file is
mounted at `~/.vibe/AGENTS.md`, which Vibe loads as user-level instructions
under its default user/project context configuration. The generated
instructions identify the current image and describe its image-baked packages,
environment, rootless install options, and the persistent storage paths above.
Other AGENTS-compatible agents can reuse the same file, although automatic
loading from this location is Vibe-specific.

Mesa also merges an optional existing user-instruction file from the **host**:
`$VIBE_HOME/AGENTS.md` when `VIBE_HOME` is set, otherwise `~/.vibe/AGENTS.md`.
Set `MESA_EXTERNAL_AGENTS_FILE` to read a different host-side file, such as one
in a dotfiles checkout. Symlinks to separate regular files are followed and a
missing file is ignored. The source is never modified. If the source and
destination resolve to the same file, including through a hardlink, the update
is rejected. This is a host path, not a path inside the image's dotfiles clone.

External text is placed before Mesa's text inside the same managed block. It is
therefore refreshed or removed with its source instead of being duplicated on
each recreation. Any old Mesa managed block in the external file is omitted to
prevent nested markers. Other user content in the destination outside the
block is preserved byte-for-byte.

Only the block between `<!-- mesa:instructions:start -->` and
`<!-- mesa:instructions:end -->` is refreshed. Malformed, duplicate, or reversed
markers in either the external file or the destination leave the destination
untouched with a warning. Validation also applies after normalization so
whitespace cleanup cannot expose nested markers. Unrecognized images receive a
generic notice rather than stale built-in package claims. Instruction selection
uses the exact `localhost/mesa` tags as a naming convention, so custom images
should use distinct tags.

If Mesa's own sources are unavailable, an unmarked user file is left
untouched, while an existing managed block is replaced with an "unavailable"
notice instead of carrying stale instructions into another image. Instruction
update problems emit a warning and do not themselves prevent container
creation; normal workspace and mount setup errors still apply.

Recreate an environment's container to refresh its instructions after changing
either the Mesa sources or the external file; stopping and starting the same
container does not regenerate the file. Instruction changes do not require an
image rebuild. Vibe's normal precedence still applies, so project-level
`AGENTS.md` files closer to the working directory can override the combined
user-level instructions. Update the Mesa source files whenever the
corresponding image packages change, and rebuild the image and its descendants
so the tag's actual contents and instructions stay in sync.

## Images

The base image is built from the `Dockerfile` in the repository root and
tagged both `localhost/mesa:latest` and `localhost/mesa:base` — it is
deliberately minimal: shell, editor, terminal, Python, and your dotfiles.
Build it with either name (they are equivalent):

```sh
./mesa build          # or: ./mesa build base
```

Variants live one per directory under `images/`. Each variant's
`Dockerfile` builds on another mesa image via `FROM` — `dev` on the base,
`security` and `ide` on `dev` — so the toolsets stack:

| Variant | Builds on | Adds |
| --- | --- | --- |
| `dev` | base | `base-devel`, `gdb`, Node.js, `npm`/`npx`, `github-cli`, `glab`, micromamba (`m`) |
| `security` | `dev` | `nmap`, `tcpdump`, `wireshark-cli`, `metasploit`, `sqlmap`, `hydra`, `john`, `radare2`, `binwalk`, `whois`, `socat`, `mitmproxy`, `proxychains-ng`, Burp Suite Professional |
| `ide` | `dev` | VS Code (`code`), `jdk-openjdk`, Playwright with Chromium |

Notes on the variants' extra tooling:

- **Node.js / npm** (`dev`, inherited by `ide` and `security`): Arch's `npm`
  package pulls in `nodejs` and `node-gyp` and provides both `npm` and `npx`.
  `NPM_CONFIG_PREFIX` points to `/home/researcher/.local`, whose `bin`
  directory is already on `PATH`, so `npm install -g <package>` works as the
  unprivileged user. Global packages installed at runtime live in the
  container home and are lost when the container is recreated; project-local
  `node_modules` under `/workspace` persists. The standard native-module
  build path is covered by `base-devel` and the base image's Python, although
  individual modules can still need project-specific system libraries.
- **Burp Suite Professional** (`security`): PortSwigger ships a single
  installer for Community and Professional; the image installs it
  unattended as the normal user into `~/.local/share/burpsuite`, with a
  `burpsuite` symlink in `~/.local/bin` (on PATH). `mesa build security`
  resolves the newest stable release from PortSwigger's releases feed at
  build time (Early Adopter builds are skipped) and passes it as the
  `BURP_VERSION` build arg — the Dockerfile's default for it is only the
  fallback for offline builds. The edition activates with your license at
  first launch, so a Pro license is required for Pro features. The
  install4j installer initializes its font manager even unattended, hence
  the `freetype2` and `fontconfig` packages alongside the tools;
  `ttf-dejavu` provides the actual fonts — without any font installed,
  Burp dies at startup with "Fontconfig head is null". Burp's built-in
  browser (a bundled Chromium) additionally needs the GTK/NSS runtime at
  launch, hence the `nss`, `gtk3`, `alsa-lib`, and `mesa` packages.
- **Playwright** (`ide`): installed with its Chromium and headless-shell
  browsers under `~/.cache/ms-playwright` (container layer). Launch VS
  Code as `mesa gui <name> code --no-sandbox`. The image ships
  `ttf-dejavu` — Electron, Chromium, and JVM GUIs render nothing usable
  without at least one font installed.

`mesa build base` (or bare `mesa build`) builds the base image, tagging it
both `localhost/mesa:latest` and `localhost/mesa:base`; `mesa build <name>`
builds `images/<name>/Dockerfile` and tags it `localhost/mesa:<name>`; any
missing parent image in the chain is built first, automatically:

```sh
./mesa build security     # builds base, then dev, then security if needed
```

Add your own variant by creating `images/<name>/Dockerfile` — start it
with `FROM localhost/mesa:<image>` (the base, `dev`, or another variant),
install packages, and end with `USER researcher` and a `sleep infinity`
CMD. Rebuild a variant after changing any image below it in the chain;
pass `--no-cache` to any `mesa build` to ignore the layer cache (an
already-built parent image is still reused).

### Choosing an image

- `mesa new <name> -i <image>` creates an environment from a specific image
  (`--image` also works). The value is a tag under `localhost/mesa` (e.g.
  `light`) or a full image reference (e.g. `docker.io/library/archlinux`).
- `mesa config image <image>` sets the default image used when no `-i` flag
  is given (initially `localhost/mesa:latest`; `base` names the same image).
- Every environment remembers its image in `~/.local/share/mesa/<name>/env`.
  Deleting and recreating the container — or the whole environment's
  container via `mesa rm <name>` followed by `mesa shell <name>` — uses the
  same image again, even if the configured default changed in between.
  `-i` on `mesa shell` only takes effect when a container has to be created;
  an existing container keeps the image it was created from (remove it first
  to switch).
- `mesa ls` shows the image of each environment.

Environments created before this file existed have no recorded image; they
use the configured default and record it on their next container creation.

## Tests

Run the regression tests (no container runtime required):

```sh
python -m unittest discover -s tests -v
```

These tests mock Podman argument generation. Actual init/SIGTERM shutdown,
tmpfs stop/start behavior, and X11 socket access still require an integration
test on a Podman host.

## License

[MIT](LICENSE) — Copyright (c) 2026 Volodia Laniel
