# Long-running processes

<!-- AI Added: initial operational inventory requested by Trillium. -->

This document records processes that are expected to stay alive across ordinary
shell sessions and reboots, who owns them, and where their launch configuration
lives.

## Active inventory

### Firebot

- Owner: OBS/Firebot operating surface.
- Process: `/Applications/Firebot.app/Contents/MacOS/Firebot`.
- Dependency: listens on `127.0.0.1:7472`.
- Health check: `lsof -nP -iTCP:7472` and the Firebot application UI.

### Firebot to displayd chat bridge

- Owner: this OBS repository.
- Durable source: `scripts/firebot_chat.py`.
- Launch mechanism: `~/Library/LaunchAgents/com.displayd.firebot-chat-bridge.plist`.
- Dependency: Firebot at `127.0.0.1:7472`.
- Destination: displayd on lnx-server at `http://100.81.88.113:8980`.
- Health check: `ps` for `scripts/firebot_chat.py` and `lsof -nP -iTCP:7472`.
- The bridge must not run from a Firstmate task worktree. The LaunchAgent
  migration to this repository is pending resolution of a launchd
  `Reentrancy avoided` condition.

### displayd on lnx-server

- Owner: displayd project.
- Launch mechanism: `displayd.service` under systemd.
- Process: `/usr/bin/python3 /home/trillium/displayd/displayd.py`.
- Health check: `curl http://127.0.0.1:8181/healthz` on lnx-server.
- Deployment target: `/home/trillium/displayd`.

### Coder control plane on lnx-server

- Owner: Coder operations.
- Launch mechanism: Docker container named `coder`.
- Process: `/opt/coder server`.
- Health check: `curl http://127.0.0.1:7080/api/v2/users/first` and the
  Coder web login page.
- The database must be moved to a durable Docker volume before rebuilding the
  container; the current embedded database is inside the container layer.

## Disabled and not expected to run

These were deliberately disabled and must not be reintroduced by setup scripts:

- Screenpipe: `com.trillium.screenpipe` and
  `com.trillium.screenpipe-audio-sync`.
- Gas City: `com.gascity.supervisor` and its `psoak` agent.
- PAI Pulse: `com.pai.pulse`.

Their preserved launch files are under
`~/Library/LaunchAgents.disabled/` on the operator Mac.

## Changes to this inventory

When adding a long-running process, record its owner, durable source path,
launch mechanism, dependencies, health check, and shutdown procedure here.
When disabling one, record the disabled launch label and preserve its launch
configuration outside the active launch directory.
