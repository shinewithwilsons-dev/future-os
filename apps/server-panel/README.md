# Future OS Server

Server edition pieces made in the cloud. The PC session builds the edition itself, using a server profile of the master kit with no desktop.

- `cockpit/future-os/`: the "Future OS" page in the web control panel at https://SERVER:9090. It shows:
  - Future Shield status: real-time scanning, clamd, definitions age, firewall and the vault
  - Updates
  - Snapshots
  - System info

  It has three actions: Scan now, Take a snapshot, and Install updates (which takes a pre/post snapshot). Each action asks Cockpit for admin rights. It reads with plain commands and writes text with textContent only.
- `overlay/config/`: drop it into the server profile.
  - `package-lists/future-server.list.chroot`: Cockpit, SSH, snapper, ClamAV, ufw and unattended-upgrades.
  - `hooks/normal/1700-future-server-panel.hook.chroot` sets up:
    - Cockpit and SSH turned on
    - a first-boot firewall that allows only 22 and 9090
    - automatic security updates
    - on-access scanning of /home, /srv, /var/www and /tmp
    - the vault
- Test: `node tests/test_cockpit.js` renders the page in Chromium with a fake cockpit.js and checks every field and action.
