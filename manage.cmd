@echo off
setlocal
where python >nul 2>nul
if errorlevel 1 goto try_py
python "%~dp0tools\arke_custom.py" %*
exit /b %errorlevel%
:try_py
where py >nul 2>nul
if errorlevel 1 goto no_python
py -3 "%~dp0tools\arke_custom.py" %*
exit /b %errorlevel%
:no_python
echo Python 3 was not found. Install Python 3 or run: python tools\arke_custom.py
exit /b 1