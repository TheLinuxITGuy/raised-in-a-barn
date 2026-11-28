#!/usr/bin/env python3
"""Power the computer off when nobody has touched it for a while.

Runs as root and reads /dev/input directly, so it works the same on X11,
Wayland, Steam gaming mode and the login screen. Standard library only.
Settings: /etc/idle-shutdown.conf
"""
import argparse
import fcntl
import json
import os
import pwd
import re
import struct
import subprocess
import time

CONFIG = "/etc/idle-shutdown.conf"
DEFAULTS = {"IDLE_MINUTES": "5", "WARN_SECONDS": "60", "CONTROLLERS": "yes"}

POLL = 0.25         # seconds between checks
RESCAN = 3          # seconds between looking for newly plugged-in devices
MOUSE_JITTER = 4    # movement per check below this is sensor noise
AXIS_FRACTION = 0.15  # stick must move this much of its range to count

EVENT = struct.Struct("llHHi")
EV_KEY, EV_REL, EV_ABS = 1, 2, 3
REL_X, REL_Y = 0, 1
KEY_A, BTN_LEFT, BTN_JOYSTICK, BTN_GAMEPAD = 30, 0x110, 0x120, 0x130
PROP_ACCELEROMETER = 6


def log(msg):
    print(msg, flush=True)


def _read_ioctl(fd, number, size):
    buf = bytearray(size)
    try:
        fcntl.ioctl(fd, (2 << 30) | (size << 16) | (ord("E") << 8) | number, buf)
    except OSError:
        pass
    return bytes(buf)


def _has_bit(bits, n):
    return bool(bits[n // 8] >> (n % 8) & 1)


class Device:
    def __init__(self, path):
        self.path = path
        self.fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_CLOEXEC)
        self.axes = {}  # code -> [reference value, threshold] or None
        self.name = _read_ioctl(self.fd, 0x06, 256).split(b"\0")[0].decode(errors="replace")
        keys = _read_ioctl(self.fd, 0x20 + EV_KEY, 96)
        props = _read_ioctl(self.fd, 0x09, 4)
        is_desk = _has_bit(keys, KEY_A) or _has_bit(keys, BTN_LEFT)
        self.is_controller = not is_desk and (
            _has_bit(keys, BTN_GAMEPAD) or _has_bit(keys, BTN_JOYSTICK))
        # PlayStation/Switch pads stream motion data even when lying on a desk.
        self.is_motion = _has_bit(props, PROP_ACCELEROMETER) or bool(
            re.search(r"motion sensor|\bimu\b|accelerometer", self.name, re.I))

    def close(self):
        os.close(self.fd)

    def _axis_moved(self, code, value):
        if code >= 0x28:  # multitouch bookkeeping; touches also send BTN_TOUCH
            return False
        if code not in self.axes:
            cur, lo, hi, *_ = struct.unpack("6i", _read_ioctl(self.fd, 0x40 + code, 24))
            self.axes[code] = [value, (hi - lo) * AXIS_FRACTION] if hi > lo else None
            return False
        axis = self.axes[code]
        if axis and abs(value - axis[0]) > axis[1]:
            axis[0] = value
            return True
        return False

    def active(self):
        """Drain pending events; True if a person caused any of them."""
        moved, hit = 0, False
        while True:
            try:
                data = os.read(self.fd, EVENT.size * 256)
            except BlockingIOError:
                break
            if not data:
                break
            for _, _, etype, code, value in EVENT.iter_unpack(
                    data[:len(data) // EVENT.size * EVENT.size]):
                if etype == EV_KEY and value != 2:  # 2 = auto-repeat of a held key
                    hit = True
                elif etype == EV_REL:
                    if code in (REL_X, REL_Y):
                        moved += abs(value)
                    else:
                        hit = True  # scroll wheel
                elif etype == EV_ABS and self._axis_moved(code, value):
                    hit = True
        return hit or moved >= MOUSE_JITTER


class Inputs:
    def __init__(self, controllers, folder="/dev/input"):
        self.controllers, self.folder = controllers, folder
        self.devices, self.ignored = {}, {}

    def rescan(self):
        try:
            names = [n for n in os.listdir(self.folder) if n.startswith("event")]
        except FileNotFoundError:
            names = []
        present = {}
        for n in names:
            path = os.path.join(self.folder, n)
            try:
                present[path] = os.stat(path).st_ino
            except OSError:
                pass
        self.ignored = {p: i for p, i in self.ignored.items() if present.get(p) == i}
        for path in present:
            if path in self.devices or path in self.ignored:
                continue
            try:
                dev = Device(path)
            except OSError as e:
                log(f"cannot open {path}: {e}")
                self.ignored[path] = present[path]
                continue
            if dev.is_motion or (dev.is_controller and not self.controllers):
                dev.close()
                self.ignored[path] = present[path]
            else:
                self.devices[path] = dev
                log(f"watching {path}: {dev.name}")

    def active(self):
        hit = False
        for path, dev in list(self.devices.items()):
            try:
                hit = dev.active() or hit
            except OSError:  # unplugged
                dev.close()
                del self.devices[path]
        return hit


def notify(title, body, previous=None, urgent=True):
    """Show a desktop notification to everyone logged in; returns ids to replace."""
    ids = {}
    try:
        uids = [int(u) for u in os.listdir("/run/user") if u.isdigit()]
    except OSError:
        return ids
    for uid in uids:
        bus = f"/run/user/{uid}/bus"
        if uid < 1000 or not os.path.exists(bus):
            continue
        replaces = (previous or {}).get(uid, 0)
        cmd = ["busctl", "--user", "--json=short", "call",
               "org.freedesktop.Notifications", "/org/freedesktop/Notifications",
               "org.freedesktop.Notifications", "Notify", "susssasa{sv}i",
               "Idle shutdown", str(replaces), "system-shutdown", title, body,
               "0", "1", "urgency", "y", "2" if urgent else "1", "4000"]
        try:
            user = {}
            if os.geteuid() == 0:
                pw = pwd.getpwuid(uid)
                user = {"user": uid, "group": pw.pw_gid, "extra_groups": []}
            elif uid != os.geteuid():
                continue
            out = subprocess.run(
                cmd, timeout=5, capture_output=True, text=True,
                env={"PATH": "/usr/bin:/bin", "XDG_RUNTIME_DIR": f"/run/user/{uid}",
                     "DBUS_SESSION_BUS_ADDRESS": f"unix:path={bus}"}, **user)
            if out.returncode == 0:
                ids[uid] = json.loads(out.stdout)["data"][0]
            else:
                log(f"notification for uid {uid} failed: {out.stderr.strip()}")
        except (OSError, ValueError, LookupError, subprocess.SubprocessError) as e:
            log(f"notification for uid {uid} failed: {e}")
    return ids


def system_busy():
    """Reason string if a root process (apt, rpm-ostree...) is blocking shutdown."""
    try:
        out = subprocess.run(
            ["busctl", "--json=short", "call", "org.freedesktop.login1",
             "/org/freedesktop/login1", "org.freedesktop.login1.Manager",
             "ListInhibitors"], capture_output=True, text=True, timeout=10)
        for what, who, why, mode, uid, _pid in json.loads(out.stdout)["data"][0]:
            if mode == "block" and "shutdown" in what.split(":") and uid == 0:
                return f"{who}: {why}"
    except (OSError, ValueError, KeyError, IndexError, subprocess.SubprocessError) as e:
        log(f"could not check for running updates: {e}")
    return None


def load_config(path=CONFIG):
    cfg = dict(DEFAULTS)
    try:
        with open(path) as f:
            for line in f:
                key, sep, value = line.split("#")[0].partition("=")
                if sep and key.strip() in cfg:
                    cfg[key.strip()] = value.strip().strip("\"'")
    except FileNotFoundError:
        pass
    return cfg


def run(inputs, idle_limit, warn, poweroff, clock=time.monotonic, sleep=time.sleep,
        notify=notify, system_busy=system_busy,
        boottime=lambda: time.clock_gettime(time.CLOCK_BOOTTIME)):
    last = clock()
    next_scan = 0
    asleep = boottime() - clock()
    warning = None  # notification ids while a warning is showing
    while True:
        now, boot = clock(), boottime()
        if now >= next_scan:
            inputs.rescan()
            next_scan = now + RESCAN
        resumed = boot - now - asleep > 1  # just woke from suspend
        asleep = boot - now
        if inputs.active() or resumed:
            last = now
            if warning is not None:
                log("activity: shutdown cancelled")
                notify("Shutdown cancelled", "Welcome back!", warning, urgent=False)
                warning = None
        idle = now - last
        if idle >= idle_limit:
            busy = system_busy()
            if busy:
                log(f"idle, but waiting for {busy}")
                last = now - idle_limit + 60  # look again in a minute
            else:
                log(f"no input for {idle:.0f}s: powering off")
                if poweroff():
                    return
                last, warning = now, None
        elif warn and warning is None and idle >= idle_limit - warn:
            log(f"idle for {idle:.0f}s: warning")
            warning = notify("Shutting down soon",
                             f"No activity. Turning off in {round(idle_limit - idle)} seconds. "
                             "Move the mouse or press a key to stay on.")
        sleep(POLL)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--dry-run", action="store_true", help="report instead of powering off")
    ap.add_argument("--idle-seconds", type=float, help="override IDLE_MINUTES")
    args = ap.parse_args()

    if os.geteuid() != 0:
        # Partial access would make a busy keyboard look idle.
        raise SystemExit("must run as root")

    cfg = load_config()
    limit = args.idle_seconds or float(cfg["IDLE_MINUTES"]) * 60
    if not args.dry_run:
        limit = max(limit, 60)  # 0 would power off right after every boot
    warn = min(float(cfg["WARN_SECONDS"]), limit / 2)
    controllers = cfg["CONTROLLERS"].lower() in ("yes", "true", "1", "on")

    def poweroff():
        if args.dry_run:
            log("DRY RUN: would power off now")
            return True
        result = subprocess.run(["systemctl", "poweroff", "-i"])
        if result.returncode:
            log(f"poweroff failed with status {result.returncode}")
        return result.returncode == 0

    log(f"shutting down after {limit:.0f}s idle, warning {warn:.0f}s before, "
        f"controllers {'count' if controllers else 'ignored'}")
    inputs = Inputs(controllers)
    inputs.rescan()
    if not inputs.devices:
        # Without readable devices everything looks idle, so never continue.
        raise SystemExit("no readable input devices")
    run(inputs, limit, warn, poweroff)


if __name__ == "__main__":
    main()
