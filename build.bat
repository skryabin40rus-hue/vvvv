@echo off
chcp 65001 >nul
title KlipsaSkillMacro - build exe
echo [1/2] Installing dependencies...
pip install --upgrade pynput pillow pyinstaller
echo [2/2] Building KlipsaSkillMacro.exe ...
pyinstaller --onefile --windowed --icon=icon.ico --add-data "icon.png;." --name=KlipsaSkillMacro KlipsaSkillMacro.py
echo.
echo Done! Your exe is in the dist folder: dist\KlipsaSkillMacro.exe
pause
