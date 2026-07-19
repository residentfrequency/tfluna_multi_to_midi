# TF-Luna Multi-Sensor to MIDI

Read one or more Benewake TF-Luna LiDAR sensors through USB serial adapters and
map their distance readings to MIDI continuous-controller (CC) messages. Each
sensor gets its own CC number.

The script supports macOS and Windows and can automatically discover common
CH340/CH341 and CP210x USB-UART adapters.

## Requirements

- Python 3.10-3.12 (Python 3.12 recommended; `python-rtmidi` does not yet ship
  wheels for every newer Python/platform combination)
- One USB-UART adapter per TF-Luna sensor
- A MIDI destination:
  - **macOS:** a virtual port created by this script, or an IAC Driver bus
  - **Windows:** a loopMIDI port

## Install

Clone the repository, open a terminal in it, and create a virtual environment:

### macOS

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
```

### Windows (PowerShell)

```powershell
py -3 -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
```

## Find your ports

Connect the sensors and run:

```bash
python tfluna_multi_to_midi.py --list-ports
```

Typical serial names are `COM3` on Windows and
`/dev/cu.usbserial-11320` on macOS.

## macOS

The simplest setup creates a CoreMIDI virtual output directly:

```bash
python tfluna_multi_to_midi.py --virtual-midi
```

Select the resulting `TF-Luna` input in Ableton Live or another MIDI program.
If the program does not show dynamically created virtual ports, open **Audio
MIDI Setup**, choose **Window > Show MIDI Studio**, open **IAC Driver**, enable
**Device is online**, and then run:

```bash
python tfluna_multi_to_midi.py --midi-port "IAC"
```

## Windows

1. Install [loopMIDI](https://www.tobias-erichsen.de/software/loopmidi.html).
2. Create a loopMIDI port named `TF-Luna`.
3. Run `tfluna_multi_to_midi.bat`, or use Python directly:

```powershell
python tfluna_multi_to_midi.py
```

Enable `TF-Luna` as a MIDI input in your music software.

## Usage

With no serial arguments, the script auto-detects common CH340/CH341 and CP210x
adapters. Pass ports explicitly if you need to choose or order the sensors:

```bash
python tfluna_multi_to_midi.py --virtual-midi \
  /dev/cu.usbserial-11320 /dev/cu.usbserial-11330
```

Windows example:

```powershell
python tfluna_multi_to_midi.py --min-cm 20 --max-cm 400 --reverse COM3 COM4
```

Each sensor maps to consecutive CC numbers starting at CC1. Useful options:

```text
--min-cm N          nearest mapped distance (default: 0)
--max-cm N          farthest mapped distance (default: 400)
--reverse           near = 127 and far = 0
--midi-port NAME    partial MIDI port name (default: TF-Luna)
--virtual-midi      create a virtual output on macOS/Linux
--midi-channel N    MIDI channel 1-16 (default: 1)
--first-cc N        first controller number (default: 1)
--list-ports        show serial and MIDI ports
```

Run `python tfluna_multi_to_midi.py --help` for every option.

## Hardware notes

TF-Luna uses 115200 baud by default. The reader validates the sensor's 9-byte
frames and checksum before sending MIDI. Confirm the voltage and UART wiring for
your particular USB adapter before powering the sensor.

## License

[MIT](LICENSE)
