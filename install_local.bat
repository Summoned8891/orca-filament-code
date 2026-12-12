@echo off
setlocal

set "PLUGIN_DIR=%APPDATA%\OrcaSlicer\orca_plugins\filament_code_stamp.py"
if not exist "%PLUGIN_DIR%" mkdir "%PLUGIN_DIR%"

copy /Y "%~dp0filament_code_stamp.py" "%PLUGIN_DIR%\filament_code_stamp.py" >nul
if errorlevel 1 (
    echo [ERROR] Failed to copy entry script to %PLUGIN_DIR%
    exit /b 1
)

if exist "%PLUGIN_DIR%\orca_filament_code" rmdir /S /Q "%PLUGIN_DIR%\orca_filament_code"
xcopy /E /I /Y /Q "%~dp0orca_filament_code" "%PLUGIN_DIR%\orca_filament_code" >nul
if errorlevel 1 (
    echo [ERROR] Failed to copy orca_filament_code package to %PLUGIN_DIR%
    exit /b 1
)

echo [OK] Installed Filament Code Stamp to:
echo      %PLUGIN_DIR%
echo.
echo Restart OrcaSlicer to activate the updated plugin.
endlocal
