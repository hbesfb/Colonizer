# Test Images

Reference camera photos used for calibration and image-processing development.

Images in this directory were captured either at full sensor resolution (`3040 × 4032` W×H after rotation) or using the calibrated sensor crop (`3040 × 3040`) centered on the imaging circle (the inner circle of the ring LEDs). Illumination is provided either by the **ring LEDs** at the imaging plane or the **top lights** illuminating from above. Most folders vary the exposure duration (`<exposure_us>.jpeg`) using the existing calibrated gain and white-balance settings, while `gain_diffuser/` holds exposure fixed at `25000` µs and varies the manual camera white-balance colour gains (`<wb_red>_<wb_blue>.jpeg`).

## File Naming Convention

Exposure-sweep folders name each image by its exposure duration in microseconds (`<exposure_us>.jpeg`):

- `12500.jpeg` — 12.5 ms
- `25000.jpeg` — 25 ms
- `50000.jpeg` — 50 ms
- `100000.jpeg` — 100 ms
- `200000.jpeg` — 200 ms

The `gain_diffuser/` folder captures a fixed `25000` µs exposure and names each file `<wb_red>_<wb_blue>.jpeg` after the `[wb_red, wb_blue]` colour gains passed to the camera.

## Folders

| Folder | Resolution (W×H) | Illumination | Subject / Description | Exposures (µs) / Gains |
| --- | --- | --- | --- | --- |
| `uncropped_ring/` | `3040 × 4032` | Ring LEDs | Full sensor capture of the empty dark stage without diffuser (individual LED hotspots visible along the ring perimeter). | `12500`, `25000`, `50000`, `100000`, `200000` |
| `uncropped_ring_diffuser/` | `3040 × 4032` | Ring LEDs | Full sensor capture of the empty dark stage with the diffuser ring installed (smooth, evenly lit inner ring). | `12500`, `25000`, `50000`, `100000`, `200000` |
| `gain_diffuser/` | `3040 × 3040` | Ring LEDs | Calibrated sensor crop of the empty stage with the diffuser ring at fixed `25000` µs exposure across manual `[wb_red, wb_blue]` colour gains (`<wb_red>_<wb_blue>.jpeg`). | `25000` µs; gains `1.0_1.0`, `2.0_1.0`, `2.5_1.0`, `2.5_1.5`, `2.5_2.0`, `2.5_2.5`, `3.0_2.5`, `3.0_3.0` |
| `cropped_top/` | `3040 × 3040` | Top lights | Calibrated sensor crop centered on the imaging circle, containing a tilted white square target card on the dark stage. | `12500`, `25000`, `50000`, `100000`, `200000` |
| `uncropped_settleplate/` | `3040 × 3040` | Ring LEDs | Calibrated sensor crop centered on the imaging circle (before software auto-cropping), showing a circular agar settleplate inside the diffused ring. | `25000`, `50000`, `100000`, `200000` |
| `cropped_settleplate/` | `2596 × 2596` | Ring LEDs | Ring-LED settleplate capture after circular masking and auto-cropping tightly around the plate. | `25000`, `50000`, `100000`, `200000` |
