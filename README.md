# sensAI

Asistent za prepoznavo boksarskih udarcev iz senzorskih podatkov (gyro, accel, mag) z STM32 loggerja.

## Struktura repozitorija

- `recorder/` – Python aplikacija za zajem podatkov preko serijske povezave
- `training/` – skripte za predprocesiranje, treniranje in evalvacijo modelov (PyTorch)
- `webapp/` – spletni vmesnik za demo in inferenco v živo
- `tests/` – unit testi (pytest)
- `.github/workflows/` – konfiguracija CI/CD

Več o pipeline-u podatki → model: [training/EXPLANATIONS.md](training/EXPLANATIONS.md).
Navodila za uporabnike: [docs/namestitev.md](docs/namestitev.md).

## Veje (Gitflow)

Repozitorij sledi modelu Gitflow:

- `master` – glavna veja
- `dev` – razvojna veja, sem se mergajo dokončane funkcionalnosti
- `release` – produkcijska veja, stabilna izdaja
- `feature/*` – posamezne funkcionalnosti, vejajo se iz `dev`

Tok: `feature/* → dev → master → release`.

## Zagon

Ukaze izvajajte iz korena repozitorija (Python 3.10 ali novejši):

```bash
python3 -m venv .venv
source .venv/bin/activate  # Windows PowerShell: .venv\Scripts\Activate.ps1
python -m pip install -r webapp/requirements.txt
```

Spletni vmesnik uporablja React, Babel, Socket.IO in pisave s CDN, zato za
prvi prikaz potrebuje internetno povezavo. STM32 firmware ni priložen;
pričakovan je binarni protokol loggerja, opisan v dokumentaciji pipeline-a.


### Recorder

```
python -m pip install -r recorder/requirements.txt
python recorder/recorder_ui.py --port /dev/ttyACM0  # Windows npr. COM3
```

Recorder potrebuje tudi Tkinter (`python -m tkinter` za preverjanje). Posnetke
shrani v `recorder/captured_data/<Udarec>/<correct|incorrect>/`.

### Treniranje

```
python -m pip install -r training/requirements.txt
python training/train_move.py --dataset training/dataset.npz --out-dir training/runs/new
```

Za nove posnetke najprej pripravite ločen nabor (obstoječi modeli potrebujejo
skaler iz pripadajočega `dataset.npz`):

```bash
python training/decode_logger_data.py recorder/captured_data
python training/prepare_dataset.py --data-root recorder/captured_data --out training/dataset-new.npz
# Za učenje tega nabora uporabite --dataset training/dataset-new.npz.
```

Za delitev train/val potrebujete več posnetkov iste vrste in pravilnosti.
Izhod učenja so uteži `.pt`, metrike in grafi; izvoz za STM32/ONNX ni implementiran.
Spektrogrami so ločen prikaz podatkov, modeli uporabljajo 1D okna.

### Spletni vmesnik

```bash
python webapp/server.py
```

Odprite [http://127.0.0.1:5000](http://127.0.0.1:5000). Privzeto se naloži
priloženi DilatedCNN in njegov skaler iz `training/dataset.npz`; učenje za demo
ni potrebno. Brez ploščice izberite **Upload .bin** in posnetek iz `training/data/`.
Za priklop uporabite **Scan → Connect STM32** ali argument `--port`.
Podrobnosti: [webapp/SETUP.md](webapp/SETUP.md).

**CORRECT/WRONG** pomeni ujemanje prepoznane vrste z zahtevano (prag 50 %),
ne ocene tehnike udarca. Model za pravilnost izvedbe še ni naučen.

### Testi

```bash
python -m pip install -r requirements-dev.txt
python -m pytest tests/ -v
node --test tests/test_frontend.cjs  # Node.js 22+, preverjanje podatkov za prikaz
```

Testi uporabljajo sintetične pakete in priložene uteži; ne potrebujejo STM32.
Za minimalne teste brez spletnih odvisnosti zadoščajo `numpy scipy pytest`;
takrat se testi strežnika, serijske povezave in PyTorcha preskočijo.

## CI/CD

Unit testi se izvajajo avtomatsko ob potrditvah v `dev` in `master` (`.github/workflows/ci.yml`).
Integracijski testi tečejo tudi na `release` in ob zahtevkih za vključitev sprememb
(`.github/workflows/integration.yml`). Build in pakiranje se izvedeta ob potrditvah
v `release` (`.github/workflows/release.yml`). Rezultat je Actions artefakt, ne
samodejno objavljena GitHub Release. Lokalni deploy je izbiren; nastavitev je v
[deploy/README.md](deploy/README.md).

## Pred javno objavo

Licenca projekta še ni določena. Lastniki morajo potrditi licenco kode, dovoljenja
za objavo senzorskih posnetkov in modelov ter izvor/licence animacij v
`webapp/assets/gifs/`. Nekatera imena posnetkov vsebujejo ime udeleženca.
Zgodovinski rezultati modelov niso potrdilo uspešnosti na novih uporabnikih ali strojni opremi.

Podroben zapis popravkov, preverjanj in odprtih točk: [pregled javne izdaje](docs/pregled-javne-izdaje.md).
