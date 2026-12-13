# IRM-001 — managed local reasoning

Spacecraft reasoning resolves the existing Model Hub default. With llama.cpp preferred, a local GGUF is matched against the configured loopback server by canonical absolute model path. If the port is free, Studio starts the discovered llama-server with 8192 context, 99 GPU layers and one slot, waits for readiness, and stops only its own child at request completion or normal Studio exit. Existing external servers are never stopped. Logs: application log directory, llama-managed.log.

Linux character dispatch and reasoning share a resource gate; active character jobs block reasoning. This is not a persistent reasoning queue or GPU telemetry-based allocator. External processes and external servers remain outside resource management; stop external inference before heavy generation. Non-Linux managed reasoning is not yet supported. No automatic fallback or download.

Acceptance: cargo test; reuse manually running assigned model; stop it manually and request again to test managed launch and cleanup; verify wrong-model listener refusal, active character job refusal, and no duplicate model registration. Runtime testing pending.
