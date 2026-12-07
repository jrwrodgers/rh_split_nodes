# RotorHazard Split Nodes

A [RotorHazard](https://github.com/RotorHazard/RotorHazard) plugin for a second set of
timing nodes, on their own serial link, placed at a split gate. The main nodes keep
timing laps at the start/finish gate; the split nodes mirror the seats and record
**split times**, without a secondary timer.

> **Status: prototype.** Split passes are recorded as split times, shown under each lap
> on the Run page and saved with the race. This needs `rhapi.race.split_add` (RHAPI 1.14),
> which is on the `split-serial-nodes` branch of RotorHazard and not yet released.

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
3. Check that the status shows **connected**, and the RSSI graphs below it, which work like the Sensor Tuning graphs: one card per split
   node with its EnterAt/ExitAt lines, crossing state and peak/nadir values.
4. Press **Sync now** to copy the seats' frequencies and levels to the split nodes.

During a race, split times appear under each lap on the Run page, and in the server log
as `Split pass record: Node 2, pilot ..., lap 1, split 1, time=...`. A split counts only
after the seat's lap pass, in order, once per lap; split passes outside a race, on a seat
with no pilot, or before the seat's first pass are ignored.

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

[MIT](LICENSE)
