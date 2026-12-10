@echo off
rem Kurulum (Windows): proje klasorunde sanal ortam (.venv) olusturur ve
rem bagimliliklari kurar. Sisteme global hicbir sey kurmaz.
rem   kurulum.bat
setlocal
cd /d "%~dp0"

set "PY="
where py >nul 2>nul
if not errorlevel 1 (
    py -3 -c "import sys; sys.exit(sys.version_info < (3, 10))" >nul 2>nul
    if not errorlevel 1 set "PY=py -3"
)
if not defined PY (
    where python >nul 2>nul
    if not errorlevel 1 (
        python -c "import sys; sys.exit(sys.version_info < (3, 10))" >nul 2>nul
        if not errorlevel 1 set "PY=python"
    )
)
if not defined PY (
    echo Python 3.10 veya ustu bulunamadi. https://www.python.org/downloads/ adresinden kur
    echo ^(kurulumda "Add python.exe to PATH" kutusunu isaretle^), sonra tekrar calistir.
    exit /b 1
)
%PY% --version

if not exist .venv\Scripts\python.exe (
    echo Sanal ortam olusturuluyor ^(.venv^)...
    %PY% -m venv .venv || exit /b 1
)
echo Bagimliliklar kuruluyor ^(requirements.txt^)...
.venv\Scripts\python.exe -m pip install --quiet --disable-pip-version-check -r requirements.txt || exit /b 1

.venv\Scripts\python.exe -m unittest discover -s tests >nul 2>nul
if errorlevel 1 (
    echo UYARI: testler gecmedi. Ayrinti: .venv\Scripts\python.exe -m unittest discover -s tests -v
) else (
    echo Testler gecti.
)

if exist config.yaml goto done
echo.
set /p "ans=config.yaml yok. Simdi sihirbazla olusturulsun mu? [E/h] "
if /i "%ans%"=="h" goto skip
if /i "%ans%"=="n" goto skip
.venv\Scripts\python.exe ayarla.py
goto done
:skip
echo Sonra: .venv\Scripts\python.exe ayarla.py
:done
echo.
echo Kurulum tamam. Kullanim:
echo   .venv\Scripts\python.exe main.py --dry-run   ^(kac istek atilacak^)
echo   .venv\Scripts\python.exe main.py --mini      ^(kucuk deneme taramasi^)
echo   .venv\Scripts\python.exe main.py             ^(tam tarama^)
echo   .venv\Scripts\python.exe zamanla.py          ^(her gun otomatik calistir^)
endlocal
