@echo off
rem Double-click to open the app. Only this computer can access it.
rem To serve other computers on the LAN, change the address to 0.0.0.0 after adding login.
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe (
  python -m venv .venv
  .venv\Scripts\python.exe -m pip install -r requirements.txt
)
.venv\Scripts\python.exe -m streamlit run app\streamlit_app.py --server.address localhost --server.port 8501
pause
