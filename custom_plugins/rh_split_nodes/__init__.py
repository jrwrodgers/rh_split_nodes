'''Split nodes on a second serial link (prototype).

Opens up to two extra serial ports (USB or socket://) whose nodes are not seats: the
Nth node on a port mirrors seat N's frequency and enter/exit-at levels, and its gate
passes are reported as split passes. This prototype only logs the passes; recording
them needs the planned rhapi.race.split_add().
'''
import logging
import os
from time import monotonic

import gevent
import gevent.lock
from flask import Blueprint
from eventmanager import Evt
from RHUI import UIField, UIFieldType
from RHInterface import RHInterface
from BaseHardwareInterface import BaseHardwareInterface

logger = logging.getLogger(__name__)

SECTION = 'SPLIT_NODES'
PANEL = 'split_nodes'
SLOTS = (1, 2)
STATUS_INTERVAL_SECS = 1.0
GRAPH_INTERVAL_SECS = 0.25  # RSSI graph updates, like the Sensor Tuning graphs
SCRIPT_URL = '/rh_split_nodes/static/split_graphs.js'
STYLESHEET_URL = '/rh_split_nodes/static/split_graphs.css'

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
        self.opening = True
        self.passes = 0

    @property
    def connected(self):
        return bool(self.intf and self.intf.nodes and
                    not getattr(self.intf.nodes[0].serial, 'rh_reopen_pending', False))

    def close(self):
        '''Stops polling and closes the port (not reopened).'''
        intf, self.intf = self.intf, None
        if intf:
            intf.stop()
            for ser in set(n.serial for n in intf.nodes):
                ser.rh_removed = True
                try:
                    ser.close()
                except Exception as ex:
                    logger.warning('Error closing split port %s: %s', self.port, ex)


class SplitNodes:
    '''Opens the split ports, mirrors seat settings to them and handles their passes.'''

    def __init__(self, rhapi):
        self._rhapi = rhapi
        self.ports = {}  # slot -> SplitPort
        self._pending = set()  # slots whose port changed during a race
        self._lock = gevent.lock.Semaphore()  # one slot (re)configured at a time
        self._started = False

    def startup(self, _args=None):
        self._started = True
        for slot in SLOTS:
            gevent.spawn(self._configure, slot)
        gevent.spawn(self._status_loop)
        gevent.spawn(self._graph_loop)

    def on_config_set(self, args):
        '''Applies a changed port or split number without a server restart.'''
        key = args.get('key', '')
        if args.get('section') != SECTION or not self._started or key[-1:] not in [str(s) for s in SLOTS]:
            return
        slot = int(key[-1])
        if key.startswith('split'):
            if slot in self.ports:
                self.ports[slot].split_id = self._split_id(slot)
                logger.info('Split %s now records as split id %s', slot, self.ports[slot].split_id)
        elif key.startswith('port'):
            if self._race_active():
                self._pending.add(slot)
                logger.info('Split %s port change will apply when the race ends', slot)
            else:
                gevent.spawn(self._configure, slot)

    def _race_active(self):
        return self._rhapi.race.status in (1, 3)  # RACING, STAGING

    def _split_id(self, slot):
        return self._rhapi.config.get_item(SECTION, f'split{slot}', as_int=True) or slot

    def _configure(self, slot):
        '''Closes the slot's current port, if any, and opens the configured one.'''
        with self._lock:
            self._pending.discard(slot)
            old = self.ports.pop(slot, None)
            port = (self._rhapi.config.get_item(SECTION, f'port{slot}') or '').strip()
            if old and old.port == port and old.intf:
                self.ports[slot] = old  # unchanged and open
                return
            if old:
                old.close()
                logger.info('Split %s closed %s', slot, old.port)
            if not port:
                return
            main_ports = self._rhapi.config.get_item('GENERAL', 'SERIAL_PORTS') or []
            if port in main_ports:
                logger.error('Split %s port %s is also in SERIAL_PORTS; not opened as a split port', slot, port)
                return
            if any(p.port == port for p in self.ports.values()):
                logger.error('Split %s port %s is already used by the other split', slot, port)
                return
            split_port = SplitPort(slot, port, self._split_id(slot))
            self.ports[slot] = split_port
            self._open(split_port)

    def _open(self, split_port):
        '''Opens one split port; only this port is probed (no config, no I2C helper).'''
        try:
            intf = RHInterface(config=None, ports=[split_port.port])
        except Exception:
            logger.exception('Unable to open split %s port %s', split_port.slot, split_port.port)
            return
        finally:
            split_port.opening = False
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
        for split_port in list(self.ports.values()):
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
        for split_port in list(self.ports.values()):
            if split_port.intf:
                split_port.intf.set_race_status(status)
        if status in (BaseHardwareInterface.RACE_STATUS_DONE, BaseHardwareInterface.RACE_STATUS_READY):
            for slot in sorted(self._pending):
                gevent.spawn(self._configure, slot)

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
                    split_port = self.ports.get(slot)
                    if slot in self._pending:
                        text = 'port change applies when the race ends'
                    elif split_port is None:
                        text = 'not configured'
                    elif split_port.opening:
                        text = f'{split_port.port}: opening'
                    elif split_port.intf is None:
                        text = f'{split_port.port}: not open (no nodes answered)'
                    else:
                        nodes = ', '.join(f'{n.index + 1}:{n.frequency}/{n.current_rssi}'
                                          for n in split_port.intf.nodes)
                        text = (f"{split_port.port}: {'connected' if split_port.connected else 'LOST'}, "
                                f'passes {split_port.passes}, seat:freq/rssi {nodes}')
                    self._rhapi.ui.update_field(PANEL, f'status{slot}', text)
            except Exception:
                logger.exception('Split nodes status update failed')

    def _graph_loop(self):
        '''Sends each open split port's node readings for the Settings page graphs.'''
        while True:
            gevent.sleep(GRAPH_INTERVAL_SECS)
            try:
                self._rhapi.ui.socket_broadcast('split_nodes_rssi', self._graph_data())
            except Exception:
                logger.exception('Split nodes graph update failed')

    def _graph_data(self):
        slots = []
        for slot in SLOTS:
            split_port = self.ports.get(slot)
            if not split_port or not split_port.intf or not split_port.connected:
                continue
            slots.append({
                'slot': slot,
                'port': split_port.port,
                'nodes': [{
                    'seat': node.index + 1,
                    'frequency': node.frequency,
                    'rssi': node.current_rssi,
                    'crossing': bool(node.crossing_flag),
                    'enter_at': node.enter_at_level,
                    'exit_at': node.exit_at_level,
                    'node_peak': node.node_peak_rssi,
                    'node_nadir': node.node_nadir_rssi,
                    'pass_peak': node.pass_peak_rssi,
                    'pass_nadir': node.pass_nadir_rssi,
                } for node in split_port.intf.nodes],
            })
        return {'slots': slots, 'all_slots': list(SLOTS)}

    def shutdown(self, _args=None):
        for split_port in list(self.ports.values()):
            split_port.close()


def initialize(rhapi):
    '''Registers the settings panel and event handlers.'''
    plugin = SplitNodes(rhapi)
    rhapi.config.register_section(SECTION)  # unregistered sections are dropped from config.json at startup
    rhapi.ui.register_panel(PANEL, 'Split Nodes', 'settings')
    for slot in SLOTS:
        rhapi.fields.register_option(UIField(
            f'port{slot}', f'Split {slot} port', UIFieldType.TEXT, value='',
            desc='Serial port or socket://host:port; leave out of SERIAL_PORTS. Applied without a restart',
            persistent_section=SECTION), PANEL)
        rhapi.fields.register_option(UIField(
            f'split{slot}', f'Split {slot} number', UIFieldType.BASIC_INT, value=str(slot),
            persistent_section=SECTION), PANEL)
        rhapi.fields.register_option(UIField(
            f'status{slot}', f'Split {slot} status', UIFieldType.STATUS, value='starting'), PANEL)
    blueprint = Blueprint('rh_split_nodes', __name__,
                          static_folder=os.path.join(os.path.dirname(__file__), 'static'),
                          static_url_path='/rh_split_nodes/static')
    rhapi.ui.blueprint_add(blueprint)
    rhapi.ui.register_script('settings', SCRIPT_URL)
    rhapi.ui.register_stylesheet('settings', STYLESHEET_URL)
    rhapi.ui.register_quickbutton(PANEL, 'split_nodes_sync', 'Sync now', plugin.mirror, requires_auth=True)
    rhapi.events.on(Evt.STARTUP, plugin.startup)
    rhapi.events.on(Evt.SHUTDOWN, plugin.shutdown)
    rhapi.events.on(Evt.CONFIG_SET, plugin.on_config_set, name='split_nodes_config')
    for evt in RACE_STATUS_FOR_EVENT:
        rhapi.events.on(evt, plugin.on_race_event, name=f'split_nodes_{evt}')
