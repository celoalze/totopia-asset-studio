@echo off
title Totopia Asset Extractor
cd /d "%~dp0"
echo ======================================================
echo             TOTOPIA ASSET EXTRACTOR
echo ======================================================
echo.
echo Starting graphical interface (GUI)...
python gui.py
if %ERRORLEVEL% NEQ 0 (
    echo.
    echo Failed to launch the graphical interface.
    echo Press any key to exit...
    pause >nul
)
