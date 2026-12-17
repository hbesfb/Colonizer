These tests were written for the setup where we have Pi only (ie server and client all run locally on Pi; no k8s vars, no DB env vars). The dev container is configured for k8s development, so we unset the env vars to make the tests work using `env -u`

Run the tests as: 

```
env -u SETTLEPLATE_CONFIG -u DB_TYPE -u DB_DRIVER -u DB_NAME -u DB_HOST -u DB_PORT -u DB_USER -u DB_PASSWORD .venv/bin/python -m pytest tests/
```