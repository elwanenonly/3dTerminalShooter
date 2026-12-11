@echo off
title High-Res 3D Tactical CMD Shooter
if exist "%SystemRoot%\System32\conhost.exe" (
    "%SystemRoot%\System32\conhost.exe" python "%~dp0shooter.py" --hd %*
) else (
    python "%~dp0shooter.py" %*
)
