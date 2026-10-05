# Deploy — sprotna dostava na lokalni strežnik

Veja `release` ima v `.github/workflows/release.yml` dva joba:

1. **build** (GitHub-gostovani runner) — požene teste, preveri in zapakira
   aplikacijo v `.tar.gz` artefakt.
2. **deploy** (izbirni self-hosted runner) — po uspešnem `build` jobu na **lokalnem
   strežniku** požene `deploy/deploy_local.sh`, ki znova zažene sensAI strežnik.

GitHub-gostovani runnerji ne morejo doseči zasebnega lokalnega stroja, zato
deploy teče prek **self-hosted runnerja**, nameščenega na ciljnem strežniku.

## Kaj naredi `deploy_local.sh`

1. Ustvari/posodobi virtualenv, namesti `webapp/requirements.txt` in preveri model.
2. Ustavi prejšnji strežnik (prek PID datoteke v `.run/sensai.pid`).
3. Zažene novo različico v ozadju (`nohup`, log v `.run/sensai.log`).
4. Preveri `/health` endpoint — če se strežnik ne dvigne, deploy spodleti.

Deploy je privzeto izključen. Za vključitev nastavite repozitorijsko spremenljivko
`SENSAI_ENABLE_LOCAL_DEPLOY=true` in okolje `sensai-local`; na tem okolju omejite
vejo na `release` in nastavite človeško odobritev. Workflow zaporedno izvaja izdaje.
Runner naj bo namenjen samo zaupanja vredni kodi; javni PR-ji tečejo na gostovanem runnerju.

Artefakt vsebuje `training/dataset.npz` (skaler), vse štiri priložene uteži in
izvorno kodo. Surovi posnetki niso v artefaktu; za učenje iz njih uporabite klon
repozitorija. Deploy trenutno zaganja checkout iste potrditve, ne prenesenega artefakta.
Checkout ima `clean: false`, da ohrani lokalni `.run/` in `.venv-deploy/`.

Skripta preveri model pred ustavitvijo strežnika, preveri pripadnost PID-a ter
zahteva `model_loaded: true` pri health checku. Ob napaki pri zagonu ustavi svoj
novi proces. Samodejnega povratka na prejšnjo različico ne izvaja.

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

Strežnik je lokalni demo brez avtentikacije. Privzeti `127.0.0.1` ohranite za
osebno uporabo; ta skripta ne nastavlja javnega produkcijskega gostovanja.
Če PID datoteka kaže na starejši zagon z relativnim `python server.py`, skripta
zahteva ročni pregled procesa. Po potrditvi identitete ga upravljavec ustavi
in odstrani zastarelo PID datoteko. Skripta tujih procesov ne ustavlja.

Workflow in skripto je treba pred uporabo preveriti na dejanskem runnerju;
pregled repozitorija ne izvede deploymenta.
