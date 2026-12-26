## Dev image (`dev`)

This layer inherits everything in the base image and adds:

- **Build and debug tools:** `base-devel` (including `gcc`, `g++`, `make`, `autoconf`, `automake`, `pkgconf`, and `patch`) and `gdb`.
- **JavaScript:** Node.js (`node`), `npm`, `npx`, and `node-gyp`. The global npm prefix is `/home/researcher/.local`, and its `bin` directory is on `PATH`, so `npm install -g <package>` works without root. Global packages installed at runtime are not persistent across container recreation; project-local `node_modules` under `/workspace` are persistent.
- **Forge CLIs:** `gh` from `github-cli` and `glab` from `glab`.
- **Mamba:** `micromamba` and `m` (a symlink to `micromamba`) are installed in `/home/researcher/bin`, which is on `PATH`. The `conda` command is **not** installed. Use `m` or `micromamba` directly; for example, `m create -p /workspace/my-env python` creates an environment in persistent workspace storage. Environments created elsewhere in the home directory are lost on container recreation.
