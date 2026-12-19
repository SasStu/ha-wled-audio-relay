FROM ghcr.io/home-assistant/base:3.24

RUN apk add --no-cache python3

COPY relay.py /relay.py

# A single process needs no S6 overlay. The Supervisor's default init handles signals.
ENTRYPOINT ["python3", "-u", "/relay.py"]

LABEL \
    org.opencontainers.image.title="Home Assistant App: WLED Audio Sync Relay" \
    org.opencontainers.image.description="Relays WLED audio sync multicast to WLED devices as unicast" \
    org.opencontainers.image.source="https://github.com/SasStu/ha-wled-audio-relay" \
    org.opencontainers.image.licenses="MIT"
