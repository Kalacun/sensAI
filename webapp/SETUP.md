# sensAI Setup

## Install
Run these commands from the repository root in an activated Python 3.10+ virtual environment.
```bash
python -m pip install -r webapp/requirements.txt
```

## Run
```bash
python webapp/server.py
```
Then open [http://127.0.0.1:5000](http://127.0.0.1:5000) in a browser. **SERVER OK** should go green. Open the page through the server so its scripts and API share the same origin. CDN scripts/fonts require internet access.

Bundled DilatedCNN weights and `training/dataset.npz` are required and loaded by default. `--model TinyCNN` selects the matching bundled weights; for a newly trained model pass both `--weights` and its matching `--dataset`.

## Connect STM32
1. Plug in via USB
2. Click **↺ Scan** → select your port → **Connect STM32**

STM32 must output the binary logger protocol: `0xFF 0xFF` sync, direction byte,
byte-stuffed payload, sensor chunks and CRC16, normally at 115200 baud.
See [the decoder](../training/decode_logger_data.py). Firmware is not included.
Alternatively start with `--port COM3` (Windows) or `--port /dev/ttyACM0` (Linux);
this already connects, so do not click Connect again. `--list-ports` lists devices.

Without hardware, use **Upload .bin** with a file from `training/data/`.
The optional `python simulate_board.py` creates a virtual serial port on macOS/Linux;
pass its printed path via `--port` (it may not appear in Scan).

CORRECT/WRONG reports a match to the selected punch type at ≥50% confidence.
It does not assess boxing technique. Live preprocessing uses a shorter context
than offline training; live accuracy needs hardware validation.

## Auto-start on login

**Windows** — run once in PowerShell:
```powershell
$action = New-ScheduledTaskAction -Execute "python" -Argument "C:\path\to\server.py" -WorkingDirectory "C:\path\to\project"
$trigger = New-ScheduledTaskTrigger -AtLogOn
Register-ScheduledTask -TaskName "sensAI" -Action $action -Trigger $trigger
```

**macOS/Linux:** use a user-managed launchd/systemd service, or the optional
[local deployment script](../deploy/README.md). Starting a server from every shell
startup file can create competing instances.

This server is a local, single-session demo without authentication. Keep the default
loopback binding; public repository availability does not make it a public hosting service.

## Check it's working
Open `http://127.0.0.1:5000/health` — should return `"model_loaded": true`.
