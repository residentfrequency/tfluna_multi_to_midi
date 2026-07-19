@echo off
setlocal

REM Optional examples:
REM   py -3 "%~dp0tfluna_multi_to_midi.py" --list-ports
REM   py -3 "%~dp0tfluna_multi_to_midi.py" --min-cm 0 --max-cm 400 --reverse COM3 COM4

py -3 "%~dp0tfluna_multi_to_midi.py" %*
if errorlevel 1 pause
