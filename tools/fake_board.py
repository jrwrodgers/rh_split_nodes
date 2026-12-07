'''Fake multi-node board behind a TCP port, for testing the split-nodes plugin without hardware.

python fake_board.py <repo root> <tcp port> <seats> <pass interval secs, 0 = none> <name>

Every <pass interval> seconds the next seat (round robin) records a gate pass.
Every 5 seconds it prints how many lap-data polls per second each seat received.
'''
import os
import sys
import threading
import time

REPO, PORT, SEATS, INTERVAL, NAME = sys.argv[1], int(sys.argv[2]), int(sys.argv[3]), float(sys.argv[4]), sys.argv[5]
sys.path.append(os.path.join(REPO, 'src', 'tests'))
sys.path.append(os.path.join(REPO, 'src', 'interface'))
sys.path.append(os.path.join(REPO, 'src', 'server', 'util'))

import gevent.lock  # noqa: E402,F401
import test_socket_ports  # noqa: E402
from test_socket_ports import FakeNode  # noqa: E402
test_socket_ports.SEATS = SEATS  # FakeNode selects nodes up to this count


class Board(FakeNode):
    def __init__(self, port, seats):
        super().__init__(port)
        self.seats = seats
        self.freq = [5658] * seats
        self.enter_at = [96] * seats
        self.exit_at = [80] * seats
        self.lap_id = [0] * seats
        self.pass_time = [time.monotonic()] * seats
        self.polls = [0] * seats
        self.lock = threading.Lock()

    def _reply(self, cmd):
        c = self.cur
        if cmd == 0x39:
            return bytes([self.seats])
        if cmd == 0x0D:
            with self.lock:
                self.polls[c] += 1
                ms = min(int((time.monotonic() - self.pass_time[c]) * 1000), 0xFFFF)
                lap = self.lap_id[c] & 0xFF
            rssi = 50 + (int(time.monotonic() * 7) + c * 13) % 40  # moving value for the RSSI display
            return bytes([lap, ms >> 8, ms & 0xFF, rssi, 120, 110, 0x07, 0xD0])
        return super()._reply(cmd)

    def make_pass(self, seat):
        with self.lock:
            self.lap_id[seat] += 1
            self.pass_time[seat] = time.monotonic()
        print('{} pass seat {} (lap id {})'.format(NAME, seat + 1, self.lap_id[seat]), flush=True)


board = Board(PORT, SEATS).start()
print('{} listening on socket://127.0.0.1:{} with {} seats'.format(NAME, PORT, SEATS), flush=True)
seat = 0
last_report = last_pass = time.monotonic()
while True:
    time.sleep(0.1)
    now = time.monotonic()
    if INTERVAL > 0 and now - last_pass >= INTERVAL:
        board.make_pass(seat)
        seat = (seat + 1) % SEATS
        last_pass = now
    if now - last_report >= 5:
        with board.lock:
            rates = [p / (now - last_report) for p in board.polls]
            board.polls = [0] * SEATS
        print('{} polls/s per seat: {} freq={} enter={} exit={}'.format(
            NAME, ' '.join('{:.1f}'.format(r) for r in rates), board.freq, board.enter_at, board.exit_at), flush=True)
        last_report = now
