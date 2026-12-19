# WLED Audio Sync Relay

## Do you need this?

Only if your WLED devices are in a different subnet or VLAN than Home Assistant. In the same
subnet WLED receives the multicast packets itself. Do not add such a device here, or it gets
every packet twice.

## Setup

1. **WLED:** in Config > Usermods > AudioReactive, set the sync mode to *Receive* and note the
   port (default 11988). Reboot WLED after changing it.
2. **Music Assistant:** add the "WLED Audio Sync" plugin with the same port. Each zone has its
   own port.
3. **This app:** add each WLED device with its IP address, and its port if it is not 11988.
   Then start the app and turn on *Start on boot* and *Watchdog*.
4. **Router:** allow UDP from Home Assistant to the WLED devices on that port. Give the WLED
   devices fixed IP addresses (DHCP reservation).
5. **Play music:** in Music Assistant, group the WLED light player with a native Sendspin
   player, for example the web player, and start playback.

## Options

Example with two zones:

```yaml
devices:
  - host: 192.168.20.50
  - host: 192.168.20.51
  - host: 192.168.20.60
    port: 11989
log_level: info
```

| Option | Default | Description |
| --- | --- | --- |
| `devices` | empty | WLED devices to send to. At least one is required. |
| `devices.host` | | IP address or hostname. Hostnames are looked up again every minute. |
| `devices.port` | `11988` | Port of the Music Assistant zone and of the WLED device. |
| `log_level` | `info` | `debug`, `info`, `warning` or `error`. |
| `listen_ip` | automatic | Home Assistant IP address to listen on. Only needed with several network interfaces. |
| `multicast_group` | `239.0.0.1` | WLED always uses the default. |

## Troubleshooting

The log shows which side has the problem.

**The log never shows "receiving audio sync packets"**

- Check that music is playing and that the WLED light player is grouped with a native Sendspin
  player. Grouping with bridged players (AirPlay, HEOS) can be unreliable.
- Check that the port matches the zone in Music Assistant.
- If Home Assistant has several network interfaces, set `listen_ip`.
- If Music Assistant runs on another machine, it must be in the same subnet as Home Assistant.

**The log shows packets, but WLED does not react**

- Check the sync mode and port in WLED, and select an audio reactive effect. The WLED Info page
  shows the state of the UDP sound sync.
- Check the firewall rule between the two networks.
- With weak Wi-Fi, turn off Wi-Fi sleep in the WLED Wi-Fi settings.

**The effect flickers or reacts twice**

- Another relay (for example a manual `socat`) may still be running, or WLED already receives
  the multicast packets itself.

## Tested with

WLED 16.0.1 on an ESP8266 accepts audio sync packets sent as unicast. Other versions and ESP32
boards are expected to work but have not been tested.
