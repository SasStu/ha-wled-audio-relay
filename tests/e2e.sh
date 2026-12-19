#!/usr/bin/env bash
# Runs the built image like the Supervisor does and sends packets like Music Assistant does.
set -euo pipefail

image="${1:?usage: e2e.sh <image>}"
data="$(mktemp -d)"
echo '{"devices": [{"host": "127.0.0.2"}, {"host": "127.0.0.3", "port": 11989}], "log_level": "info"}' \
  > "$data/options.json"

container="$(docker run -d --init --network host -v "$data:/data:ro" "$image")"
trap 'docker logs "$container"; docker rm -f "$container" > /dev/null' EXIT
sleep 2

python3 - <<'PY'
import socket

receivers = {}
for address, port in (("127.0.0.2", 11988), ("127.0.0.3", 11989)):
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.bind((address, port))
    sock.settimeout(5)
    receivers[port] = sock

for port, receiver in receivers.items():
    packet = b"00002\x00" + port.to_bytes(2, "little") + bytes(36)
    # No interface is set, so the kernel picks it by route, as it does for Music Assistant.
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sender:
        sender.connect(("239.0.0.1", port))
        sender.send(packet)
    assert receiver.recv(100) == packet
    receiver.settimeout(0.5)
    try:
        receiver.recv(100)
    except TimeoutError:
        print(f"port {port}: packet relayed once, unchanged")
    else:
        raise SystemExit(f"port {port}: packet was relayed more than once")
PY

docker stop --time 10 "$container" > /dev/null
code="$(docker inspect -f '{{.State.ExitCode}}' "$container")"
[ "$code" = 0 ] || { echo "container did not stop cleanly (exit code $code)"; exit 1; }
echo "container stopped cleanly"
