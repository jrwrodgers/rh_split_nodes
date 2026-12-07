'''Split nodes on a second serial link (prototype).

Opens up to two extra serial ports (USB or socket://) whose nodes are not seats: the
Nth node on a port mirrors seat N's frequency and enter/exit-at levels, and its gate
passes are reported as split passes. This prototype only logs the passes; recording
them needs the planned rhapi.race.split_add().
'''
import logging
from time import monotonic

import gevent
from eventmanager import Evt
from RHUI import UIField, UIFieldType
from RHInterface import RHInterface
from BaseHardwareInterface import BaseHardwareInterface

logger = logging.getLogger(__name__)

SECTION = 'SPLIT_NODES'
PANEL = 'split_nodes'
SLOTS = (1, 2)
STATUS_INTERVAL_SECS = 1.0

RACE_STATUS_FOR_EVENT = {
    Evt.RACE_STAGE: BaseHardwareInterface.RACE_STATUS_STAGING,
    Evt.RACE_START: BaseHardwareInterface.RACE_STATUS_RACING,
    Evt.RACE_FINISH: BaseHardwareInterface.RACE_STATUS_RACING,  # passes still count during grace
    Evt.RACE_STOP: BaseHardwareInterface.RACE_STATUS_DONE,
    Evt.LAPS_SAVE: BaseHardwareInterface.RACE_STATUS_READY,
    Evt.LAPS_DISCARD: BaseHardwareInterface.RACE_STATUS_READY,
}


class SplitPort:
    '''One split port: its interface, split number and pass log.'''

    def __init__(self, slot, port, split_id):
        self.slot = slot
        self.port = port
        self.split_id = split_id
        self.intf = None
        self.passes = 0

    @property
    def connected(self):
        return bool(self.intf and self.intf.nodes and
                    not getattr(self.intf.nodes[0].serial, 'rh_reopen_pending', False))


class SplitNodes:
    '''Opens the split ports, mirrors seat settings to them and handles their passes.'''

    def __init__(self, rhapi):
        self._rhapi = rhapi
        self.ports = []

    def startup(self, _args=None):
        main_ports = self._rhapi.config.get_item('GENERAL', 'SERIAL_PORTS') or []
        for slot in SLOTS:
            port = (self._rhapi.config.get_item(SECTION, f'port{slot}') or '').strip()
            if not port:
                continue
            if port in main_ports:
                logger.error('Split %s port %s is also in SERIAL_PORTS; not opened as a split port', slot, port)
                continue
            split_id = self._rhapi.config.get_item(SECTION, f'split{slot}', as_int=True) or slot
            self.ports.append(SplitPort(slot, port, split_id))
        for split_port in self.ports:
            gevent.spawn(self._open, split_port)
        gevent.spawn(self._status_loop)

    def _open(self, split_port):
        '''Opens one split port; only this port is probed (no config, no I2C helper).'''
        try:
            intf = RHInterface(config=None, ports=[split_port.port])
        except Exception:
            logger.exception('Unable to open split %s port %s', split_port.slot, split_port.port)
            return
        if not intf.nodes:
            logger.warning('No nodes found on split %s port %s', split_port.slot, split_port.port)
            return
        intf.pass_record_callback = lambda node, ts, source, **kwargs: self._on_pass(split_port, node, ts)
        intf.node_crossing_callback = lambda node: None
        intf.new_enter_or_exit_at_callback = lambda node, is_enter_at: None
        intf.set_race_status(self._current_race_status())
        split_port.intf = intf
        self._mirror_port(split_port)
        intf.start()
        logger.info('Split %s (split id %s) opened on %s with %s nodes',
                    split_port.slot, split_port.split_id, split_port.port, len(intf.nodes))

    def _current_race_status(self):
        status = self._rhapi.race.status
        return {1: BaseHardwareInterface.RACE_STATUS_RACING, 2: BaseHardwareInterface.RACE_STATUS_DONE,
                3: BaseHardwareInterface.RACE_STATUS_STAGING}.get(status, BaseHardwareInterface.RACE_STATUS_READY)

    def mirror(self, _args=None):
        '''Copies seat N's frequency and enter/exit-at levels to node N of each split port.'''
        for split_port in self.ports:
            if split_port.intf:
                self._mirror_port(split_port)

    def _mirror_port(self, split_port):
        seats = self._rhapi.interface.seats
        for idx, _node in enumerate(split_port.intf.nodes):
            if idx >= len(seats):
                split_port.intf.set_frequency(idx, 0)  # no seat to mirror: disable
                continue
            seat = seats[idx]
            split_port.intf.set_frequency(idx, seat.frequency)
            if seat.frequency:
                # seat node levels are the stored ones; start-threshold lowering transmits without changing them
                split_port.intf.set_enter_at_level(idx, seat.enter_at_level)
                split_port.intf.set_exit_at_level(idx, seat.exit_at_level)
        logger.info('Split %s mirrored seats: %s', split_port.slot,
                    [(n.frequency, n.enter_at_level, n.exit_at_level) for n in split_port.intf.nodes])

    def on_race_event(self, args):
        status = RACE_STATUS_FOR_EVENT.get(args.get('_eventName'))
        if status is None:
            return
        if status == BaseHardwareInterface.RACE_STATUS_STAGING:
            self.mirror()
        for split_port in self.ports:
            if split_port.intf:
                split_port.intf.set_race_status(status)

    def _on_pass(self, split_port, node, timestamp):
        split_port.passes += 1
        race = self._rhapi.race
        race_ms = (timestamp - race.start_time_internal) * 1000 if race.start_time_internal else None
        logger.info('Split pass: split %s (id %s), seat %s, freq %s, age %.3fs, race time %s ms, race status %s',
                    split_port.slot, split_port.split_id, node.index + 1, node.frequency,
                    monotonic() - timestamp, None if race_ms is None else round(race_ms), race.status)

    def _status_loop(self):
        while True:
            gevent.sleep(STATUS_INTERVAL_SECS)
            try:
                for slot in SLOTS:
                    split_port = next((p for p in self.ports if p.slot == slot), None)
                    if split_port is None:
                        text = 'not configured'
                    elif split_port.intf is None:
                        text = f'{split_port.port}: not open'
                    else:
                        nodes = ', '.join(f'{n.index + 1}:{n.frequency}/{n.current_rssi}'
                                          for n in split_port.intf.nodes)
                        text = (f"{split_port.port}: {'connected' if split_port.connected else 'LOST'}, "
                                f'passes {split_port.passes}, seat:freq/rssi {nodes}')
                    self._rhapi.ui.update_field(PANEL, f'status{slot}', text)
            except Exception:
                logger.exception('Split nodes status update failed')

    def shutdown(self, _args=None):
        for split_port in self.ports:
            if split_port.intf:
                split_port.intf.stop()
                for ser in set(n.serial for n in split_port.intf.nodes):
                    ser.rh_removed = True
                    ser.close()


def initialize(rhapi):
    '''Registers the settings panel and event handlers.'''
    plugin = SplitNodes(rhapi)
    rhapi.config.register_section(SECTION)  # unregistered sections are dropped from config.json at startup
    rhapi.ui.register_panel(PANEL, 'Split Nodes', 'settings')
    for slot in SLOTS:
        rhapi.fields.register_option(UIField(
            f'port{slot}', f'Split {slot} port', UIFieldType.TEXT, value='',
            desc='Serial port or socket://host:port; leave out of SERIAL_PORTS',
            persistent_section=SECTION, persistent_restart=True), PANEL)
        rhapi.fields.register_option(UIField(
            f'split{slot}', f'Split {slot} number', UIFieldType.BASIC_INT, value=str(slot),
            persistent_section=SECTION, persistent_restart=True), PANEL)
        rhapi.fields.register_option(UIField(
            f'status{slot}', f'Split {slot} status', UIFieldType.STATUS, value='starting'), PANEL)
    rhapi.ui.register_quickbutton(PANEL, 'split_nodes_sync', 'Sync now', plugin.mirror, requires_auth=True)
    rhapi.events.on(Evt.STARTUP, plugin.startup)
    rhapi.events.on(Evt.SHUTDOWN, plugin.shutdown)
    for evt in RACE_STATUS_FOR_EVENT:
        rhapi.events.on(evt, plugin.on_race_event, name=f'split_nodes_{evt}')
