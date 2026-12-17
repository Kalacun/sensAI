# sensAI Setup

## Install
```bash
pip install -r requirements.txt
```

## Run
```bash
python server.py --http-port 5050
```
Then open http://127.0.0.1:5050/ in Chrome. **SERVER OK** should go green.

## Connect STM32
1. Plug in via USB
2. Click **↺ Scan** → select your port → **Connect STM32**

Select **sensAI IMUstream** at 115200. The app expects CRC16-framed binary USB CDC packets. See [the Discovery board demo guide](../firmware/README.md).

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
Open `http://127.0.0.1:5050/health` — should return `"model_loaded": true`.
