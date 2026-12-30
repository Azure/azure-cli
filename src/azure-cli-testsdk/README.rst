Azure CLI Test Modules
======================

Scenario environment
++++++++++++++++++++

``ReplayableTest`` restores environment variables in place during teardown.
This keeps ``os.environ`` references captured by other tests, including
``@patch.dict(os.environ, ...)`` decorators, valid across scenarios.
With ``random_config_dir=True``, ``ScenarioTest`` also restores the caller's
``AZURE_CONFIG_DIR`` before removing the temporary directory, even if the
base teardown fails.

Playback polling
++++++++++++++++

Playback skips ARM service polling delays. The CLI's foreground completion-check
loop instead waits briefly (1 ms requested per iteration) using a threading event,
so background pollers can progress without a CPU-intensive busy loop. This wait
is independent of the playback patch that disables ``time.sleep``. Both delay
patches are restored during test cleanup; live execution is unchanged.
