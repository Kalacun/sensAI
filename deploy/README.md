# Deploy — sprotna dostava na lokalni strežnik

Veja `release` ima v `.github/workflows/release.yml` dva joba:

1. **build** (GitHub-gostovani runner) — požene teste, prevede in zapakira
   aplikacijo v `.tar.gz` artefakt.
2. **deploy** (self-hosted runner) — po uspešnem `build` jobu na **lokalnem
   strežniku** požene `deploy/deploy_local.sh`, ki znova zažene sensAI strežnik.

GitHub-gostovani runnerji ne morejo doseči zasebnega lokalnega stroja, zato
deploy teče prek **self-hosted runnerja**, nameščenega na ciljnem strežniku.

## Kaj naredi `deploy_local.sh`

1. Ustvari/posodobi virtualenv in namesti `webapp/requirements.txt`.
2. Ustavi prejšnji strežnik (prek PID datoteke v `.run/sensai.pid`).
3. Zažene novo različico v ozadju (`nohup`, log v `.run/sensai.log`).
4. Preveri `/health` endpoint — če se strežnik ne dvigne, deploy spodleti.

Skripta je idempotentna — varno jo je pognati ob vsakem pushu na `release`.

## Enkratna namestitev self-hosted runnerja

Na lokalnem strežniku:

1. GitHub repo → **Settings → Actions → Runners → New self-hosted runner**.
2. Sledi navodilom za prenos in konfiguracijo runnerja.
3. Pri konfiguraciji dodaj labelo `sensai-local` (workflow cilja na
   `runs-on: [self-hosted, sensai-local]`).
4. Zaženi runner kot storitev (`./svc.sh install && ./svc.sh start`), da teče
   v ozadju.

## Nastavljive okoljske spremenljivke

| Spremenljivka | Privzeto | Opis |
|---|---|---|
| `SENSAI_HOST` | `127.0.0.1` | Naslov strežnika |
| `SENSAI_PORT` | `5000` | Vrata strežnika |
| `SENSAI_VENV` | `.venv-deploy/` | Lokacija virtualenva |
| `SENSAI_RUN_DIR` | `.run/` | PID + log datoteke |

## Ročni zagon (brez CI)

```bash
bash deploy/deploy_local.sh
```
