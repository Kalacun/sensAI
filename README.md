# sensAI

Asistent za prepoznavo boksarskih udarcev iz senzorskih podatkov (gyro, accel, mag) z STM32 loggerja.

## Struktura repozitorija

- `recorder/` – Python aplikacija za zajem podatkov preko serijske povezave
- `training/` – skripte za predprocesiranje, treniranje in evalvacijo modelov (PyTorch)
- `frontend/` – spletni vmesnik za demo in inferenco v živo
- `tests/` – unit testi (pytest)
- `.github/workflows/` – konfiguracija CI/CD

Več o pipeline-u podatki → model: `training/EXPLANATIONS.md`.

## Veje (Gitflow)

Repozitorij sledi modelu Gitflow:

- `master` – glavna veja
- `dev` – razvojna veja, sem se mergajo dokončane funkcionalnosti
- `release` – produkcijska veja, stabilna izdaja
- `feature/*` – posamezne funkcionalnosti, vejajo se iz `dev`

Tok: `feature/* → dev → master → release`.

## Zagon

### Recorder

```
cd recorder
python recorder_ui.py
```

### Treniranje

```
cd training
pip install -r requirements.txt
python train_move.py
```

### Frontend

```
cd frontend
python server.py
```

## CI/CD

Unit testi se izvajajo avtomatsko ob potrditvah v `dev` in `master` (`.github/workflows/ci.yml`).
Build in pakiranje za izdajo se izvedeta ob potrditvah v `release` (`.github/workflows/release.yml`).
