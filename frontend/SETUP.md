# sensAI Setup

## Install
```bash
pip install -r requirements.txt
```

## Run
```bash
python server.py
```
Then open `index.html` in Chrome. **SERVER OK** should go green.

## Connect STM32
1. Plug in via USB
2. Click **↺ Scan** → select your port → **Connect STM32**

STM32 must output: `ax,ay,az,gx,gy,gz\n` at 115200 baud.

## Auto-start on login

**Windows** — run once in PowerShell:
```powershell
$action = New-ScheduledTaskAction -Execute "python" -Argument "C:\path\to\server.py" -WorkingDirectory "C:\path\to\project"
$trigger = New-ScheduledTaskTrigger -AtLogOn
Register-ScheduledTask -TaskName "sensAI" -Action $action -Trigger $trigger
```

**macOS/Linux:**
```bash
# add to ~/.bashrc or ~/.zshrc
python /path/to/server.py &
```
Or use launchd / systemd for a proper background service.

## Check it's working
Open `http://127.0.0.1:5000/health` — should return `"model_loaded": true`.
