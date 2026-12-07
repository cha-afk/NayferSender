@echo off
echo Building NayferSender.exe ...
echo.

python -m PyInstaller --noconfirm --onefile --console ^
    --name NayferSender ^
    --icon static\img\logo.ico ^
    --add-data "templates;templates" ^
    --add-data "static\css;static\css" ^
    --add-data "static\js;static\js" ^
    --add-data "static\img;static\img" ^
    --hidden-import flask ^
    launcher.py

echo.
if exist dist\NayferSender.exe (
    echo Build successful!
    echo Output: dist\NayferSender.exe
    echo.
    echo To distribute: copy NayferSender.exe to any folder.
    echo Users just double-click it and the app opens in their browser.
) else (
    echo Build failed. Check the output above for errors.
)
pause
