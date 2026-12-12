@echo off
setlocal

set "PLUGIN_DIR=%APPDATA%\OrcaSlicer\orca_plugins\filament_code_stamp.py"
if not exist "%PLUGIN_DIR%" mkdir "%PLUGIN_DIR%"

copy /Y "%~dp0filament_code_stamp.py" "%PLUGIN_DIR%\filament_code_stamp.py" >nul
if errorlevel 1 (
    echo [ERROR] Failed to copy plugin to %PLUGIN_DIR%
    exit /b 1
)

echo [OK] Installed Filament Code Stamp to:
echo      %PLUGIN_DIR%\filament_code_stamp.py
echo.
echo Restart OrcaSlicer (or reload plugins in Plugins Manager) to activate.
endlocal
