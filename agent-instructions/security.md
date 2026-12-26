## Security image (`security`)

This layer inherits everything in the base and dev images and adds:

- **Network and offensive tooling:** `nmap`, `tcpdump`, `wireshark-cli` (including `tshark`), `metasploit` (`msfconsole`), `sqlmap`, `hydra`, `john`, `whois`, `socat`, `mitmproxy`, and `proxychains-ng` (`proxychains` and `proxychains4`).
- **Reverse engineering and file analysis:** `radare2` (including `r2`) and `binwalk`.
- **Burp Suite:** the `burpsuite` command is symlinked into `~/.local/bin`. The installer provides Community and Professional editions; Pro features require a license. Java preferences containing the license are in the persistent `~/.java/.userPrefs` mount.
- **Runtime libraries:** `freetype2`, `fontconfig`, `ttf-dejavu`, `nss`, `gtk3`, `alsa-lib`, and `mesa`, including the runtime needed by Burp Suite and its built-in browser.
