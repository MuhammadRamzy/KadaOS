# Post-install completion

Run these steps after `bash scripts/bootstrap.sh` exits. Do not run another package
manager while bootstrap is still active.

1. Check the final phase and failures in `setup.log`, then run
   `bash scripts/postflight.sh`. Read `docs/HEALTH_REPORT.md` and
   `docs/INSTALL_MANIFEST.md`; a listed command does not prove its service works.
2. Log out and back in so libvirt group membership applies. Verify
   `sudo docker compose version`, `podman run --rm hello-world`, `nvidia-smi`, and
   `gh auth status`. You are not in the docker group on purpose: it equals root.
   Authenticate GitHub with `gh auth login` if needed.
3. Plug in the external HDD and record its UUID as described in `BACKUP_RECOVERY.md`.
4. Store `~/.config/restic/password` in the password manager and verify the
   saved copy. Create `~/.config/restic/password-backed-up` only then. Once
   the HDD is mounted, compare installed helpers in `~/Scripts` with
   `config/backup/` and review any `.setup-new` copy. Run
   `~/Scripts/backup.sh`, then `~/Scripts/verify-backups.sh` and
   inspect a restored representative file. Confirm the snapshot includes
   `~/KadaOS` before relying on it as the rebuild source.
5. Test a small project build and a ROS workspace build. Try a Hyprland login
   session and verify the GNOME extensions after logging back into GNOME.

Optional phase 7 tools and Hyprland should be chosen based on actual projects;
they are not prerequisites for the core workstation.
