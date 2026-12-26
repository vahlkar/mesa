#!/bin/sh
set -eu

socket_dir=${MESA_X11_SOCKET_DIR:-}
if [ -n "$socket_dir" ]; then
    # The override allows testing without touching the host's /tmp.
    link=${MESA_X11_LINK:-/tmp/.X11-unix}
    if [ -L "$link" ]; then
        if [ "$(readlink "$link")" != "$socket_dir" ]; then
            echo "mesa: $link points to an unexpected target" >&2
            exit 1
        fi
    elif [ -e "$link" ]; then
        echo "mesa: $link already exists and is not a symlink" >&2
        exit 1
    else
        ln -s "$socket_dir" "$link"
    fi
fi

exec "$@"
