@echo off
setlocal
rem Double-click this file. No environment activation or CLI knowledge is needed.
if exist "%~dp0.venv\Scripts\python.exe" (
    set GUI_PYTHON="%~dp0.venv\Scripts\python.exe"
    goto launch
)
for %%V in (3.13 3.12 3.11) do (
    py -%%V -c "import sys; sys.exit(not ((3, 11) <= sys.version_info[:2] < (3, 14)))" >nul 2>&1
    if not errorlevel 1 (
        set "GUI_PYTHON=py -%%V"
        goto launch
    )
)
python -c "import sys; sys.exit(not ((3, 11) <= sys.version_info[:2] < (3, 14)))" >nul 2>&1
if not errorlevel 1 (
    set "GUI_PYTHON=python"
    goto launch
)
echo Python 3.11, 3.12 or 3.13 is required.
echo Install Python with Tcl/Tk and the Python launcher enabled, then double-click this file again.
echo Download: https://www.python.org/downloads/
pause
exit /b 1

:launch
%GUI_PYTHON% "%~dp0start_gui.py" %*
set "GUI_EXIT_CODE=%ERRORLEVEL%"
if not "%GUI_EXIT_CODE%"=="0" (
    echo.
    echo Setup or startup failed. Please read the message above.
    pause
)
exit /b %GUI_EXIT_CODE%
