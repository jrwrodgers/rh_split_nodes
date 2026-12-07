# RotorHazard Split Nodes

A [RotorHazard](https://github.com/RotorHazard/RotorHazard) plugin for a second set of
timing nodes, on their own serial link, placed at a split gate. The main nodes keep
timing laps at the start/finish gate; the split nodes mirror the seats and record
**split times**, without a secondary timer.

> **Status: prototype.** The plugin opens the split ports, mirrors seat settings and
> receives split passes, but only **logs** them. Recording the splits needs a planned
> RHAPI method (`rhapi.race.split_add`) that is not yet in RotorHazard.

## How it works

- Up to two split ports ("Split 1", "Split 2"), each a USB serial port or a network
  port such as `socket://192.168.1.51:2217`.
- The Nth node on a split port mirrors seat N. Seats beyond the split board's node
  count get no split.
- At race stage, and when **Sync now** is pressed, each split node is set to its seat's
  frequency and enter/exit-at levels. Changes made during a race are not mirrored.
- Each port has its own split number. Make sure it doesn't clash with any secondary
  split timers you also use.
- The plugin runs its own node interface for the split ports, so they never become
  seats. Lost connections are reopened and the mirrored settings restored.

## Install

Copy or link `custom_plugins/rh_split_nodes` into the `plugins` folder of your
RotorHazard data directory, then restart the server. On Windows, for example:

```
mklink /D "%USERPROFILE%\RH-data\plugins\rh_split_nodes" "<this repo>\custom_plugins\rh_split_nodes"
```

## Setup

1. Connect the split board and **leave its port out of `SERIAL_PORTS`**; otherwise
   RotorHazard opens it as extra seats. The plugin refuses a port that is listed there.
2. In **Settings > Split Nodes**, enter the Split 1 port (and Split 2 if used) and its
   split number. Changes apply without a restart; a port changed during a race is
   switched when the race ends.
3. Check the status line (port connected, each node's seat, frequency and RSSI) and the
   RSSI graphs below it, which work like the Sensor Tuning graphs: one card per split
   node with its EnterAt/ExitAt lines, crossing state and peak/nadir values.
4. Press **Sync now** to copy the seats' frequencies and levels to the split nodes.

Split passes appear in the server log as `Split pass: split 1 (id 1), seat 2, ...`.

## Testing without hardware

`tools/fake_board.py` runs a fake multi-node board behind a TCP port, answering the
RotorHazard node protocol. It uses the `FakeNode` test helper from a RotorHazard
checkout.

```
python tools/fake_board.py <RotorHazard repo> <tcp port> <nodes> <pass interval secs> <name>

# start/finish board with 4 seats and no passes, split board with 3 nodes passing every 3 s
python tools/fake_board.py ../RotorHazard 47001 4 0 MAIN
python tools/fake_board.py ../RotorHazard 47002 3 3 SPLIT
```

Then use `socket://127.0.0.1:47001` in `SERIAL_PORTS` and `socket://127.0.0.1:47002` as
the Split 1 port, with a scratch data directory (`python server.py --data <dir>`).
Each board prints its poll rate per node every 5 seconds.

## Limitations

- Split nodes use their seat's enter/exit-at levels; they have no separate tuning.
- Split-node RSSI history isn't saved with the race, so splits can't be re-marked, and
  splits aren't recalculated when laps are edited in marshaling.
- Split nodes don't appear in RotorHazard's node status or firmware update.
- Tested only with fake network boards so far; not yet on real USB hardware or a
  Raspberry Pi.

## License

MIT
