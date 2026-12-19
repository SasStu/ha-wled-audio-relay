# WLED Audio Sync Relay for Home Assistant

A Home Assistant app (formerly "add-on") that makes WLED devices in another subnet or VLAN react
to music from the Music Assistant "WLED Audio Sync" plugin.

```text
Music Assistant --multicast 239.0.0.1--> relay on Home Assistant --unicast--> WLED devices
```

The plugin sends multicast, which routers normally do not pass between subnets. The relay
receives it on the Home Assistant host and sends every packet unchanged to each configured device.

## Features

- Any number of WLED devices and Music Assistant zones
- Log messages that show whether audio data arrives and whether it can be sent
- No extra Python packages

## Installation

Home Assistant OS is required.

**From GitHub** (only while this repository is public): in the app store, open the menu >
*Repositories*, add `https://github.com/SasStu/ha-wled-audio-relay`, then install
"WLED Audio Sync Relay".

**As a local app:** copy the `wled_audio_relay` folder to `/addons` on Home Assistant, select
*Check for updates* in the app store, then install it from *Local apps*.

See [DOCS.md](wled_audio_relay/DOCS.md) for options and troubleshooting.

## Development

```sh
python3 -m unittest tests/test_relay.py
```

CI also builds the image and checks with `tests/e2e.sh` that a multicast packet comes out as
unicast.

## License

[MIT](LICENSE)
