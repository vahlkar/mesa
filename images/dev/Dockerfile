# syntax=docker
# mesa 'dev' image: build/debug toolchain, Node.js, and micromamba on top of
# the base image. 'mesa build dev' builds any missing parent image (the base)
# first.
FROM localhost/mesa:latest

USER root
RUN pacman -Syu --noconfirm && pacman -S --noconfirm --needed \
        base-devel gdb npm github-cli glab && \
    pacman -Scc --noconfirm          # clean cache -> small image

# micromamba (aliased to m), installed as the researcher user
USER researcher
# Make micromamba and m visible to every exec, not only login shells.
ENV PATH="/home/researcher/bin:${PATH}"
# Keep global npm installs rootless; the base image already has ~/.local/bin
# on PATH. Arch's npm package pulls in nodejs and node-gyp and provides npx.
ENV NPM_CONFIG_PREFIX=/home/researcher/.local
WORKDIR /workspace
RUN curl -Ls "https://micro.mamba.pm/api/micromamba/$(uname)-$(uname -m)/latest" | tar -xvj -C "$HOME" bin/micromamba && ln -s "$HOME/bin/micromamba" "$HOME/bin/m"

CMD ["/usr/bin/sleep", "infinity"]
