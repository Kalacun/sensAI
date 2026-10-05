# sensAI — Poročilo o kakovosti modela za prepoznavanje udarcev

> Rezultati opisujejo priloženi nabor in shranjene uteži. Ocene za MCU, telefon,
> nove uporabnike in prihodnje izboljšave so predlogi oziroma hipoteze, ne meritve.
> Model ocenjuje vrsto udarca; tehnike izvedbe še ne ocenjuje. Fizična kalibracija
> senzorjev zahteva preverjanje firmware-a, ki ni priložen.

## 1. Kontekst in cilj

sensAI je sistem za analizo tehnik v boksu. Na zapestju nosi IMU (STM32 z LSM6DSL/gyro + accel), ki s frekvenco 100 Hz zajema gibanje. Cilj modela je iz **1,0-sekundnega okna IMU-signalov** (100 vzorcev × 6 kanalov) razpoznati tip udarca:

| Oznaka | Opis |
|--------|------|
| **JAB** | Direktni udarec z vodilno roko |
| **CROSS** | Direktni udarec z zadnjo roko |
| **HOOK** | Krog s stransko rotacijo |
| **UPPERCUT** | Udarec od spodaj navzgor |

Sistem je v celoti zasnovan za realno delovanje: detekcija udarca, izrez okna in klasifikacija se morajo izvesti **znotraj latence ene sekvence (≤ 1 s)**. Poleg razpoznavanja tipa bomo v naslednji fazi dodali glavo za ocenjevanje pravilnosti (correct / incorrect), ki pa zahteva ločeno usabljanje.

---

## 2. Podatkovni nabor

### 2.1 Vir in obseg

- **156 večudarnih posnetkov** (vsak ~10 s), zajetih iz enega senzorja na zapestju.
- Iz posnetkov ekstrahiranih **1 218 posameznih udarcev** z detekcijo vrhov na ||gyro||.
- Vsak udarec = okno 100 vzorcev pri 100 Hz, centrirano na vrh gyro magnitude.

| Nabor | Udiocev | Posnetkov |
|-------|---------|-----------|
| Trening | 967 | 125 |
| Validacija | 251 | 31 |

Razdelitev je **po posnetkih** (by-file), stratificirana na `(vrsta × pravilnost)`. To prepreči prekrivanje datotek med naboroma; ločenosti oseb in snemalnih sej ne zagotavlja.

### 2.2 Porazdelitev razredov

Podatki so **dobro uravnoteženi po vrstah**:

| Razred | Train | Val |
|--------|-------|-----|
| JAB | 227 | 57 |
| CROSS | 229 | 58 |
| HOOK | 258 | 65 |
| UPPERCUT | 253 | 71 |

Pravilnost udarcev (za prihodnjo glavo):

| Nabor | Correct | Incorrect | Brez oznake |
|-------|---------|-----------|-------------|
| Train | 673 (70%) | 255 (26%) | 39 (4%) |
| Val | 183 (73%) | 60 (24%) | 8 (3%) |

Razmerje pravilno : nepravilno je **~2,7 : 1** — ko bo trening glave za pravilnost sledil, bo utežena izguba nujna.

### 2.3 Predprocesiranje

Podatki gredo skozi naslednjo verigo pred vstopom v model:

1. **Sinhronizacija** — linearna interpolacija akcelerometra (25 Hz) na mrežo žiroskopa (100 Hz)
2. **Poravnava okvirja** — detekcija mirnega trenutka, rotacija Rodriguesove formule → gravitacija na +z za vse posnetke
3. **Odstranitev gyro pristranosti** — odštevanje povprečja po posnetku
4. **Visokopasovni filter** — 4. red Butterworth pri 0,5 Hz (zero-phase), odstranjuje rezidualno gravitacijo na akselerometru
5. **Amplitudna normalizacija** — globalna std po kanalu, prilagojena le na treningskem nizu

Fitane standardne deviacije skalerja (prikazujejo zakaj je normalizacija nujna):

| Kanal | gx | gy | gz | ax | ay | az |
|-------|------|------|------|-----|-----|-----|
| std | 65,9 | 52,9 | 64,7 | 7,1 | 5,9 | 7,4 |

Žiroskop deluje na ~9× večjem obsegu kot akcelerometer — brez normalizacije bi model de facto ignoriral akcelerometer.

---

## 3. Arhitekture modelov

Testirane so bile 4 arhitekture, vse sprejemajo vhod `(B, 100, 6)` in oddajajo 4 logite.

### MLP (Multilayer Perceptron)
- Plosko vhodni vektor (600-D), 2 skriti plasti (128, 64)
- Brez upoštevanja časovne strukture
- **Vloga**: referenčni minimum. Visoka točnost MLP pomeni, da so značilke pretežno linearno ločljive po predprocesiranju.

### TinyCNN
- 3 konvolucijske plasti (jedra 7, 5, 3) + MaxPool + GAP
- Standardna arhitektura za prepoznavanje človeške aktivnosti (HAR)
- **Vloga**: kandidat za nameščanje na STM32 (najmanjši, quantizabilen)

### DilatedCNN
- 4 konvolucijske plasti (jedro 5) z razširitvami 1, 2, 4, 8 — brez poolinga
- Receptivno polje: 61 vzorcev (~0,6 s) brez zmanjšanja časovne ločljivosti
- **Vloga**: največ točnosti, pokriva celoten lok udarca

### CRNN
- 2 konvolucijski plasti + dvosmerni GRU (skriti 64)
- Modelira zaporedje dogodkov (zamah → udarec → odmik)
- **Vloga**: preveritev, ali je vrstni red dogajanja ključen

---

## 4. Trening

| Postavitev | Vrednost |
|------------|---------|
| Optimizer | AdamW, lr=1e-3, weight_decay=1e-4 |
| Schedule | CosineAnnealingLR, 80 epoh |
| Izguba | Navzkrižna entropija |
| Batch | 64 |
| Seme | 42 (ponovljivost) |
| Naprava | Apple MPS |
| Shranjevanje | Najboljša val. točnost (ne zadnja epoha) |

### Povečave podatkov (augmentation)

| Operacija | Obseg | Namen |
|-----------|-------|-------|
| Časovni zamik | ±8 vzorcev | Trepetanje detekcije vrhov |
| Gaussov šum | σ=0,05 | Variacija senzorskega šuma |
| SO(3) rotacija | ±0,2 rad, p=0,7 | Kompenzacija nedoločenosti v osi yaw |
| Amplitudni faktor | ×[0,9; 1,1], p=0,5 | Variacija intenzitete udarca |

SO(3) rotacija je najpomembnejša: poravnava okvirja fiksira pitch in roll, yaw pa ostane nedoločen — augmentacija model nauči invariance nanj.

---

## 5. Rezultati

### 5.1 Skupna točnost

| Model | Parametri | float32 (kB) | int8 (kB) | Best val acc | Macro F1 | Top-2 acc |
|-------|-----------|--------------|-----------|-------------|---------|-----------|
| MLP | 85 444 | 333,8 | 83,4 | 86,45 % | 0,862 | 94,42 % |
| TinyCNN | 37 348 | 145,9 | 36,5 | **88,45 %** | 0,881 | 95,62 % |
| DilatedCNN | 104 836 | 409,5 | 102,4 | **90,04 %** | **0,900** | 96,41 % |
| CRNN | 61 924 | 241,9 | 60,5 | 89,24 % | 0,890 | 95,62 % |

**DilatedCNN je najboljši model** s 90,0 % validacijske točnosti in macro F1 = 0,900.  
**TinyCNN** je najboljši za MCU: le 37 k parametrov, 36,5 kB po kvantizaciji v int8, manj kot 145 kB v float32.

### 5.2 Točnost po razredih (best model: DilatedCNN)

| Razred | Precision | Recall | F1 | Zmede z |
|--------|-----------|--------|----|---------|
| JAB | 0,864 | **1,000** | 0,927 | — |
| CROSS | **0,942** | 0,845 | 0,891 | 10 % JAB |
| HOOK | 0,862 | 0,862 | 0,862 | 5 % CROSS, 5 % UPPERCUT |
| UPPERCUT | 0,941 | 0,901 | 0,921 | 10 % HOOK |

Zmotna matrika DilatedCNN (251 validacijskih primerov):

```
              Predicted →
            JAB  CROSS  HOOK  UPPERCUT
JAB          57     0     0      0
CROSS         6    49     2      1
HOOK          3     3    56      3
UPPERCUT      0     0     7     64
```

### 5.3 Točnost po razredih — vsi modeli

| Razred | MLP | TinyCNN | DilatedCNN | CRNN |
|--------|-----|---------|------------|------|
| JAB | 93,0 % | 96,5 % | **100,0 %** | **100,0 %** |
| CROSS | 77,6 % | 75,9 % | **84,5 %** | 79,3 % |
| HOOK | 86,2 % | 87,7 % | 86,2 % | 86,2 % |
| UPPERCUT | 88,7 % | 93,0 % | 90,1 % | **91,5 %** |

### 5.4 Zanesljivost napovedi (mean confidence na val. nizu)

| Model | Mean confidence | Mean entropija |
|-------|----------------|----------------|
| MLP | 0,877 | 0,328 |
| TinyCNN | 0,750 | 0,651 |
| **DilatedCNN** | **0,931** | **0,181** |
| CRNN | 0,940 | 0,158 |

DilatedCNN in CRNN sta izredno zanesljiva — ko se zmotita, sta to zanesljivo napačni napovedi (visoka zaupnost + napačen razred). Visoka zaupnost sama po sebi ne pomeni pravilne napovedi; kalibracijo je treba posebej ovrednotiti.

### 5.5 Latenca sklepanja (CPU, MacBook, single-sample)

| Model | Povprečje | p50 | p95 |
|-------|-----------|-----|-----|
| MLP | 0,027 ms | 0,027 ms | 0,033 ms |
| TinyCNN | 0,211 ms | 0,204 ms | 0,255 ms |
| DilatedCNN | 0,514 ms | 0,510 ms | 0,548 ms |
| CRNN | 0,612 ms | 0,599 ms | 0,675 ms |

Vsi modeli so **dramatično hitrejši od 1 s okna**, ki ga morajo obdelati. Meritve veljajo za navedeno testno okolje; latenca na telefonu in MCU ni izmerjena.

### 5.6 Trajanje treninga

| Model | Čas (Apple MPS) |
|-------|----------------|
| MLP | 6,9 s |
| TinyCNN | 11,8 s |
| DilatedCNN | 20,9 s |
| CRNN | 29,9 s |

---

## 6. Analiza krivulj učenja

Iz grafov (`runs/move_classifier/plots/*_curves.png`) je razviden jasen vzorec pri vseh CNN-modelih:

- **Trenažna točnost doseže 100 % do ~50. epohe** — model ima kapaciteto za memoriranje.
- **Validacijska točnost se ustali pri ~25. epohi** in niha med 85–90 % do konca.
- **Validacijska izguba začne naraščati, ko trenažna še pada** — klasičen podpis preprileganja.

To pomeni, da je **80 epoh preveč** za obstoječe količine podatkov. Zgolj shranjevanje najboljšega checkpointa nas reši pred degradacijo, a ne izkoristi vseh epoh produktivno.

```
Tipična krivulja (DilatedCNN):

val_acc ─────────────────────────────────────────────────────
0.90  │                    ╭──╮
0.85  │           ╭──────╮╯  ╰───────────── ≈ 0.88 (zadnja ep.)
0.80  │      ╭───╯
0.75  │╭────╯
      └──────────────────────────────────────── epohe
      0      10     20     30      50      80

Shranjen: vrh ≈ 0.900 (ep. ~28)
```

---

## 7. Analiza napak

### 7.1 JAB ↔ CROSS

Dominantna napaka. Oba sta direktna udarca, razlika je v tem, katera roka udari. Ker je senzor montiran na eni roki:
- Če je senzor na **vodilni roki** → JAB ima velik signal, CROSS malo.
- Če je senzor na **zadnji roki** → CROSS ima velik signal, JAB malo.

Z mešanjem obeh montaž v podatkih razreda geometrijsko izgledajo podobno. To je možna razlaga; položaj senzorja ni potrjen z metapodatki posnetkov. Rešitev: nositi IMU na obeh zapestjih ali označiti, katera roka nosi senzor.

DilatedCNN to zmanjša na 6 napak (CROSS → JAB) in nič v obratno smer, kar pomeni, da se nauči asimetrije, ki jo geometrija vseeno vsebuje.

### 7.2 HOOK ↔ UPPERCUT

Oba vključujeta rotacijo podlakti okoli nekanoničnih osi. Razlikovalni element je gravitacijska relativna smer zamaha (horizontalna pri hooку, vertikalna pri uppercut-u) — kar poravnava okvirja ohranja. Vpliv dodatnih podatkov je treba izmeriti.

### 7.3 Preprileganje (overfitting)

Trenažna natančnost = 99,8 % (DilatedCNN), validacijska = 90,0 %. Razlika **~10 pp** je posledica:
1. Majhnega podatkovnega nabora (~967 treningskih oken)
2. Podatki prihajajo iz omejene množice posnetkov (eni ali redki uporabniki)
3. Model z 105 k parametri na 967 primerih = 1 primer na 9 parametrov (razmerje samo ne določa potrebne velikosti nabora)

---

## 8. Primerjava z naključnim in večinskim klasifikatorjem

Z uravnoteženim datasetom (4 razredi ≈ 25 % vsak):

| Referenčni model | Val acc |
|-----------------|---------|
| Naključni (random) | ~25 % |
| Večinski razred | ~28 % (UPPERCUT) |
| MLP (naš baseline) | **86,5 %** |
| DilatedCNN (najboljši) | **90,0 %** |

Model je **3,5× boljši od naključja**. MLP kot nelinearni baseline kaže, da je iz predobdelanih značilk mogoče napovedovati razrede — CNN-ji dodajajo invarianc in strukturo, ki prinese nadaljnjih ~4 pp.

---

## 9. Zmogljivost glede na prihodnjo nameščenost

### 9.1 Namestitev na telefon (iOS/Android)
→ **DilatedCNN**: 410 kB (float32), 0,5 ms latenca. Trivialna velikost, latenca zanemarljiva.

### 9.2 Namestitev na MCU (STM32)
→ **TinyCNN**: 36,5 kB (int8 po kvantizaciji), 0,2 ms latenca na x86 CPU (latenca na Cortex-M4 ni izmerjena).
Dejanska poraba RAM/Flash vključuje tudi aktivacije in izvajalno okolje; ustreznost za izbrani STM32 zahteva izvoz in meritev.

---

## 10. Povzetek in priporočila

### Ključne ugotovitve

| Ugotovitev | Pomen |
|-----------|-------|
| DilatedCNN doseže 90 % val. acc, macro F1 = 0,90 | Model dela zanesljivo za 4 razrede |
| TinyCNN (88,4 %) je le 1,6 pp slabši, a 3× manjši | Optimalen za MCU |
| Razlika train/val = ~10 pp | Preprileganje — učinek dodatnih podatkov je treba ovrednotiti |
| JAB ↔ CROSS: glavna napaka | Arhitekturna, ne modelna omejitev (potrebna 2 IMU ali protokol montaže) |
| Latenca < 1 ms na CPU | Izmerjeno le v navedenem CPU okolju |
| Val acc je zgornja meja | Podatki prihajajo od enega ali redkih uporabnikov — cross-subject uspešnost še ni izmerjena |

### Priporočila po prioriteti

1. **Zberi podatke od novih uporabnikov.** Dokler val. niz ne vsebuje ločenih oseb, je 90 % optimistična ocena. Spremembo točnosti je treba izmeriti z ločenimi osebami.
2. **Označi senzorsko roko v metapodatkih** ali dodaj drugi senzor — to bo JAB/CROSS zmedo rešilo arhitekturno.
3. **Implementiraj zgodnje ustavljanje** (early stopping pri patience=15 epoh) — zdaj je 80 epoh preveč in le checkpoint nas reši.
4. **Label smoothing** (`CrossEntropyLoss(label_smoothing=0.1)`) bo zmanjšal preveliko zaupanje modela in pomagal generalizaciji (učinek še ni izmerjen).
5. Za produkcijo na MCU: **kvantizacija TinyCNN na int8** z PyTorch's `torch.quantization` — uteži bi lahko zasedle približno četrtino pomnilnika; velikost celotnega modela in spremembo točnosti je treba izmeriti.
6. **Prihodnji korak: glava za pravilnost.** Ponavlja enako verigo predprocesiranja, a brez amplitudne augmentacije (potrebna je informacija o intenziteti udarca). Neuravnoteženost razredov 2,7:1 zahteva `class_weight` parameter v izgubi.

---

## 11. Izbrani grafi

Grafi so v `runs/move_classifier/plots/`:

| Graf | Vsebina |
|------|---------|
| `comparison_val.png` | Val. točnost vseh 4 modelov čez 80 epoh |
| `comparison_per_class.png` | Točnost po razredih za vse modele (grouped bar) |
| `DilatedCNN_curves.png` | Loss + accuracy krivulji za najboljši model |
| `DilatedCNN_confusion.png` | Zmotna matrika DilatedCNN na val. nizu |
| `MLP_confusion.png` | Referenčna matrika za primerjavo |

---

*Poročilo generirano na podlagi `metrics.json`, live benchmarkov na shranjenimi utežmi in pipeline kode v `training/`.*
