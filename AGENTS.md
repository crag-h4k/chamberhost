# chamberhost

Keep the root `chamberhost` launcher executable and independent of the caller's
directory. Python and the web helper live in `src/`. `compose.yaml` extends
`envs/*.yaml`; setup turns that model into a private project. Keep the Docker
build context limited to the Dockerfile and the three `runtime/` scripts.

* Run `scripts/check.sh` for prek, Compose validation, JS syntax and unit tests.
  See `docs/operations.md` for prerequisites. Prek checks tracked files only.
* Exercise setup, state and runtime changes in disposable projects with
  `python3 -B tests/smoke.py --household`. Do not use a live installation or
  submit prompts. Verify shared sessions, persistence and household isolation.
* Keep defaults nonsecret. Never commit or print a private `secrets.json`, local
  overrides, resolved credentials, workspaces, snapshots or installation state.
  Inspect topology with `docker compose --profile '*' config --no-interpolate --no-env-resolution`.
* Preserve loopback publishing, per-user mounts and networks, and opt-in SSH.
  Keep raw Compose, plain setup and Gum consistent. Document changed paths or
  version checks in `docs/` and keep upstream notices current.
