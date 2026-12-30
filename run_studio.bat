@echo off
title Totopia Asset Studio
cd /d "%~dp0"
echo ======================================================
echo             TOTOPIA ASSET STUDIO (PySide6)
echo   3D Viewer, Audio Player, Textures and Extractor
echo ======================================================
echo.
echo Starting Totopia Asset Studio...
python studio.py
if %ERRORLEVEL% NEQ 0 (
    echo.
    echo Failed to launch Totopia Asset Studio.
    echo Press any key to exit...
    pause >nul
)
