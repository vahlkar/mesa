## IDE image (`ide`)

This layer inherits everything in the base and dev images and adds:

- **VS Code:** the `code` command (the open-source VS Code build).
- **Java:** `jdk-openjdk`, providing `java`, `javac`, and the rest of the JDK.
- **Browser testing:** Playwright for Python, with the `playwright` command and its Chromium and Chromium headless-shell browsers. The image-baked browsers are under `~/.cache/ms-playwright`; browsers installed later at runtime are not persistent across container recreation.
- **GUI runtime:** `nss`, `gtk3`, `alsa-lib`, `mesa`, and `ttf-dejavu` for VS Code, Chromium, and JVM graphical applications. A graphical session still requires the host GUI integration to have been enabled when the container was created.
