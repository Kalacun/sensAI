# Navodila za namestitev in zagon — sensAI

> To je vodič za zagon in uporabo **domačega boksarskega trenerja**. Namenjen je vsem uporabnikom ne glede na njihovo tehnično znanje. Še naprej se bomo trudili, da bo uporaba našega produkta čim bolj enostavna in izkušnja čim bolj gladka.

---

## Kazalo

1. [Sistemske zahteve](#1-sistemske-zahteve)
2. [Prenos izvorne kode](#2-prenos-izvorne-kode)
3. [Namestitev Python odvisnosti](#3-namestitev-python-odvisnosti)
4. [Zagon strežnika](#4-zagon-strežnika)
5. [Odpiranje spletnega vmesnika](#5-odpiranje-spletnega-vmesnika)
6. [Priključitev STM32 ploščice](#6-priključitev-stm32-ploščice)
7. [Zajem novih posnetkov udarcev (recorder)](#7-zajem-novih-posnetkov-udarcev-recorder)
8. [Pogoste napake in rešitve](#8-pogoste-napake-in-rešitve)

---

## 1. Sistemske zahteve

| Zahteva | Minimalno | Testirano na |
|---------|-----------|--------------|
| Operacijski sistem | Windows 10, macOS 12, Linux | Windows 11, macOS 14, ArchLinux 7.0.3 |
| Python | 3.10 | 3.12 |
| RAM | 4 GB | 8 GB |
| Brskalnik | Chromium-based, Firefox | Firefox 152.0.0, Chrome 149.0 |
| Priklop | vsaj 2 USB-A vrati | — |
| Strojna oprema | STM32 ploščica, micro-USB in mini-USB kabli | — |

> **Opomba za Windows:** priporočamo namestitev Pythona iz [python.org](https://www.python.org/downloads/), ne iz Microsoft Store. Med namestitvijo obkljukajte možnost *Add Python to PATH*.

---

## 2. Prenos izvorne kode

### Možnost A — z ukazno vrstico (git)

```bash
git clone https://github.com/Kalacun/sensAI.git
cd sensAI
```

### Možnost B — ročno (brez gita)

1. Obiščite `https://github.com/Kalacun/sensAI`
2. Kliknite zeleni gumb **Code → Download ZIP**
3. Razpakirajte ZIP v mapo po vaši izbiri, npr. `C:\sensAI` ali `~/sensAI`
4. Odprite terminal/ukazno vrstico in se premaknite v to mapo:

```bash
# Windows
cd C:\sensAI

# macOS / Linux
cd ~/sensAI
```

---

## 3. Namestitev Python odvisnosti

Vse odvisnosti so navedene v datoteki `webapp/requirements.txt`. Priporočamo namestitev v virtualno okolje, da ne pride do konfliktov s sistemskim Pythonom.

### macOS / Linux

```bash
# Ustvarite virtualno okolje
python3 -m venv .venv

# Aktivirajte ga
source .venv/bin/activate

# Namestite knjižnice
pip install -r webapp/requirements.txt
```

### Windows

```powershell
# Ustvarite virtualno okolje
python -m venv .venv

# Aktivirajte ga
.venv\Scripts\activate

# Namestite knjižnice
pip install -r webapp\requirements.txt
```

Namestitev traja 2–5 minut (prenese se PyTorch in ostale knjižnice, skupaj ~500 MB).

**Če ste v dvomih, preverite, ali je namestitev uspela:**

```bash
python -c "import flask, torch, serial; print('OK')"
# Pričakovan izpis: OK
```

---

## 4. Zagon strežnika

Strežnik (`webapp/server.py`) skrbi za:
- branje senzorskih podatkov s ploščice,
- zaznavo udarcev in klasifikacijo z AI modelom,
- komunikacijo s spletnim vmesnikom prek WebSocket.

```bash
cd webapp
python server.py
```

Uspešen zagon izgleda takole:

```
* Running on http://127.0.0.1:5000
* Model loaded: TinyCNN
```

> **Strežnik pustite teči v tem terminalu** ves čas uporabe. Ne zaprite okna.

---

## 5. Odpiranje spletnega vmesnika

1. Odprite brskalnik (priporočamo katerega izmed zgoraj navedenih)
2. V naslovno vrstico vpišite/prilepite: `http://127.0.0.1:5000`
3. Prikaže se izbirni zaslon z dvema načinoma:

| Način | Opis |
|-------|------|
| **Training Mode** | Aplikacija sama predlaga zaporedje udarcev in vas vodi skozi vajo |
| **Custom Mode** | Sami izberete kateri udarec boste izvedli |

4. Izberite način in kliknite gumb

**Indikator stanja (zgornji desni kot):**
- Siva pika = ploščica še ni priključena
- Zelena živeča pika = STM32 je priključen in podatki tečejo

---

## 6. Priključitev STM32 ploščice

Da lahko aplikacija bere podatke iz senzorja, mora vedeti, na kateri **serijski priključnici** je ploščica priključena. Ko priklopite STM32 prek USB kabla, jo operacijski sistem registrira kot virtualna serijska vrata, na Windows jih vidite kot `COM3`, `COM4` ipd., na macOS/Linux pa kot `/dev/cu.usbmodem...` oziroma `/dev/ttyUSB0`. Strežnik potrebuje to ime, da vzpostavi komunikacijo s senzorjem.

### Koraki

1. Priključite STM32 ploščico v USB priključek računalnika
2. Ugotovite ime priključnice:
   - **Windows:** odprite *Upravitelj naprav → Vrata (COM in LPT)* → iščite `STMicroelectronics Virtual COM Port` ali podobno
   - **macOS:** v terminalu zaženite `ls /dev/cu.*`; iščite `usbmodem` ali `usbserial`
   - **Linux:** zaženite `ls /dev/tty{USB,ACM}*`
3. Zaustavite strežnik (Ctrl+C) in ga znova zaženite z ustreznim portom:

```bash
# Windows
python webapp/server.py --port COM3 --baud 115200

# macOS
python webapp/server.py --port /dev/cu.usbmodem14201 --baud 115200

# Linux
python webapp/server.py --port /dev/ttyUSB0 --baud 115200
```

Če ne veste katero ime je pravo, zaženite:

```bash
python webapp/server.py --list-ports
```

4. V brskalniku kliknite **↺ Scan**, izberite svojo priključnico iz spustnega seznama in kliknite **Connect STM32**. Indikator v zgornjem kotu postane zelen.

---

## 7. Zajem novih posnetkov udarcev (recorder)

Modul `recorder/` omogoča zbiranje novih vadbenih posnetkov neposredno iz ploščice. Pripočamo, če menite, da je AI model pomanjkljiv pri nekaterih gibih ali če slabo zaznava nekatere vaše specifične gibe.

```bash
cd recorder
pip install matplotlib  # če še ni nameščeno
python recorder_ui.py
```

1. Izberite serijski port in hitrost (115200 baud)
2. Izberite vrsto udarca (*Hook, Jab, Cross, Uppercut*) in ali je pravilno/nepravilno izveden
3. Kliknite **Record** in izvedite udarec
4. Posnetek se shrani v `training/data/<vrsta>/<correct|incorrect>/`

> Priporočamo vsaj 20 posnetkov na vrsto udarca za kakovostno izboljševanje modela.

---

## 8. Pogoste napake in rešitve

### `ModuleNotFoundError: No module named 'flask'`

Virtualno okolje ni aktivirano. Zaženite:
```bash
# macOS / Linux
source .venv/bin/activate

# Windows
.venv\Scripts\activate
```

---

### `serial.SerialException: [Errno 2] No such file or directory: '/dev/ttyUSB0'`

Napačen port ali ploščica ni priključena. Zaženite `python webapp/server.py --list-ports` in preverite razpoložljive porte.

---

### `OSError: [Errno 16] Device or resource busy`

Port je zaseden (npr. odprt v drugem programu). Zaprite vse ostale programe, ki bi lahko dostopali do serijske priključnice (Arduino IDE, PuTTY, drugi terminali).

---

### Brskalnik prikaže »No device« (siva pika)

- Preverite, da strežnik teče (terminal ne sme biti zaprt)
- Preverite, da je STM32 priključen in da ste kliknili **Connect STM32** v vmesniku
- Na macOS podajte port direktno prek `--port` argumenta pri zagonu strežnika (razdelek 6), ne prek spustnega menija v brskalniku

---

### `torch.nn` napaka pri zagonu strežnika

Model še ni bil treniran. Zaženite:
```bash
cd training
python train_move.py
```
Treniranje traja 3–10 minut (odvisno od količine podatkov).

---

## Povzetek — hitra namestitev

```bash
# 1. Prenos
git clone https://github.com/Kalacun/sensAI.git && cd sensAI

# 2. Namestitev
python3 -m venv .venv && source .venv/bin/activate
pip install -r webapp/requirements.txt

# 3. Zagon strežnika (z znano priključnico)
python webapp/server.py --port <VAŠ_PORT> --baud 115200

# 4. Brskalnik
# http://127.0.0.1:5000 → Training Mode ali Custom Mode
```
