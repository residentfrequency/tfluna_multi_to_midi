@echo off
REM ═════════════════════════════════════════════════════════════════
REM  TF-Luna Multi-Sensor -> MIDI
REM  Edit the settings below to match your setup.
REM  Open Device Manager > Ports (COM & LPT) to find COM ports.
REM ═════════════════════════════════════════════════════════════════

REM  ── DISTANCE RANGE ────────────────────────────────────────────
REM  MIN_CM: closest distance to track (cm). Anything closer is clamped to MIDI 0 (or 127 if reversed).
REM  MAX_CM: farthest distance to track (cm). Anything farther is clamped to MIDI 127 (or 0 if reversed).

set MIN_CM=0
set MAX_CM=400

REM  ── MAPPING DIRECTION ─────────────────────────────────────────
REM  normal  = close object -> MIDI 0,   far object -> MIDI 127
REM  reverse = close object -> MIDI 127, far object -> MIDI 0

set MAPPING=reverse

REM  ── COM PORTS ─────────────────────────────────────────────────
REM  Add or remove ports as needed (1 to 4 sensors supported).
REM  Comment out a line with REM to disable that sensor.

set PORT1=COM3
set PORT2=COM10
set PORT3=COM4
REM set PORT4=COM10

REM  ── SCRIPT LOCATION ───────────────────────────────────────────
REM  %~dp0 means "same folder as this batch file" -- usually no need to change this.

set SCRIPT=%~dp0tfluna_multi_to_midi.py

REM  ── BUILD PORT LIST ───────────────────────────────────────────

set PORTS=%PORT1%
if defined PORT2 set PORTS=%PORTS% %PORT2%
if defined PORT3 set PORTS=%PORTS% %PORT3%
if defined PORT4 set PORTS=%PORTS% %PORT4%

REM  ── LAUNCH ────────────────────────────────────────────────────

echo TF-Luna MIDI starting...
echo   Range:   %MIN_CM%cm to %MAX_CM%cm
echo   Mapping: %MAPPING%
echo   Ports:   %PORTS%
echo.

py -3.11 "%SCRIPT%" %MIN_CM% %MAX_CM% %MAPPING% %PORTS%

REM  Keep window open if script exits with an error
if %ERRORLEVEL% NEQ 0 (
    echo.
    echo Script exited with error. Press any key to close.
    pause > nul
)
