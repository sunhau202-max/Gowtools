@echo off
cd /d "%~dp0"
python gow_tool.py
if errorlevel 1 pause
