# WLED Audio Sync Relay

Makes WLED devices in another subnet or VLAN react to music from Music Assistant.

The Music Assistant "WLED Audio Sync" plugin sends its data as multicast, which routers normally do not
pass between subnets. This app receives the multicast packets on the Home Assistant host and
sends them to each of your WLED devices directly.

See the Documentation tab for setup and troubleshooting.
