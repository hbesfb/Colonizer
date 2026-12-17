# Upstream divergences

## Sync: upstream master -> feature/sync-upstream-dec2026

### Commit 6a7c8d4
fix: k8s compatibility for settings save (observer guard + ephemeral warning)

Status:
Adapted (kept upstream feature, adjusted for k8s deployment)

Files changed:

- settings.py
- webdaemon/routes/admin.py

Reason:

Upstream's new settings.save() assumes the Pi deployment:

- It calls the watchdog observer unconditionally, but in k8s the
  observer is None (watchdog is disabled), so every save would crash
  with AttributeError. Fixed with "if self._observer:" guards.
- The new /admin/barcodes/save route writes the config file to disk.
  In k8s that is the container's ephemeral filesystem, so saved
  changes are lost on restart. The response now flags
  "ephemeral": true with a notice directing admins to update
  config/kubernetes.json in git and redeploy instead.

Accepted upstream changes:

- settings.save() with dated backup support (config/backup/)
- barcode regex editor save route

### Commit 3cfd4f2
fix: create _reloader timer in settings.py so saving settings doesn't crash

Status:
Adapted (bug fix required by upstream code, found by upstream tests)

Files changed:

- settings.py

Reason:

Upstream's new save() and on_modified() use a timer called
_reloader, which upstream initializes in Settings.__init__. The
fork's k8s-adapted __init__ never got that line, so the first
settings.save() (barcode editor or calibration wizard) would crash
with AttributeError on every deployment, including the Pi. One line
added: self._reloader = None.

### Commit 8554af3
feat: show ephemeral-save warning on calibration save in k8s

Status:
Adapted (fork-only addition to upstream code, k8s-only behavior)

Files changed:

- webdaemon/routes/calibrate.py
- webdaemon/static/js/calibrate.js

Reason:

Upstream's new calibration wizard saves camera settings via
/calibrate/save. In k8s that writes to the container's ephemeral
filesystem, so calibrations are lost on pod restart. The save
response now includes "ephemeral": true with a notice (only when
SETTLEPLATE_CONFIG=kubernetes), and the wizard UI displays it after
a successful save. Same pattern as the barcode regex save warning
added in 6a7c8d4. On the Pi deployment nothing changes.

Note: the upstream test suite (tests/) was accepted unmodified, but
running it requires a local config/testing.json fixture that is
gitignored upstream and not in the repository. It must be created
manually (a copy of config/kubernetes.json plus "crop_auto": "none"
in camera.settleplate works).

## Sync: upstream master -> feature/symc-upstream-pi-changes

### Commit b3d4b9e
small fixes and updates

Status:
Partially rejected

Files retained from local fork:

- webdaemon/templates/scan.html
- webdaemon/static/js/scan.js
- webdaemon/templates/settleplate.html
- webdaemon/templates/imageoverlay.html

Reason:

The local implementation contains deployment-specific behavior:

- TensorFlow-based colony detection support is retained.
- Image zoom synchronization is retained.
- Defensive image placeholder handling is retained.
- Existing scan workflow improvements are retained.

Accepted upstream changes:

- camera and illumination updates
- hwlog.py rename
- exposure/gain handling improvements
- cleanup session removal (Redis-based handling)