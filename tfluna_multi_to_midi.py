"""
tfluna_multi_to_midi.py
-----------------------
Reads distance from up to 4 TF-Luna LiDAR sensors simultaneously
and sends each as a separate MIDI CC to a loopMIDI virtual port.

Each sensor runs in its own thread. All sensors send to the same
loopMIDI port on different CC numbers.

REQUIREMENTS:
    py -3.11 -m pip install pyserial python-rtmidi

SETUP:
    1. Install loopMIDI from https://www.tobias-erichsen.de/software/loopmidi.html
    2. Open loopMIDI and create a port called "TF-Luna"
    3. Plug in your CH340 adapters with TF-Luna sensors connected
    4. Find your COM ports in Device Manager > Ports (COM & LPT)
    5. Update SENSORS list below with correct COM ports
    6. Run: py -3.11 tfluna_multi_to_midi.py
    7. In Ableton: Preferences > MIDI > enable "TF-Luna" as input
"""

import serial
import sys
import rtmidi
import time
import threading

# ── CONFIG ────────────────────────────────────────────────────────────────────

# COM ports are passed as command-line arguments from the batch file:
#   py -3.11 tfluna_multi_to_midi.py COM3 COM4 COM5 COM6
# If no arguments given, DEFAULT_PORTS below are used as fallback.
# TF-Luna outputs distance in CENTIMETERS.

# ── ARGUMENT PARSING ─────────────────────────────────────────────────────────
# The batch file passes arguments in this order:
#   py -3.11 tfluna_multi_to_midi.py <MIN_CM> <MAX_CM> <REVERSE> <COM1> [COM2] [COM3] [COM4]
#
# Example: py -3.11 tfluna_multi_to_midi.py 0 250 normal COM3 COM8 COM9
#
# If no arguments given, the defaults below are used as fallback.

DEFAULT_PORTS      = ["COM3", "COM4"]   # fallback COM ports
DEFAULT_MIN_CM     = 0                  # fallback min distance (cm)
DEFAULT_MAX_CM     = 250                # fallback max distance (cm)
DEFAULT_REVERSE    = False              # fallback mapping direction

def parse_args(args):
    """Parse: <min_cm> <max_cm> <normal|reverse> <COM1> [COM2] ..."""
    if len(args) < 4:
        return DEFAULT_MIN_CM, DEFAULT_MAX_CM, DEFAULT_REVERSE, DEFAULT_PORTS
    min_cm  = int(args[0])
    max_cm  = int(args[1])
    reverse = args[2].lower() == "reverse"
    ports   = args[3:]
    return min_cm, max_cm, reverse, ports

MIN_DISTANCE_CM, MAX_DISTANCE_CM, REVERSE_MAPPING, _ports = \
    parse_args(sys.argv[1:]) if len(sys.argv) > 1 else \
    (DEFAULT_MIN_CM, DEFAULT_MAX_CM, DEFAULT_REVERSE, DEFAULT_PORTS)

def build_sensors(ports):
    return [{"name": f"Sensor {i+1}", "port": p, "cc": i+1}
            for i, p in enumerate(ports)]

SENSORS = build_sensors(_ports)

MIDI_PORT_NAME  = "TF-Luna"  # partial match against loopMIDI port name
MIDI_CHANNEL    = 0          # 0 = MIDI channel 1

BAUD_RATE       = 115200     # TF-Luna default -- don't change

DEADBAND        = 1          # minimum change before sending (reduces noise)
SEND_INTERVAL   = 0.02       # seconds between sends per sensor (50Hz)

# ── SHARED STATE ──────────────────────────────────────────────────────────────

# Shared MIDI output and lock
midi_lock   = threading.Lock()
midi_out    = None

# Live display values — updated by each sensor thread, printed by display thread
display_lock   = threading.Lock()
display_values = {}  # keyed by sensor name: {"dist": cm, "midi": 0-127, "active": bool}

# ── MIDI SETUP ────────────────────────────────────────────────────────────────

def find_midi_port(name):
    """Find loopMIDI port index by partial name match."""
    m = rtmidi.MidiOut()
    ports = m.get_ports()
    for i, port in enumerate(ports):
        if name.lower() in port.lower():
            return i, port, m
    return None, None, m

# ── SENSOR READER ─────────────────────────────────────────────────────────────

def read_tfluna(ser):
    """
    Read one distance frame from TF-Luna.
    Returns distance in centimeters, or None if frame is invalid.
    Frame: 9 bytes, header = 0x59 0x59, distance in bytes 2-3.
    """
    while True:
        if ser.read(1) == b'\x59':
            if ser.read(1) == b'\x59':
                break

    data = ser.read(7)
    if len(data) < 7:
        return None

    distance_cm = data[0] + data[1] * 256

    if distance_cm < 0 or distance_cm > 800:
        return None

    return distance_cm


def scale_to_midi(distance_cm, min_cm, max_cm, reverse=False):
    """Scale distance in cm to MIDI range 0-127.
    Normal:  min_cm -> 0,   max_cm -> 127
    Reverse: min_cm -> 127, max_cm -> 0
    """
    clamped    = max(min_cm, min(max_cm, distance_cm))
    normalized = (clamped - min_cm) / (max_cm - min_cm)
    if reverse:
        normalized = 1.0 - normalized
    return int(normalized * 127)

# ── SENSOR THREAD ─────────────────────────────────────────────────────────────

def run_sensor(sensor, stop_event):
    """
    Main loop for one sensor. Runs in its own thread.
    Reads distance and sends MIDI CC. Updates display_values dict.
    """
    name = sensor["name"]
    port = sensor["port"]
    cc   = sensor["cc"]

    with display_lock:
        display_values[name] = {"dist": 0, "midi": 0, "cc": cc, "active": False, "port": port}

    try:
        ser = serial.Serial(port, BAUD_RATE, timeout=1)
        with display_lock:
            display_values[name]["active"] = True
    except serial.SerialException as e:
        with display_lock:
            display_values[name]["active"] = False
        print(f"\n  {name} ERROR: Could not open {port} — {e}")
        return

    last_midi_value = -1
    last_send_time  = 0

    while not stop_event.is_set():
        distance = read_tfluna(ser)
        if distance is None:
            continue

        midi_value = scale_to_midi(distance, MIN_DISTANCE_CM, MAX_DISTANCE_CM, REVERSE_MAPPING)

        # Update display state
        with display_lock:
            display_values[name]["dist"] = distance
            display_values[name]["midi"] = midi_value

        # Send MIDI if changed enough and interval elapsed
        now = time.time()
        value_changed    = abs(midi_value - last_midi_value) > DEADBAND
        interval_elapsed = (now - last_send_time) >= SEND_INTERVAL

        if value_changed and interval_elapsed:
            with midi_lock:
                midi_out.send_message([0xB0 + MIDI_CHANNEL, cc, midi_value])
            last_midi_value = midi_value
            last_send_time  = now

    ser.close()

# ── DISPLAY THREAD ────────────────────────────────────────────────────────────

def run_display(sensors, stop_event):
    """
    Prints one line per sensor, updating in place at ~20Hz.
    Uses ANSI cursor movement to overwrite previous output.
    """
    n = len(sensors)
    # Print exactly n blank lines to reserve display space
    for _ in range(n):
        print()

    while not stop_event.is_set():
        with display_lock:
            lines = []
            for s in sensors:
                name = s["name"]
                if name not in display_values:
                    lines.append(f"  {name}: waiting...")
                    continue
                v = display_values[name]
                if not v["active"]:
                    lines.append(f"  {name}: waiting for port...")
                    continue
                dist = v["dist"]
                midi = v["midi"]
                cc   = v["cc"]
                bar  = "█" * int(midi / 10)
                lines.append(f"  {name}  CC{cc}: {midi:3d}  {dist:4d}cm  {bar:<13}")

        # Move cursor up exactly n lines to overwrite the reserved block
        print(f"\033[{n}A", end="", flush=True)
        for line in lines:
            # \033[2K clears the entire line before writing
            print(f"\033[2K\r{line}", flush=True)

        time.sleep(0.05)

# ── MAIN ──────────────────────────────────────────────────────────────────────

def main():
    global midi_out

    print("TF-Luna Multi-Sensor -> MIDI")
    print("----------------------------")

    # Find MIDI port
    port_index, port_name, midi_out = find_midi_port(MIDI_PORT_NAME)
    if port_index is None:
        print(f"\nERROR: Could not find MIDI port containing '{MIDI_PORT_NAME}'")
        print("Available ports:", rtmidi.MidiOut().get_ports())
        print("\nMake sure loopMIDI is running with a port named 'TF-Luna'")
        return

    midi_out.open_port(port_index)
    mapping_dir = "reverse (close=127, far=0)" if REVERSE_MAPPING else "normal (close=0, far=127)"
    print(f"MIDI port:    {port_name}")
    print(f"MIDI channel: {MIDI_CHANNEL + 1}")
    print(f"Range:        {MIN_DISTANCE_CM}cm - {MAX_DISTANCE_CM}cm")
    print(f"Mapping:      {mapping_dir}")
    print()
    print("Sensor map:")
    for s in SENSORS:
        print(f"  {s['name']} — {s['port']} -> CC{s['cc']}")
    print()
    print("Starting sensors...")
    print()

    stop_event = threading.Event()
    threads = []

    # Start sensor threads
    for sensor in SENSORS:
        t = threading.Thread(target=run_sensor, args=(sensor, stop_event))
        t.daemon = True
        t.start()
        threads.append(t)

    # Start display thread — small delay lets sensors open ports first
    time.sleep(0.5)
    d = threading.Thread(target=run_display, args=(SENSORS, stop_event))
    d.daemon = True
    d.start()

    print("Running. Press Ctrl+C to stop.\n")

    try:
        while True:
            time.sleep(0.1)
    except KeyboardInterrupt:
        print("\n\nStopping...")
        stop_event.set()
        for t in threads:
            t.join(timeout=2)
        print("Stopped.")
    finally:
        del midi_out


if __name__ == "__main__":
    main()
