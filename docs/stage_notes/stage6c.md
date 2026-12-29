# Stage 6c notes: network mode with encryption

Version 0.7.0 · Dec 24, 2026 · database version 0005 (unchanged). Completes stage 6.

## How it works

- **The computer with the data** — Company > **Network Sharing…** (administrators):
  turning it on asks for that computer's administrator password (pkexec), then
  `publisher-pro-server network on`:
  - makes a self-signed certificate (`/etc/publisher-pro/tls/`, ECDSA P-256,
    10 years, names: host name, host.local, localhost and the computer's IP
    addresses), kept if sharing is turned off and on again so other computers
    stay trusted;
  - sets `[network] enabled = true` in server.conf (comments kept);
  - opens port 8766/tcp if the ufw firewall is active;
  - restarts the service.
  The service then listens on **two ports**: plain HTTP on 127.0.0.1:8765 for this
  computer (unchanged) and **HTTPS on 0.0.0.0:8766** for other computers.
  The screen shows the address, port and the certificate's **fingerprint**.
- **Other computers** — install the same .deb; at the login screen (or on the
  first-run setup's welcome page) choose **Connect to another computer…**, enter
  the name or address, check that the fingerprint matches, and connect.
  The app then trusts **only that exact certificate** (pinning:
  `shared/tls.py`); a different certificate is refused with a clear message.
  "Use this computer instead" switches back. The choice is remembered.
- Everything else (companies, roles, audit log) works the same across the
  network. Forgot password? only works on the computer with the data; other
  computers are told to ask an administrator (Company > Users).
- Turning sharing off closes the firewall port and stops the network port.
  Uninstalling closes the port and deletes the certificate with the rest.
- Offices in different places: use a VPN (`docs/vpn_setup.md`), not an open port.

## Install modes

There is one .deb for both roles. A computer that only connects to another one
still installs PostgreSQL and the service, which sit unused; its user picks
"connects to another computer" on the first-run screen.

## Tests

89 automated tests, including certificate contents, fingerprints, pinned
connections (right certificate accepted; wrong or unpinned refused), the
network on/off command, config edits that keep comments, the status API, and
the Connect and Network Sharing screens against a real HTTPS server.
