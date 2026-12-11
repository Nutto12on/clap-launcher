# Clap Launcher — ปรบมือเพื่อสั่ง Windows เปิดแอป

โปรแกรมเล็ก ๆ ที่ฟังไมโครโฟนตลอดเวลา แล้ว**สั่งเปิดแอป/เว็บ/สลับหน้าต่างด้วยเสียงปรบมือ**

| ปรบมือ | ค่าเริ่มต้นใน `config.json` |
|--------|------------------------------|
| 👏👏 2 ครั้ง | เปิด LINE + Discord + Chrome |
| 👏👏👏 3 ครั้ง | ปิดทุกโปรแกรม (ยกเว้น Explorer / terminal / ตัว Clap Launcher เอง) |
| 👏👏👏👏 4 ครั้ง | **End task Discord** (บังคับปิดทันที ไม่ถาม) |

แก้ได้ตามใจใน `config.json` — เปิด Notepad, Chrome, Spotify, โฟลเดอร์งาน, กดเพลง pause, สลับหน้าต่าง ฯลฯ

> ดับเบิลคลิก **`test.bat`** เพื่อลองสั่งงาน "ปรบมือ 2 ครั้ง" ทันทีโดยไม่ต้องปรบมือ (ใช้เช็กว่าเปิดแอปได้ไหม)

---

## 1. เริ่มใช้งาน (60 วินาที)

```bat
git clone https://github.com/<username>/clap-launcher.git
cd clap-launcher
copy config.example.json config.json     :: แล้วแก้ให้ตรงกับเครื่องตัวเอง
```

1. ดับเบิลคลิก **`setup.bat`** (ครั้งแรกครั้งเดียว — ตรวจ/ติดตั้ง `numpy`, `sounddevice`, `pywin32`)
2. ดับเบิลคลิก **`start-debug.bat`** แล้วลองปรบมือ → จะเห็นมาตรวัดเสียงและข้อความ `CLAP!`
   ถ้ายังไม่ขึ้น ให้ทำข้อ 4 (ปรับความไว)
3. ดับเบิลคลิก **`start.bat`** เพื่อรันแบบเงียบอยู่เบื้องหลัง (ไม่มีหน้าต่างค้าง)
4. หยุดโปรแกรม: ดับเบิลคลิก **`stop.bat`**

> ครั้งแรกที่รัน Windows อาจถามสิทธิ์ใช้ไมโครโฟน — กด **Allow**

ทางเลือกแบบ command line:

```bat
python clap_launcher.py            :: เริ่มฟัง
python clap_launcher.py --monitor  :: ดูมาตรวัดสด
python clap_launcher.py --dry-run  :: ลองเฉย ๆ ไม่เปิดแอปจริง
```

> ใช้ Python ของระบบ (ตัวที่อยู่ใน PATH) โดยตรง — **อย่าสร้าง venv แล้วรันจากในนั้น**
> เพราะบนเครื่องนี้ venv ทำให้แอปที่สั่งเปิดไม่ขึ้น (ทดสอบแล้ว: python ใน venv เปิด Calculator ไม่ได้ แต่ python ระบบเปิดได้)

---

## 1.1 ให้เปิดเองทุกครั้งที่เปิดเครื่อง (ติดตั้งแล้วบนเครื่องนี้)

```bat
python clap_launcher.py --install-startup    :: เปิดเองทุกครั้งที่ล็อกอิน Windows
remove-startup.bat                            :: ยกเลิก
```

คำสั่งนี้เพิ่มค่าใน registry:

```text
HKCU\Software\Microsoft\Windows\CurrentVersion\Run
  ClapLauncher = "C:\Python315\pythonw.exe" "...\clap-launcher\clap_launcher.py" --quiet
```

- เปิดแบบ **ไม่มีหน้าต่าง** (pythonw) → ดูสถานะได้ที่ `logs\clap-launcher.log`
- ถ้าโปรแกรม crash ตอนเปิดเครื่อง จะมีไฟล์ `logs\crash.log`
- เปิดได้ทีละตัวเท่านั้น (มี mutex + lock file กัน) — ดับเบิลคลิก `start.bat` ซ้ำจะขึ้นว่า "มี Clap Launcher อีกตัวทำงานอยู่แล้ว"
- ถ้าย้ายโฟลเดอร์ `clap-launcher` ไปที่อื่น ต้องรัน `--install-startup` ใหม่ (path ใน registry ชี้ที่เดิม)

---

## 2. ปรับแต่ง `config.json`

```json
{
  "settings": {
    "device": "fifine",
    "sensitivity_db": 18.0,
    "pattern_window_ms": 700.0,
    "cooldown_ms": 1200.0
  },
  "actions": {
    "2": [ { "type": "app", "target": "calc.exe" } ],
    "3": [ { "type": "app", "target": "C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe" } ]
  }
}
```

### ค่าใน `settings`

| คีย์ | ค่าเริ่มต้น | ความหมาย |
|------|-------------|-----------|
| `device` | `"fifine"` | ไมโครโฟน: `null`=ตัวหลักของ Windows, เลข index, หรือชื่อบางส่วน เช่น `"fifine"` (เครื่องนี้ตั้งไว้ให้ใช้ไมค์ fifine เพราะไมค์ headset เงียบมาก) |
| `samplerate` | `16000` | อัตราสุ่มตัวอย่าง (จะลดอัตโนมัติถ้าไมค์ไม่รองรับ) |
| `sensitivity_db` | `18` | ต้องดังกว่า noise floor กี่ dB ถึงนับว่าเป็นปรบมือ **เพิ่ม = ดื้อขึ้น, ลด = ไวขึ้น** |
| `min_peak_db` | `-45` | ระดับเสียงขั้นต่ำสัมบูรณ์ (กันไมค์เงียบ/ปิดไมค์แล้วยัง trigger) |
| `rise_db` | `8` | ต้องดังกระโดดขึ้นภายใน 20 ms อย่างน้อยกี่ dB (กรองเสียงค่อย ๆ ดัง) |
| `brightness_min` | `0.45` | สัดส่วนพลังงานเสียงแหลม/ทั้งหมด (กรองเสียงเบส, เพลง, เสียงพูด) |
| `min_clap_ms` | `12` | ความยาวขั้นต่ำของเสียงปรบมือ |
| `max_clap_ms` | `250` | ความยาวสูงสุด — เสียงที่ดังต่อเนื่องจะถูกทิ้ง |
| `refractory_ms` | `150` | หลังปรบมือ 1 ครั้ง ต้องเว้นกี่ ms ถึงจะนับครั้งใหม่ |
| `pattern_window_ms` | `700` | ปรบมือห่างกันไม่เกินนี้ = อยู่ในชุดเดียวกัน |
| `cooldown_ms` | `1200` | หลังสั่งงานแล้ว เงียบกี่ ms ก่อนรับคำสั่งใหม่ |
| `eager` | `true` | ถ้าไม่มี pattern ที่ยาวกว่าตั้งไว้ ให้สั่งงานทันทีเมื่อครบจำนวน |
| `beep` | `true` | ส่งเสียงติ๊ดสั้น ๆ ตอนสั่งงาน |
| `log_level` | `"INFO"` | `"DEBUG"` สำหรับไล่ปัญหา |

### ชนิดของ `action`

| `type` | ใช้ทำอะไร | ตัวอย่าง `target` |
|--------|-----------|--------------------|
| `app` | เปิดโปรแกรม | `"notepad.exe"`, `"C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe"`, `"spotify"` |
| `url` | เปิดเว็บ | `"https://music.youtube.com"` |
| `path` | เปิดไฟล์/โฟลเดอร์ด้วยโปรแกรมที่ผูกไว้ | `"C:\\Users\\tatat\\Downloads"`, `"C:\\งาน\\รายงาน.pptx"` |
| `cmd` | รันคำสั่ง shell | `"start calc"`, `"shutdown /s /t 30"` |
| `focus` | สลับไปหน้าต่างที่เปิดอยู่แล้ว | `"YouTube"`, `"Visual Studio Code"` |
| `key` | กดปุ่มมีเดีย/คีย์ลัด | `"playpause"`, `"next"`, `"mute"`, `"volup"`, `"win"` |
| `close` | ปิดโปรแกรม (`"all"` = ปิดทุกโปรแกรมแบบปกติ, ระบุชื่อ .exe = **end task** บังคับปิด) | `"all"`, `"Discord.exe"` |

> `config.json` เป็นไฟล์ส่วนตัว (ไม่ถูกเก็บใน git เพราะมี path/ชื่อไมค์ของแต่ละเครื่อง)
> เริ่มจาก `config.example.json` แล้วแก้ตามต้องการ

มี `"args": [...]` สำหรับ `app` และ `"wait": 1.5` (หน่วงหลังทำ action นั้น) ได้ด้วย

ปรบมือครั้งเดียวทำหลายอย่างพร้อมกันได้ — ใส่เป็น list:

```json
"1": [
  { "type": "key", "target": "playpause" },
  { "type": "app", "target": "notepad.exe" }
]
```

### ตัวอย่างที่ใช้จริงบ่อย

```jsonc
// ประชุม: ปรบมือ 2 ครั้ง = เปิดสไลด์ที่เตรียมไว้
"2": [ { "type": "path", "target": "%USERPROFILE%\\Desktop\\presentation.pptx" } ],

// สตรีม: ปรบมือ 1 ครั้ง = play/pause เพลงที่เล่นอยู่ (ไม่ต้องสลับหน้าต่าง)
"1": [ { "type": "key", "target": "playpause" } ],

// กระโดดไปหน้าต่างที่ใช้บ่อย
"3": [ { "type": "focus", "target": "Google Chrome" } ],

// ปรบมือ 4 ครั้ง = เก็บของ ปิดทุกโปรแกรม
"4": [ { "type": "close", "target": "all" } ],

// หรือปิดเฉพาะบางโปรแกรม (ไม่ต้องใส่ .exe ก็ได้)
"5": [
  { "type": "close", "target": "LINE.exe" },
  { "type": "close", "target": "Discord.exe" }
]
```

> `close all` ปิดแบบปกติ (ไม่บังคับ) — โปรแกรมที่มีข้อมูลค้างจะถามให้บันทึกก่อน
> และจะ **ไม่** ปิด Explorer, terminal/console, ตัว Clap Launcher, และหน้าต่างของแอป AI นี้

---

## 3. คำสั่งทั้งหมด

```text
python clap_launcher.py                  เริ่มฟังไมโครโฟน
python clap_launcher.py -m/--monitor     แสดงมาตรวัดเสียงสด + จำนวนครั้งที่ตรวจได้
python clap_launcher.py --dry-run        ไม่เปิดแอปจริง (ไว้ลอง/กันพลาด)
python clap_launcher.py --once           สั่งงานครั้งแรกแล้วจบ
python clap_launcher.py --list-devices   ดูไมค์ทั้งหมดและ index
python clap_launcher.py --device 2       เลือกไมค์ (index หรือชื่อบางส่วน)
python clap_launcher.py --calibrate      วัดห้อง 4 วิ + ให้ปรบมือ 3 ครั้ง แล้วแนะนำค่า
python clap_launcher.py --calibrate 6 --save   เหมือนกันแต่ใช้เวลา 6 วิ และเขียนลง config.json
python clap_launcher.py --install-startup      เปิดอัตโนมัติเมื่อล็อกอิน
python clap_launcher.py --remove-startup       ยกเลิก
python clap_launcher.py --test-action 2  ลองสั่งงานของ "ปรบมือ 2 ครั้ง" ทันที (ไม่ต้องปรบมือ)
python clap_launcher.py -v               log ละเอียด
```

> `--monitor` จะวาดมาตรวัดเฉพาะเมื่อรันในหน้าต่าง console จริง (ถ้า pipe ออกไฟล์จะเห็นแค่ log)

---

## 4. ถ้าปรบมือแล้วไม่ติด

1. **ดูมาตรวัดก่อน** — รัน `start-debug.bat` (หรือ `--monitor`) แล้วปรบมือ:
   แท่ง `#` ต้องกระโดดข้ามเครื่องหมาย `|` (เส้น threshold) และมีคำว่า `CLAP!`
2. **แท่งไม่ขยับเลย** → ไมค์ผิดตัว/ปิดอยู่: `python clap_launcher.py --list-devices`
   แล้วเลือกด้วย `--device` หรือแก้ `"device": "ชื่อไมค์"` ใน config
   (ตรวจว่า Windows Settings → Privacy → Microphone อนุญาตให้แอปเดสก์ท็อปใช้ไมค์ด้วย)
3. **แท่งขยับแต่ไม่ถึงเส้น** → ลด `sensitivity_db` ทีละ 2 (เช่น 18 → 16 → 14)
   หรือปรบมือใกล้ไมค์ขึ้น/เพิ่ม gain ไมค์ใน Windows
4. **ติดง่ายเกินไป (เสียงพิมพ์คีย์บอร์ด/เพลงก็ติด)** → เพิ่ม `sensitivity_db` เป็น 20–24,
   เพิ่ม `rise_db` เป็น 10, ลด `max_clap_ms` เป็น 150
5. **ติดสองครั้งจากปรบมือครั้งเดียว** → เพิ่ม `refractory_ms` เป็น 220 และ `cooldown_ms` เป็น 1500
6. **ตั้งค่าไหนดีกับห้องเรา** → รัน `python clap_launcher.py --calibrate --save` แล้วลองใหม่
7. ดู log ล่าสุดได้ที่ `logs\clap-launcher.log`

> เคล็ดลับ: ปรบมือให้**ฝ่ามือประกบกันสนิท**และอยู่ห่างไมค์ 0.3–1 เมตร เสียงจะแหลมและสั้น
> ซึ่งตรงกับที่ตัวตรวจจับมองหา (สั้น + แหลม + กระโดดฉับพลัน) มากที่สุด

### ตรวจแล้วแต่ "แอปไม่เปิด"

ถ้า log ขึ้น `ปรบมือ 2 ครั้ง -> app: ...` แปลว่าโปรแกรมสั่งเปิดแล้ว — ให้ตรวจตามลำดับนี้:

**1. ลองสั่งงานตรง ๆ ก่อน (ไม่ต้องปรบมือ)** — ดับเบิลคลิก `test.bat` หรือ

```bat
python clap_launcher.py --test-action 2
```

**2. ดับเบิลคลิก `check.bat`** — จะบอกว่า "Windows เปิดแอปได้ไหม" กับ "Python เปิดแอปได้ไหม" แยกกัน

- **ข้อ 1 OK แต่ข้อ 2 FAIL** → Python ที่ใช้มีปัญหา (พบบ่อย: รันจาก venv / terminal ที่ถูกจำกัดสิทธิ์)
  วิธีแก้: รันด้วย Python ของระบบตามปกติ (`python clap_launcher.py ...`) และปิด instance เก่าด้วย `stop.bat` ก่อน
- **ข้อ 1 FAIL ด้วย** → Windows/แอปนั้นมีปัญหาเอง ลองเปิดแอปด้วยมือดูก่อน

**3. ดูว่าโปรแกรมถูกรันในสิทธิ์สูงหรือเปล่า** — เปิด `logs\clap-launcher.log` แล้วดูบรรทัดแรก ๆ

```text
WARNING กำลังรันในสิทธิ์ Administrator -- แอปจาก Microsoft Store (Calculator, Notepad ฯลฯ) จะเปิดไม่ขึ้น
```

สาเหตุที่พบบ่อยที่สุดคือ **รันจาก terminal ที่มีสิทธิ์สูง/ถูกจำกัด** (Administrator, terminal ของโปรแกรมอื่น,
sandbox, remote session) — Windows จะไม่ยอมให้แอปจาก Microsoft Store เปิดจากกระบวนการพวกนี้
แล้วมันจะล้มเหลวแบบเงียบ ๆ หรือ crash (`exit 0xC0000409`)

✅ วิธีรันที่ถูก: **ดับเบิลคลิก `start.bat` / `start-debug.bat` จากหน้าต่าง File Explorer ปกติ**
(หรือเปิด Command Prompt / PowerShell ธรรมดา — ไม่ใช่ "Run as administrator")

ถ้าแอปที่สั่งยังไม่ขึ้นทั้งที่รันแบบปกติ ให้เปิดแอปนั้นด้วยมือ 1 ครั้งก่อน ถ้าเปิดไม่ได้เหมือนกัน = แอปนั้นมีปัญหาเอง
หรือใช้ `{ "type": "cmd", "target": "start \"\" notepad.exe" }` ซึ่งเปิดผ่าน shell แทน

---

## 5. ทำงานอย่างไร (สรุป)

- อ่านไมโครโฟนเป็นบล็อกละ **20 ms** (`sounddevice`)
- แต่ละบล็อก: หา RMS ของสัญญาณหลัง high-pass (ผลต่างตัวอย่าง) → แปลงเป็น dB
- **Noise floor** ปรับตัวตามห้อง (ลงเร็ว ขึ้นใน ~1 วินาที) → threshold = floor + `sensitivity_db`
- นับเป็น "ปรบมือ" เมื่อผ่านทุกเงื่อนไข: ดังเกิน threshold, กระโดดขึ้น ≥ `rise_db`,
  แหลมพอ (`brightness`), ยาว 12–250 ms, และพ้นช่วง refractory
- จัดกลุ่มปรบมือที่ห่างกันไม่เกิน `pattern_window_ms` → ได้เลข 1, 2, 3 …
- เอาเลขนั้นไปเปิด action ที่ตั้งไว้ (มี cooldown กันยิงซ้ำ)

เสียงพูด เพลงเบสหนัก พัดลม หรือเสียงรบกวนต่อเนื่อง จะไม่ผ่านเงื่อนไขความยาว/ความแหลม
จึงไม่ค่อย trigger — แต่ถ้าห้องมีเพลงที่มีจังหวะกระแทกแหลม ๆ ดังมาก อาจต้องเพิ่ม `sensitivity_db`

---

## 6. โครงสร้างไฟล์

```text
clap-launcher\
├─ clap_launcher.py     โปรแกรมหลัก (CLI, สตรีมเสียง, ตัวจัดการ pattern, startup)
├─ detector.py          ตัวตรวจจับเสียงปรบมือ + ตัวจัดกลุ่ม (numpy ล้วน)
├─ actions.py           config + การเปิดแอป/เว็บ/หน้าต่าง/ปุ่มมีเดีย + ตรวจว่าแอป crash ไหม
├─ config.example.json  ตัวอย่าง config (คัดลอกเป็น config.json แล้วแก้)
├─ tests\test_detector.py  เทสต์ตัวตรวจจับด้วยสัญญาณเสียงสังเคราะห์
├─ tests\test_actions.py   เทสต์ config และการสั่งงาน
├─ setup.bat / start.bat / start-debug.bat / stop.bat / remove-startup.bat
├─ check.bat            ทดสอบว่า Windows/Python เปิดแอปได้ไหม (แยก 2 ข้อ)
├─ test.bat             สั่งงาน "ปรบมือ 2 ครั้ง" ทันทีโดยไม่ต้องปรบมือ
├─ tests.bat            รันเทสต์ทั้งหมด
├─ LICENSE              MIT
└─ logs\clap-launcher.log
```

> โปรเจกต์นี้ใช้ **Python ของระบบ** โดยตรง (ไม่ใช้ venv) — เพราะ venv บนเครื่องนี้ทำให้
> แอปที่สั่งเปิดไม่ขึ้น (ยืนยันด้วยการทดสอบ: venv python เปิด Calculator ไม่ได้ แต่ python ระบบเปิดได้ใน 1 วินาที)

## 7. เทสต์

```bat
tests.bat
:: หรือ
python -m unittest discover -s tests -v
```

เทสต์สร้างสัญญาณจำลอง (ปรบมือ 1/2/3 ครั้ง, ปรบมือซ้อนจังหวะ, เสียงเบส, เสียงพูด, noise ต่อเนื่อง,
ไมค์เงียบ) แล้วตรวจว่าตรวจได้/ไม่ตรวจได้ตามที่ควร

## 8. ถอนการติดตั้ง

```bat
python clap_launcher.py --remove-startup
```
แล้วลบโฟลเดอร์ `clap-launcher` ทิ้งได้เลย (ไม่มีการเขียนไฟล์นอกโฟลเดอร์ ยกเว้น registry key
`HKCU\Software\Microsoft\Windows\CurrentVersion\Run\ClapLauncher` เมื่อสั่ง `--install-startup` เท่านั้น)
