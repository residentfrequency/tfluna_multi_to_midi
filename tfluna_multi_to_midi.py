#!/usr/bin/env python3
"""Convert distance readings from multiple TF-Luna sensors to MIDI CC."""

from __future__ import annotations

import argparse
import sys
import threading
import time
from dataclasses import dataclass
from typing import Sequence

import rtmidi
import serial
from serial.tools import list_ports


BAUD_RATE = 115_200
TF_LUNA_HEADER = b"\x59\x59"
TF_LUNA_FRAME_LENGTH = 9
USB_UART_VIDS = {0x1A86, 0x10C4}  # CH340/CH341 and CP210x


@dataclass(frozen=True)
class Config:
    ports: list[str]
    min_cm: int
    max_cm: int
    reverse: bool
    midi_port: str
    virtual_midi: bool
    midi_channel: int
    first_cc: int
    deadband: int
    send_interval: float


def available_serial_ports() -> list:
    """Return serial ports in stable device-name order."""
    return sorted(list_ports.comports(), key=lambda port: port.device)


def auto_detect_sensor_ports() -> list[str]:
    """Find likely TF-Luna USB-UART adapters by common vendor IDs."""
    devices: list[str] = []
    seen_hardware: set[tuple] = set()
    for port in available_serial_ports():
        if port.vid not in USB_UART_VIDS:
            continue
        # Some macOS driver combinations expose two names for one adapter.
        identity = (port.vid, port.pid, port.location or port.serial_number or port.device)
        if identity not in seen_hardware:
            seen_hardware.add(identity)
            devices.append(port.device)
    return devices


def describe_serial_ports() -> str:
    ports = available_serial_ports()
    if not ports:
        return "  No serial ports found."
    return "\n".join(
        f"  {port.device:<28} {port.description or 'Unknown device'}"
        f" (VID:PID {port.vid:04X}:{port.pid:04X})"
        if port.vid is not None and port.pid is not None
        else f"  {port.device:<28} {port.description or 'Unknown device'}"
        for port in ports
    )


def available_midi_ports() -> list[str]:
    midi = rtmidi.MidiOut()
    try:
        return midi.get_ports()
    finally:
        del midi


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Read TF-Luna distance sensors and send each as a MIDI CC.",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    parser.add_argument(
        "ports",
        nargs="*",
        metavar="SERIAL_PORT",
        help="sensor ports (auto-detects CH340/CP210x adapters when omitted)",
    )
    parser.add_argument("--min-cm", type=int, default=0, help="distance mapped to the low MIDI value")
    parser.add_argument("--max-cm", type=int, default=400, help="distance mapped to the high MIDI value")
    parser.add_argument("--reverse", action="store_true", help="map near to 127 and far to 0")
    parser.add_argument("--midi-port", default="TF-Luna", help="partial name of an existing MIDI output")
    parser.add_argument(
        "--virtual-midi",
        action="store_true",
        help="create a virtual MIDI output (macOS/Linux; not supported by Windows WinMM)",
    )
    parser.add_argument("--midi-channel", type=int, default=1, choices=range(1, 17), metavar="1-16")
    parser.add_argument("--first-cc", type=int, default=1, choices=range(128), metavar="0-127")
    parser.add_argument("--deadband", type=int, default=1, choices=range(128), metavar="0-127")
    parser.add_argument("--send-interval", type=float, default=0.02, help="minimum seconds between messages")
    parser.add_argument("--list-ports", action="store_true", help="list serial and MIDI ports, then exit")
    return parser


def parse_config(argv: Sequence[str]) -> tuple[Config | None, bool]:
    args = build_parser().parse_args(argv)
    if args.min_cm >= args.max_cm:
        raise ValueError("--min-cm must be less than --max-cm")
    if args.send_interval < 0:
        raise ValueError("--send-interval cannot be negative")

    ports = list(dict.fromkeys(args.ports or auto_detect_sensor_ports()))
    if not args.list_ports and not ports:
        raise ValueError("no likely sensor ports found; pass serial ports explicitly or use --list-ports")
    if args.first_cc + len(ports) > 128:
        raise ValueError("the sensor count would assign a MIDI CC above 127")

    return Config(
        ports=ports,
        min_cm=args.min_cm,
        max_cm=args.max_cm,
        reverse=args.reverse,
        midi_port=args.midi_port,
        virtual_midi=args.virtual_midi,
        midi_channel=args.midi_channel,
        first_cc=args.first_cc,
        deadband=args.deadband,
        send_interval=args.send_interval,
    ), args.list_ports


def read_tfluna(ser: serial.Serial) -> int | None:
    """Read and validate one 9-byte TF-Luna frame."""
    first = ser.read(1)
    while first:
        if first == TF_LUNA_HEADER[:1] and ser.read(1) == TF_LUNA_HEADER[1:]:
            payload = ser.read(TF_LUNA_FRAME_LENGTH - 2)
            if len(payload) != TF_LUNA_FRAME_LENGTH - 2:
                return None
            frame = TF_LUNA_HEADER + payload
            if sum(frame[:8]) & 0xFF != frame[8]:
                return None
            distance_cm = frame[2] | (frame[3] << 8)
            return distance_cm if 0 <= distance_cm <= 800 else None
        first = ser.read(1)
    return None


def scale_to_midi(distance_cm: int, min_cm: int, max_cm: int, reverse: bool = False) -> int:
    """Scale and clamp a distance to the MIDI range 0-127."""
    clamped = max(min_cm, min(max_cm, distance_cm))
    normalized = (clamped - min_cm) / (max_cm - min_cm)
    if reverse:
        normalized = 1.0 - normalized
    return round(normalized * 127)


def open_midi(config: Config):
    midi = rtmidi.MidiOut()
    if config.virtual_midi:
        try:
            midi.open_virtual_port(config.midi_port)
        except (RuntimeError, rtmidi.SystemError) as exc:
            raise RuntimeError(
                "could not create a virtual MIDI port; on Windows, create one with "
                "loopMIDI and run without --virtual-midi"
            ) from exc
        return midi, f"{config.midi_port} (virtual)"

    ports = midi.get_ports()
    match = next(
        ((index, name) for index, name in enumerate(ports) if config.midi_port.lower() in name.lower()),
        None,
    )
    if match is None:
        raise RuntimeError(
            f"no MIDI port contains {config.midi_port!r}; available ports: {ports or 'none'}"
        )
    index, name = match
    midi.open_port(index)
    return midi, name


def run_sensor(
    name: str,
    port: str,
    cc: int,
    config: Config,
    midi_out,
    midi_lock: threading.Lock,
    display: dict,
    display_lock: threading.Lock,
    stop_event: threading.Event,
) -> None:
    with display_lock:
        display[name] = {"port": port, "cc": cc, "active": False, "distance": 0, "midi": 0}

    try:
        ser = serial.Serial(port, BAUD_RATE, timeout=1)
    except serial.SerialException as exc:
        print(f"\n{name}: could not open {port}: {exc}", file=sys.stderr)
        return

    with display_lock:
        display[name]["active"] = True

    last_value = -1
    last_send = 0.0
    try:
        while not stop_event.is_set():
            distance = read_tfluna(ser)
            if distance is None:
                continue
            value = scale_to_midi(distance, config.min_cm, config.max_cm, config.reverse)
            with display_lock:
                display[name].update(distance=distance, midi=value)

            now = time.monotonic()
            if abs(value - last_value) > config.deadband and now - last_send >= config.send_interval:
                with midi_lock:
                    midi_out.send_message([0xB0 + config.midi_channel - 1, cc, value])
                last_value, last_send = value, now
    finally:
        ser.close()


def run_display(sensors: list[tuple[str, str, int]], display: dict, lock, stop_event) -> None:
    count = len(sensors)
    print("\n" * count, end="")
    while not stop_event.wait(0.05):
        with lock:
            lines = []
            for name, port, cc in sensors:
                state = display.get(name)
                if not state or not state["active"]:
                    lines.append(f"  {name} ({port}, CC{cc}): waiting...")
                else:
                    bar = "█" * (state["midi"] // 10)
                    lines.append(
                        f"  {name}  CC{cc}: {state['midi']:3d}  "
                        f"{state['distance']:4d}cm  {bar:<13}"
                    )
        print(f"\033[{count}A", end="")
        for line in lines:
            print(f"\033[2K\r{line}")


def print_ports() -> None:
    print("Serial ports:")
    print(describe_serial_ports())
    print("\nMIDI output ports:")
    midi_ports = available_midi_ports()
    print("\n".join(f"  {name}" for name in midi_ports) if midi_ports else "  No MIDI ports found.")


def main(argv: Sequence[str] | None = None) -> int:
    try:
        config, list_only = parse_config(sys.argv[1:] if argv is None else argv)
        if list_only:
            print_ports()
            return 0
        assert config is not None
        midi_out, midi_name = open_midi(config)
    except (ValueError, RuntimeError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2

    sensors = [
        (f"Sensor {index + 1}", port, config.first_cc + index)
        for index, port in enumerate(config.ports)
    ]
    print("TF-Luna Multi-Sensor -> MIDI")
    print(f"MIDI output: {midi_name} (channel {config.midi_channel})")
    print(f"Range: {config.min_cm}-{config.max_cm}cm ({'reverse' if config.reverse else 'normal'})")
    for name, port, cc in sensors:
        print(f"  {name}: {port} -> CC{cc}")
    print("\nRunning. Press Ctrl+C to stop.")

    midi_lock = threading.Lock()
    display_lock = threading.Lock()
    display: dict = {}
    stop_event = threading.Event()
    threads = [
        threading.Thread(
            target=run_sensor,
            args=(name, port, cc, config, midi_out, midi_lock, display, display_lock, stop_event),
            daemon=True,
        )
        for name, port, cc in sensors
    ]
    for thread in threads:
        thread.start()
    display_thread = threading.Thread(
        target=run_display,
        args=(sensors, display, display_lock, stop_event),
        daemon=True,
    )
    display_thread.start()

    try:
        while True:
            time.sleep(0.2)
    except KeyboardInterrupt:
        print("\nStopping...")
    finally:
        stop_event.set()
        for thread in threads:
            thread.join(timeout=2)
        midi_out.close_port()
        del midi_out
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
