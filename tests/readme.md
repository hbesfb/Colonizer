These tests were written for the setup where we have Pi only (ie server and client all run locally on Pi; no k8s vars, no DB env vars). The dev container is configured for k8s development, so we unset the env vars to make the tests work using `env -u`

Run the tests as: 

```
env -u SETTLEPLATE_CONFIG -u DB_TYPE -u DB_DRIVER -u DB_NAME -u DB_HOST -u DB_PORT -u DB_USER -u DB_PASSWORD .venv/bin/python -m pytest tests/
```

## Known results (do not be confused by these)

A full run reports `1 failed, 9 passed, 3 errors`. This is expected:

- **`test_flask_wizard_routes` "fails" in a full run but is NOT broken.**
  The test itself passes (it prints "End-to-end Flask wizard routes PASSED");
  only its cleanup crashes, because the file-watcher (watchdog) still holds a
  grip on the temporary config folder that pytest just deleted. It is a race
  between tests, an upstream test-hygiene bug, not an app bug. Production is
  unaffected (the config folder is never deleted there).
  To confirm: run it alone and it passes:

  ```
  env -u SETTLEPLATE_CONFIG -u DB_TYPE -u DB_DRIVER -u DB_NAME -u DB_HOST -u DB_PORT -u DB_USER -u DB_PASSWORD .venv/bin/python -m pytest tests/test_calibration.py::test_flask_wizard_routes
  ```

- **`test_step2_diffuser`, `test_step3_settleplate`, `test_step4_white_paper`
  always ERROR under pytest.** They take arguments (`cam_crop`, `diffuser_cr`,
  `step1_cr`) meant to be passed by hand when walking through the calibration
  wizard steps manually in sequence. They cannot run under plain pytest, by
  design — upstream runs them the same way.

So the rule of thumb: if a full run shows only these 1 failure + 3 errors and
9 passes, the suite is healthy. Re-run the flaky one alone to confirm.