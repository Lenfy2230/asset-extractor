@echo off
REM One-time setup: installs what City Asset Extractor needs and adds Start menu + desktop shortcuts.
REM Safe to run again to repair or update the add-ons. No admin rights needed.
cd /d "%~dp0"
echo Setting up City Asset Extractor...
if not exist ".venv\Scripts\python.exe" (
  py -3 -m venv .venv 2>nul || python -m venv .venv
)
if not exist ".venv\Scripts\python.exe" (
  echo.
  echo Python 3.10 or newer is needed. Install it from python.org ^(tick "Add to PATH"^), then run this again.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" -m pip install -q --disable-pip-version-check --upgrade pip
".venv\Scripts\python.exe" -m pip install -q --disable-pip-version-check -U -r requirements.txt
if errorlevel 1 (
  echo.
  echo Install failed - see the messages above.
  pause
  exit /b 1
)
echo Adding shortcuts...
".venv\Scripts\python.exe" -m cityx.shortcuts
echo.
echo Done! Open "City Asset Extractor" from your Start menu or desktop.
echo (For GLB conversion you also need Blender - free from blender.org.)
start "" ".venv\Scripts\pythonw.exe" "%~dp0City Asset Extractor.pyw"
timeout /t 5 >nul
