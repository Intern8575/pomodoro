@echo off
rem Launch the Pomodoro timer without a console window
cd /d "%~dp0"
start "" pythonw "%~dp0pomodoro.py"
