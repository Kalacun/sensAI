# sensAI on STM32F411 Discovery

This firmware streams the two sensors used by the existing classifier over the board's USB data port. The Discovery board tested on 17 December 2026 already has it installed. It boots from flash after power cycling. No button or start command is needed. The program does not implement SD logging, file management, microphone or magnetometer capture.

## Live demonstration on Aleksander’s Mac

1. Plug in both cables as tested. The ST-LINK cable handles programming and power. The USB OTG FS cable carries the sensor stream. Close Recorder and other serial monitors before connecting the web app.
2. Open http://127.0.0.1:5050/health. If the sensAI server already reports `model_loaded` as true, reuse it. Otherwise start it in a terminal and keep the terminal open.

```bash
cd /Users/aleks/faks/grafika/projekt/sensAI
venv/bin/python webapp/server.py --http-port 5050
```

3. Open http://127.0.0.1:5050/ in a browser with WebGL and internet access for the JavaScript libraries. Refresh with Cmd+Shift+R after changing the web code. Select **Custom Mode → Live Serial**. Check **SERVER OK**, click **Scan** if needed, select **sensAI IMUstream** at 115200 and click **Connect STM32**. The tested device was `/dev/cu.usbmodem207F358650471`. Port names can change. Avoid the Mac debug console.
4. Show **RX FRAMES** increasing and the **Sensor Feed** updating. Leave the board still for two seconds. Gently tilt it to show the acceleration axes changing, then turn it to show the gyroscope. The browser receives roughly 20 updates per second. The server counts about 100 samples per second. Its rolling buffer stops growing at 300, while **samples_received** keeps increasing.
5. Select **JAB** as the expected move. With the board secured in the training orientation and slack in both cables, demonstrate a short, controlled motion in free space. Pause between attempts. Avoid impact or swinging a loose board. Slow tilt alone may never trigger classification. The detector waits for motion and enough samples on both sides of the peak.
6. Show the detected class, spectrograms, confidence, log and corresponding 3D animation. The expected class is the comparison target. The detected class chooses the clip. CORRECT requires a class match with confidence of at least 50%. This measures agreement with the target, not boxing technique. Clicking the 3D bag triggers a manual demonstration and adds a synthetic result. Avoid it during the live test.
7. Click **Disconnect** before unplugging or opening another serial program. Stop a terminal-launched server with Ctrl+C.

### Rehearsal and fallback

Use **Upload .bin** and choose `training/data/JAB/Single/LOGMARKOJAB20260425_170729_raw.bin`. Select JAB and **Decode + Analyse**, then repeat with HOOK. The file analysis returned one JAB at 3.65 s and 73% confidence with opposite verdicts. This checks file processing separately from live motion. For a separate animation demonstration, click the bag after choosing a punch. Label that action as manual.

To simulate the serial path on macOS, disconnect the board in the app. In one terminal run `venv/bin/python simulate_board.py` from the repository root. Read its virtual port name. Start a separate server in another terminal with `venv/bin/python webapp/server.py --http-port 5051 --port /dev/ttysXXX`, substituting the printed port. Open http://127.0.0.1:5051/ and select Custom Mode. Do not reconnect to a physical board in that window. Type `j` then Enter in the simulator for a random JAB recording. Results vary. Stop the second server with Ctrl+C, then quit the simulator with `q`.

### Troubleshooting

- If no board appears, check the USB OTG data cable and run `venv/bin/python -m serial.tools.list_ports -v`. The current firmware identifies itself as sensAI IMUstream. The identifier 0483:5740 alone does not establish protocol compatibility.
- If the port opens but no packets arrive, check **samples_received** twice at http://127.0.0.1:5050/health. Green means sensor initialization succeeded, red signals a sensor error and blue indicates a successful USB send. Select the right port and close competing programs.
- If the feed updates but no punch is classified, the serial transport is working. Check sensor orientation and the motion threshold. Review the saved example before changing the classifier. The app expects one-second windows and suppresses detections less than 50 samples apart.
- For a fresh Python environment use Python 3.13, `python3.13 -m venv venv` and `venv/bin/python -m pip install -r webapp/requirements.txt pytest` from the repository root.

## Implementation and verification

The firmware targets MB1115 with 8 MHz HSE, SPI gyroscope on PA5/6/7 and PE3, accelerometer on PB6/PB9, and USB on PA11/12. See the [ST board schematic](https://www.st.com/resource/en/schematic_pack/mb1115-f411ve-c01_schematic.pdf). The USB CDC port streams when the host asserts DTR. The course device identity is for local lab use.

Each packet starts with FF FF 00. The escaped payload contains a millisecond timestamp, length, sensor chunks and a little-endian CRC16 with initial value FFFF and polynomial A001. The length fields encode byte counts minus one. The firmware sends raw gyro XYZ every 10 ms and raw accelerometer XYZ every fourth packet. This follows the framing consumed by training/decode_logger_data.py and simulate_board.py. The app keeps the historical classifier scaling and converts the new board’s acceleration to nominal m/s² for display. Sensor readings are not individually calibrated.

The physical board produced 299 valid complete packets and 75 accelerometer samples over a three-second capture. The actual web app received over 7,000 samples in a longer test. A separate serial replay using the saved JAB recording produced one JAB at 94% confidence. File and live inference use different preprocessing windows. A new physical punch still needs a hands-on test.

## Rebuild only when changing firmware

Use GNU Arm Embedded GCC, Make, Git, Python 3 and ST-LINK tools. From the repository root run `make -C firmware`. The Makefile builds [libopencm3](https://github.com/libopencm3/libopencm3/tree/a3977e14519e4cff8d1feb96445655465797908b) in the ignored .run directory. Preserve that library’s license and corresponding source when redistributing firmware. The generated image is firmware/build/sensai.bin.

Only reprogram the intended Discovery board. Disconnect serial clients, confirm the probe using `st-info --probe` and back up any newer work to a fresh filename before replacing it. This command targets the original test board specifically.

```bash
st-flash --serial 38FF7006304E4B3034451743 --reset write firmware/build/sensai.bin 0x08000000
```

The previous 512 KiB main-flash image is stored privately in the sibling board-backup folder. See its RESTORE.md. Do not commit the backup.
