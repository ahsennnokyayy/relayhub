# RelayHub — Faz 2 Kodlama Görev Planı (5 Grup × 2 Kişi)

> Bu plan **PROTOKOL.md** ile birlikte okunur. Paket alanları, sabitler ve fonksiyon imzaları orada. Bu dosya **kimin, neyi, hangi sırayla, nasıl bitmiş sayılacak şekilde** yapacağını anlatır.

---

## 0. Gemini Planında Düzeltilen Eksikler

Gemini'nin planı modülleri doğru bölüyordu ama ekip çalışmasında şu noktalarda tıkanırdınız:

| # | Eksik | Neden sorun | Bu plandaki çözüm |
|---|---|---|---|
| 1 | Modüller arası fonksiyon imzaları yoktu | Herkes farklı isim/parametre kullanır, birleştirmede hiçbir şey çalışmaz | PROTOKOL.md Bölüm 6: tüm imzalar sabit |
| 2 | STATUS/LOGIN/HISTORY paketlerinin içeriği tanımsızdı; REGISTER listede yoktu | Sunucu ile istemci birbirini anlamaz | PROTOKOL.md Bölüm 3: her paket tipi + 15 STATUS kodu |
| 3 | İstemcinin ağ kodu GUI'nin içine gömülüydü | Stres testi GUI olmadan istemci açamaz; GUI ekibine çok iş yığılır | Ağ motoru ayrı dosya: `client_net.py` (Grup 3). GUI sadece onu kullanır |
| 4 | Aynı sokete iki thread aynı anda yazıyordu (worker PONG atarken dispatcher mesaj iletiyor) | Baytlar birbirine karışır, JSON bozulur | Her oturumun kendi `send_lock`'u var, tüm gönderimler `send_packet(sock, pkt, send_lock)` ile |
| 5 | Kopan kullanıcı yeniden bağlandığında sunucu onu hâlâ çevrimiçi sanıyor | 45 sn boyunca giriş yapamaz, R4 testi başarısız olur | Aynı kullanıcı yeniden girince eski oturum `KICKED` ile kapatılır |
| 6 | IP başına 5 bağlantı ve saniyede 5 mesaj sınırı stres testini engelliyordu | 10 istemcili test tek bilgisayardan çalışmaz | Sunucuya `--test-mode` bayrağı: sadece testte bu iki sınırı kapatır |
| 7 | SQLite birden fazla thread'den kullanılıyordu | `ProgrammingError: SQLite objects created in a thread...` hatası | `check_same_thread=False` + `Database` sınıfı içinde kilit |
| 8 | Tüm testler Grup 5'e yığılmıştı, "23 test" kimde belirsizdi | Son hafta tek grup boğulur | Her grup kendi modülünün testini yazar; sayılar Bölüm 5'te |
| 9 | Git kuralı yoktu | Herkes main'e yazar, kodlar silinir; bireysel katkı kanıtlanamaz | Bölüm 2: branch + Pull Request + çapraz inceleme |
| 10 | "Bitti" tanımı ve sıralama yoktu | "Bitti mi?" sorusunun cevabı belirsiz | Her görevin **Bitti Sayılır** kontrol listesi + Bölüm 4 takvimi |
| 11 | Çevrimdışı kişiye özel mesaj, gün değişince sıralama gibi durumlar belirsizdi | Her grup farklı davranış kodlar | PROTOKOL.md'de **[KARAR]** etiketli kurallar |
| 12 | RTT / Throughput / U_sender nasıl ölçülecek tanımsızdı | Hocanın RDT 3.0 grafikleri yanlış çıkar | Bölüm 3, Grup 1: ölçüm formülleri ve deney listesi |

---

## 1. Gruplar ve Sorumluluklar

| Grup | Üyeler | Ana dosya(lar) | Yük |
|---|---|---|---|
| **Lider** | Ahsen Okyay | Repo, takvim, entegrasyon, LAN test günü, Faz 2 raporu birleştirme (kod yazmaz) | — |
| **Grup 1** | Nurevşan Çiftçi & Muhammed Talha Akın | `database.py` + `tools/stress_test.py` + `tools/plot_results.py` (performans grafikleri) | Orta |
| **Grup 2** | Zeynep Selin Buyruk & Damla Demirbilek | `protocol.py` + `security.py` + TLS + güvenlik doğrulama scriptleri | Orta |
| **Grup 3** | Ece Sude Öztürk & Rana Kaplan | `reliability.py` + `client_net.py` (istemci ağ motoru) | Orta-Yüksek |
| **Grup 4** | Elif Dalmış & Zeynep Erva Depeler | `server.py` (çok iş parçacıklı sunucu) | Yüksek |
| **Grup 5** | Beyza Aksöz & Beyzanur Çevik | `client.py` (Tkinter arayüzü) + kullanım kılavuzu | Orta-Yüksek |

**Neden bu eşleşme?**
- Her ikilide Gemini'nin önceki planında o modülü almış en az bir kişi var: Nurevşan (veritabanı), Damla (güvenlik), Rana (reliability), Elif (sunucu), Beyza (arayüz). Böylece hazırlık boşa gitmiyor.
- Veritabanı hafif bir iş olduğu için Grup 1 performans ölçümünü de alıyor. Talha'nın soket bilgisi stres testinde işe yarar.
- `protocol.py` Grup 2'de: paket doğrulama (`validate_packet`) zaten onlarda, ikisi aynı kuralları paylaşıyor.

**İkili içinde bölüşüm:** Her grubun görevleri aşağıda **A** ve **B** diye ikiye ayrıldı. İkili kimin A, kimin B olacağına kendisi karar verir ve lidere bildirir. **Herkes kendi kodunu kendi GitHub hesabından commit eder.** Member Sheet'teki bireysel katkının kanıtı commit geçmişi olacak.

---

## 2. Ortak Çalışma Kuralları (Herkes İçin)

### 2.1 Kurulum (Gün 1, herkes)
1. Python 3.11+ kurun. Kontrol: `python --version`
2. Git kurun ve GitHub hesabı açın. Kullanıcı adınızı lidere iletin.
3. Lider sizi repoya ekleyince: `git clone <repo-url>`
4. Grafikçiler (Grup 1) için: `pip install matplotlib`
5. Wireshark: Grup 2 ve lider kursun (Windows'ta Npcap ile birlikte; loopback yakalama için "Npcap Loopback Adapter").

### 2.2 Klasör Yapısı (lider oluşturur)
```
relayhub/
├── README.md              # Grup 5 yazar (kurulum + kullanım)
├── PROTOKOL.md            # sözleşme
├── GOREVLER.md            # bu dosya
├── GITHUB_REHBERI.md      # clone / branch / commit / PR adımları
├── requirements.txt       # sadece: matplotlib
├── .gitignore             # chat.db*, __pycache__/, *.pem, results/, *.log
├── protocol.py            # Grup 2
├── security.py            # Grup 2
├── database.py            # Grup 1
├── reliability.py         # Grup 3
├── client_net.py          # Grup 3
├── server.py              # Grup 4
├── client.py              # Grup 5
├── sunucuyu_baslat.bat    # çift tıkla: sunucu
├── istemciyi_baslat.bat   # çift tıkla: sohbet penceresi
├── demo_baslat.bat        # çift tıkla: sunucu + 3 pencere (sunum)
├── testleri_calistir.bat  # çift tıkla: tüm testler
├── tests/
│   ├── test_protocol.py   # Grup 2
│   ├── test_security.py   # Grup 2
│   ├── test_database.py   # Grup 1
│   ├── test_reliability.py# Grup 3
│   ├── test_client_net.py # Grup 3
│   ├── test_server.py     # Grup 4
│   └── test_client_logic.py # Grup 5
├── tools/
│   ├── stress_test.py     # Grup 1
│   ├── plot_results.py    # Grup 1
│   ├── security_checks.py # Grup 2
│   └── failure_checks.md  # Grup 3 (elle yapılan R3–R5 senaryoları)
└── results/               # CSV, PNG, Wireshark .pcapng (git'e eklenmez, rapora girer)
```

### 2.3 Git Akışı
- `main` dalına **doğrudan push yasak** (lider GitHub'da branch protection açar).
- **Her kişi kendi dalında çalışır** (iki kişi aynı dala yazarsa sürekli çakışma olur). Dal adı: `g<grup>-<isim>-<konu>`. Örnek: `g1-nurevsan-database`, `g1-talha-stress`, `g4-elif-dispatcher`.
- Adım adım nasıl yapılacağı: **GITHUB_REHBERI.md**
- İş bitince **Pull Request (PR)** açılır. PR'ı **başka bir grup** inceler, onaylar, sonra lider birleştirir (merge).
- Çapraz inceleme sırası: **G1 → G2'yi, G2 → G3'ü, G3 → G4'ü, G4 → G5'i, G5 → G1'i** inceler.
- Commit mesajı formatı: `[G3] PacketBuffer: handle split UTF-8 characters`
- Her gün en az bir kez `git pull origin main` yapın, çakışmayı erken görün.

### 2.4 Kod Kuralları
- Her fonksiyonun başında İngilizce kısa docstring. Örnek: `"""Return True if the password matches the stored PBKDF2 hash."""`
- Sabit sayı yazmak yasak: `5000`, `1024`, `45` gibi değerler **sadece `protocol.py`'den import edilir.**
- Hata ayıklama için `print` yok. Bunun yerine `logging` kullanılır: `log = logging.getLogger(__name__)`
- Testler standart `unittest` ile yazılır. Çalıştırma: `python -m unittest discover tests -v`
- Bir modül, başka grubun dosyası henüz yoksa aynı imzayla geçici bir **stub** (sahte fonksiyon) kullanır. Stub, PR'a eklenmez.

### 2.5 "Bitti" Tanımı (her PR için ortak)
- [ ] PROTOKOL.md'deki imzalar birebir aynı
- [ ] Grubun unit testleri yazıldı ve `python -m unittest discover tests` hepsini geçiyor
- [ ] Başka grup PR'ı inceledi ve onayladı
- [ ] Docstring'ler var, `print` yok, sabit sayı yok
- [ ] Grup, Faz 2 raporu için kendi bölümüne 1 paragraf "ne yaptık" notu düştü

---

## 3. Grup Görevleri (Detaylı)

### GRUP 1 — Veritabanı + Performans Ölçümü
**Nurevşan Çiftçi & Muhammed Talha Akın** · Dosyalar: `database.py`, `tests/test_database.py`, `tools/stress_test.py`, `tools/plot_results.py`

#### 1A. `database.py` (Gün 2–5)
1. `Database.__init__(path)`:
   - `sqlite3.connect(path, check_same_thread=False)` ile bağlantı açılır.
   - `self._lock = threading.Lock()` oluşturulur. **Her metot tüm işini `with self._lock:` içinde yapar.**
   - `row_factory = sqlite3.Row` ayarlanır (sonuçlar dict'e kolay çevrilsin diye).
2. `init_db()`: önce `PRAGMA journal_mode=WAL;`, sonra PROTOKOL.md Bölüm 7'deki tablolar ve indeksler oluşturulur. İki kez çağrılınca hata vermemeli (`IF NOT EXISTS`).
3. `register_user(username, salt, password_hash)`: `INSERT INTO users(username, salt, password_hash) VALUES (?, ?, ?)`. `sqlite3.IntegrityError` yakalanırsa `False` döner.
4. `user_exists(username)`: `SELECT 1 FROM users WHERE username = ?`
5. `get_user(username)`: satırı dict olarak döner; yoksa `None`.
6. `update_login_status(username, failed_attempts, lockout_until)`: `UPDATE ... WHERE username = ?`, ardından `commit()`.
7. `save_message(msg_id, sender, receiver, timestamp, payload, created_at)`:
   - INSERT + `commit()` → `True` döner.
   - `IntegrityError` (aynı `msg_id`) → `False` döner. **Hata fırlatmaz.**
   - Not: Sunucu bu `False`'u "duplicate, tekrar yayınlama ama ACK ver" diye yorumlar.
8. `get_recent_history(username, limit=50)`:
   ```sql
   SELECT msg_id, sender, receiver, timestamp, payload FROM messages
   WHERE receiver = '' OR sender = ? OR receiver = ?
   ORDER BY created_at DESC, id DESC LIMIT ?
   ```
   Sonuç Python'da **ters çevrilip** (eskiden yeniye) liste olarak döner.
9. `count_messages()`, `close()`.
10. **Tüm sorgular `?` parametreli.** f-string ile SQL yazmak yasak (S4 gereksinimi).

#### 1B. `tests/test_database.py` (en az 5 test, Gün 4–5)
Her testte `Database(":memory:")` kullanın, gerçek dosyaya yazmayın.
1. Yeni kullanıcı kaydı `True` döner, aynı adla ikinci kayıt `False` döner.
2. `get_user` doğru alanları döner; olmayan kullanıcıda `None`.
3. Aynı `msg_id` iki kez kaydedilince ikincisi `False` döner ve `count_messages() == 1` olur (R1 / duplicate).
4. `get_recent_history`: genel mesajlar ve kullanıcının kendi özel mesajları gelir; **başkalarının özel mesajları gelmez**. Sıra eskiden yeniye.
5. SQL enjeksiyon denemesi: `payload = "x'); DROP TABLE users;--"` kaydedilir, tablo durur ve metin aynen geri okunur.

#### 1C. `tools/stress_test.py` (Gün 8–11, sunucu ve `client_net.py` bitince)
Komut: `python tools/stress_test.py --host 127.0.0.1 --port 5000 --clients 10 --messages 100 --mode stopwait --out results/stopwait_10.csv`
1. `stress_01 ... stress_NN` adlı kullanıcıları `mode="register"` ile oluşturur (zaten varsa `login` dener).
2. Her istemci kendi thread'inde bir `ClientConnection` açar. **GUI açılmaz.**
3. Gönderim modları:
   - `stopwait`: Bir mesaj gönderilir, `ACK` gelene kadar beklenir, sonra sıradaki gönderilir (RDT 3.0 mantığı).
   - `pipeline`: Mesajlar ACK beklenmeden arka arkaya gönderilir.
4. Mesaj metni sabit uzunlukta seçilir (`--size 200` karakter, varsayılan). Ayrıca `--size 50/500/1000` ile de çalıştırılır.
5. Her mesaj için CSV satırı yazılır: `client, msg_id, packet_bytes, t_send, t_ack, rtt_ms`. Kaynak: `ClientConnection.rtt_log`.
6. Sonunda ekrana özet basılır: toplam gönderilen, ACK alınan, kayıp, ortalama / p95 / maksimum RTT, toplam süre, throughput.
7. `--db chat.db` verilirse (sunucuyla aynı bilgisayarda) `count_messages()` ile **R1 doğrulanır**: 10×100 → tam 1000 satır.
8. **Sunucu bu testte `--test-mode` ile açılmalı.** Yoksa IP başına 5 bağlantı ve saniyede 5 mesaj sınırına takılır.

#### 1D. Hocanın RDT 3.0 ölçümleri ve `tools/plot_results.py` (Gün 11–12)
Formüller (rapora da girecek):
- `L` = paket boyutu (bit) = `packet_bytes × 8`
- `R` = bağlantı hızı (bit/s). LAN'da Windows'taki "Bağlantı hızı" değeri (örn. 100 Mbps) veya Wi-Fi hızı
- `D_trans = L / R`
- `RTT` = ölçülen `rtt_ms` (gönderimden ACK'e kadar; **sunucunun SQLite'a yazma süresi de dahil**, bu raporda belirtilmeli)
- `U_sender = D_trans / (RTT + D_trans)` (stop-and-wait için)
- `Throughput = toplam ACK'lenen bayt × 8 / toplam süre` (bit/s)

Yapılacak deneyler (her biri CSV olarak `results/` klasörüne):

| Deney | Değişken | Sabit | Grafik |
|---|---|---|---|
| E1 | İstemci sayısı: 1, 5, 10, 20, 50 | 100 mesaj, 200 karakter, stopwait | **Grafik 1:** Kullanıcı sayısı → ortalama ve p95 RTT (ms). 100 ms hedefi kesikli çizgi |
| E2 | Mesaj boyutu: 50, 200, 500, 1000 karakter | 10 istemci, stopwait | **Grafik 2:** Boyut → Throughput ve U_sender |
| E3 | Mod: stopwait vs pipeline | 10 istemci, 100 mesaj | **Grafik 3:** Throughput çubuk grafiği |
| E4 | Localhost vs gerçek LAN (2 bilgisayar) | 10 istemci | Tablo: RTT farkı |

`plot_results.py` CSV'leri okur ve `results/fig_latency.png`, `fig_throughput_util.png`, `fig_stopwait_vs_pipeline.png` dosyalarını üretir. Eksen başlıkları ve birimler İngilizce olmalı (raporda doğrudan kullanılacak).

**Grup 1 Bitti Sayılır:** 5 test geçiyor · R1 kanıtı (1000/1000 satır) var · 3 PNG grafik ve teorik hesap tablosu hazır.
**Önerilen bölüşüm:** A → 1A + 1B · B → 1C + 1D

---

### GRUP 2 — Protokol + Güvenlik + TLS
**Zeynep Selin Buyruk & Damla Demirbilek** · Dosyalar: `protocol.py`, `security.py`, `tests/test_protocol.py`, `tests/test_security.py`, `tools/security_checks.py`

#### 2A. `protocol.py` — **İLK İŞ, Gün 1–2 içinde main'e girmeli** (herkes buna bağlı)
1. PROTOKOL.md Bölüm 5'teki tüm sabitler.
2. `ProtocolError(Exception)`: `__init__(self, code, msg="")`, `self.code` alanı tutar.
3. `new_msg_id()` → `uuid.uuid4().hex`
4. `now_hhmmss()` → `time.strftime("%H:%M:%S")`
5. `make_packet(...)`: 6 alanın hepsini içeren dict döner; `timestamp=None` ise `now_hhmmss()`.
6. `status_packet(code, text="", users=None)` → `make_packet("STATUS", sender="SERVER", payload={"code":..., "text":..., "users": users or []})`
7. `encode_packet(pkt)` → `(json.dumps(pkt, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8")`. Sonuç 8192 baytı aşarsa `ProtocolError("LINE_TOO_LONG")`.
8. `decode_line(line: bytes)`: `line.decode("utf-8")` → `json.loads` → dict değilse veya bozuksa `ProtocolError("BAD_JSON")`.

#### 2B. `security.py` (Gün 2–5)
1. `hash_password(password, salt=None)`: `salt = salt or os.urandom(16)`; `hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, 600_000)`; `(salt, hash)` döner.
2. `verify_password`: aynı salt ile yeniden hash alınır, `hmac.compare_digest` ile karşılaştırılır.
3. `validate_username`: regex `^[A-Za-z0-9_]{3,20}$`, `"SERVER"` (büyük/küçük harf fark etmeksizin) yasak.
4. `validate_password`: 6–128 karakter.
5. `check_login(db, username, password, now=None)` — **kilitleme mantığının tamamı burada:**
   - Kullanıcı yoksa → sahte bir `verify_password` çalıştırılır (süre farkından kullanıcı var mı anlaşılmasın), sonra `"LOGIN_FAIL"`.
   - `lockout_until > now` → `"LOCKED"`.
   - Şifre yanlış → `failed_attempts + 1`. 5'e ulaştıysa `lockout_until = now + 60`, sayaç 0'a çekilir, `"LOCKED"` döner. Değilse `"LOGIN_FAIL"`.
   - Şifre doğru → sayaç 0, `"OK"`.
6. `sanitize_text(text)`: `unicodedata.category(ch)` değeri `Cc` (kontrol) veya `Cf` (format: `‮`, `⁦–⁩`, sıfır genişlikli karakterler) olan karakterler silinir. Baştaki ve sondaki boşluklar kırpılır. (Faz 1 rapor 2.4, Trojan Source [10])
7. `validate_packet(pkt, authenticated)` → `(ok, code)`:
   - 6 alanın hepsi var mı, tipleri doğru mu → değilse `BAD_PACKET`
   - `type` ∈ `CLIENT_TYPES` → değilse `BAD_PACKET`
   - Giriş yapılmamışsa sadece `LOGIN` ve `PING` serbest → değilse `NOT_AUTH`
   - `MSG_*` için: `msg_id` 32 karakter hex olmalı; `sanitize_text(payload)` uzunluğu 1–1024 olmalı → değilse `BAD_PACKET`
   - `MSG_PRIVATE` için `receiver` boş olamaz
   - `LOGIN` için payload dict olmalı; `username`, `password`, `mode` ∈ {login, register} bulunmalı
8. `RateLimiter(rate=5, per=1.0)`: token bucket. `allow(now)` jeton varsa `True` döner ve bir jeton düşer.
9. TLS 1.3 (Faz 1 rapor 3.1.7'deki Faz 2 sözü):
   - `create_server_ssl_context(certfile, keyfile)`: `ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)`, `minimum_version = ssl.TLSVersion.TLSv1_3`, `load_cert_chain(...)`.
   - `create_client_ssl_context(cafile)`: `PROTOCOL_TLS_CLIENT`, TLS 1.3 minimum, `load_verify_locations(cafile)`, `check_hostname = False` (LAN'da IP ile bağlanılıyor; raporda kısıt olarak yazılmalı).
   - Sertifika üretimi README'ye yazılacak (Git for Windows ile gelen openssl kullanılabilir):
     `openssl req -x509 -newkey rsa:2048 -nodes -keyout key.pem -out cert.pem -days 365 -subj "/CN=RelayHub"`
   - `.pem` dosyaları **git'e eklenmez.**

#### 2C. Testler (en az 6, Gün 4–6)
`test_protocol.py`:
1. `encode_packet` → `decode_line` gidiş-dönüşü Türkçe karakter ve emoji ile bozulmuyor.
2. 8192 baytı aşan paket `ProtocolError("LINE_TOO_LONG")` veriyor.

`test_security.py`:
3. Doğru şifre doğrulanıyor, yanlışı reddediliyor. Aynı şifre iki kez hash'lenince farklı hash çıkıyor (salt çalışıyor).
4. 5 yanlış denemeden sonra `LOCKED`, `now + 61` sn sonra doğru şifre ile `OK` (stub/`:memory:` veritabanıyla).
5. `sanitize_text("abc‮def")` → `"abcdef"`; sadece kontrol karakterlerinden oluşan metin → boş → `validate_packet` reddediyor.
6. `validate_packet`: alan eksik, bilinmeyen tip, 1025 karakter, giriş yapmadan `MSG_BROADCAST` → doğru kodlar dönüyor.

#### 2D. `tools/security_checks.py` + Wireshark (Gün 10–12, entegrasyondan sonra)
Faz 1 Table 3.3'teki S1–S6'yı kanıtlayan script ve ekran görüntüleri:

| ID | Nasıl test edilir | Kanıt |
|---|---|---|
| S1 | Aynı LAN'dan port 5000'e bağlanılabiliyor, başka port kapalı (`Test-NetConnection <ip> -Port 5000`); güvenlik duvarı kuralı ekran görüntüsü | Ekran görüntüsü |
| S2 | `chat.db` dosyası "DB Browser for SQLite" ile açılır; `password_hash` okunamaz bayt olmalı | Ekran görüntüsü |
| S3 | Script 6 kez yanlış şifre dener → 6. denemede `LOCKED` | Script çıktısı |
| S4 | `'; DROP TABLE users;--` mesajı gönderilir → mesaj aynen saklanır, tablo durur | Script çıktısı |
| S5 | Rastgele baytlar, bozuk JSON, 9000 baytlık satır ve saniyede 50 mesaj gönderilir → sunucu çökmez, `BAD_PACKET` / `RATE_LIMIT` döner | Script çıktısı + sunucu logu |
| S6 | Ham soketle `sender:"baskasi"` yazılı paket gönderilir → veritabanında gerçek gönderen görünür | Script çıktısı |
| TLS | Wireshark: TLS kapalıyken JSON ve şifre düz metin görünür; `--tls` açıkken sadece "TLSv1.3 Application Data" görünür | 2 ekran görüntüsü (raporun en etkileyici kanıtı) |

**Grup 2 Bitti Sayılır:** `protocol.py` Gün 2'de main'de · 6 test geçiyor · S1–S6 ve TLS kanıtları hazır.
**Önerilen bölüşüm:** A → 2A + `test_protocol.py` + 2B madde 6–8 · B → 2B madde 1–5 ve 9 (TLS) + `test_security.py` + 2D

---

### GRUP 3 — Güvenilirlik + İstemci Ağ Motoru
**Ece Sude Öztürk & Rana Kaplan** · Dosyalar: `reliability.py`, `client_net.py`, `tests/test_reliability.py`, `tests/test_client_net.py`, `tools/failure_checks.md`

#### 3A. `reliability.py` (Gün 2–5) — saf mantık, `time.time()` dışarıdan `now` olarak gelir, böylece test edilebilir
1. `send_packet(sock, pkt, send_lock=None)`: `data = encode_packet(pkt)`; kilit verildiyse `with send_lock:` içinde `sock.sendall(data)`. `OSError` yukarı fırlatılır (çağıran yakalar).
2. `PacketBuffer`:
   - İç tampon `bytearray`.
   - `feed(data)`: veri tampona eklenir. Tamponda `b"\n"` oldukça satır kesilir. **Kesme bayt düzeyinde yapılır, decode sonra yapılır.** Böylece iki parçaya bölünmüş Türkçe karakter (`ş` = 2 bayt) bozulmaz.
   - Kesilen satır 8192 baytı aşarsa veya tamponda `\n` olmadan 8192 bayttan fazla veri birikirse `ProtocolError("LINE_TOO_LONG")` **fırlatılır** (sunucu bağlantıyı kapatır).
   - Boş satırlar atlanır. Bozuk JSON satırı listeye `ProtocolError` nesnesi olarak eklenir (sunucu `BAD_PACKET` döner ve devam eder).
3. `PendingTracker`: `{msg_id: (pkt, ilk_gönderim, son_gönderim, deneme_sayısı)}`. `due_for_retry` son gönderimden 5 sn geçenleri döner ve sayacı artırır. `expired`, 3 tekrardan sonra da ACK gelmeyenleri döner ve listeden siler. Thread-safe olmalı (içeride `Lock`).
4. `DuplicateFilter(maxlen=1000)`: `OrderedDict` ile son 1000 `msg_id` tutulur.
5. `backoff_delay(attempt, rng)`: `base = BACKOFF_STEPS[min(attempt, 5)]`; `return base * rng.uniform(0.8, 1.2)`.
6. `Heartbeat(ping_interval=15, timeout=45)`: son gönderim ve son alım zamanlarını tutar.

#### 3B. `client_net.py` — `ClientConnection` (Gün 5–9)
İstemcinin bütün ağ işi burada. **Tkinter import edilmez.** GUI ve stres testi aynı sınıfı kullanır.
1. `start()`: tek bir **ağ thread'i** (daemon) başlatır. Döngü:
   1. Bağlan (`socket.create_connection((host, port), timeout=5)`). TLS açıksa sarmala.
   2. `LOGIN` gönder (ilk seferde verilen `mode`, yeniden bağlanmalarda her zaman `"login"`).
   3. Cevap `LOGIN_OK` değilse `("login_fail", code, text)` olayı koyulur ve **thread biter (yeniden denenmez).**
   4. Başarılıysa `("login_ok", users)` (yeniden bağlanmaysa `("reconnected",)`), bekleyen tüm mesajlar (`all_pending`) yeniden gönderilir.
   5. **Okuma döngüsü:** `sock.settimeout(0.5)` ile `recv(4096)` → `PacketBuffer.feed` → her paket olaya çevrilir. Timeout olduğunda zamanlayıcı işleri yapılır:
      - 15 sn'dir bir şey gönderilmediyse `PING`
      - `due_for_retry` → yeniden gönder
      - `expired` → `("not_delivered", msg_id)`
      - 45 sn'dir hiçbir şey (PONG dahil) gelmediyse bağlantı ölü sayılır
   6. Bağlantı koparsa (EOF `b""`, `OSError`, ölü heartbeat) ve kullanıcı çıkış yapmadıysa `("disconnected", reason)` → `backoff_delay` kadar beklenir → `("reconnecting", attempt, delay)` → 1. adıma dönülür. `KICKED` gelirse yeniden bağlanılmaz.
2. `send_chat(text, receiver="")`: `msg_id` üretir, paketi oluşturur, `PendingTracker`'a ekler, bağlıysa `send_lock` ile gönderir (bağlı değilse yeniden bağlanınca gider). `msg_id` döner. Bu metot GUI thread'inden çağrılır; bu yüzden soket yazımı `send_lock` ile korunur.
3. Performans ölçümü için: gönderim anı `time.perf_counter()` ile kaydedilir. ACK gelince `rtt_log.append((msg_id, packet_bytes, rtt_ms))`. **Sadece ilk gönderimin RTT'si sayılır, tekrar gönderilenler ayrıca işaretlenir.**
4. Gelen `ACK` → `PendingTracker.ack` → `("ack", msg_id)`.
5. `logout()`: `LOGOUT` gönderir, `self._stopping = True`, soketi kapatır.

#### 3C. Testler (en az 7, Gün 4–9)
`test_reliability.py`:
1. İki paket tek `feed` çağrısında geliyor → 2 dict dönüyor.
2. Bir paket 3 parçaya bölünmüş geliyor, bölünme noktası `ş` harfinin ortasında → tek ve doğru dict.
3. 8193 baytlık satır → `ProtocolError("LINE_TOO_LONG")`.
4. `PendingTracker`: 5 sn'de tekrar, 3 tekrardan sonra `expired`; `ack` gelen mesaj bir daha dönmüyor.
5. `DuplicateFilter`: aynı id ikinci kez `True`; 1001. id'den sonra en eski unutuluyor.
6. `backoff_delay`: attempt 0–7 için sonuçlar `[0.8,1.2]`, `[1.6,2.4]` … `[24,36]` aralığında.

`test_client_net.py`:
7. Test içinde basit sahte sunucu (thread'de çalışan soket) LOGIN'e `LOGIN_OK` döner, sonra bağlantıyı keser → `ClientConnection` `disconnected` ve `reconnecting` olayları üretiyor ve yeniden bağlanıyor.

#### 3D. `tools/failure_checks.md` — R3–R6 elle test senaryoları (Gün 11–12, LAN test gününde)
Faz 1 Table 3.2'deki gereksinimler. Her biri için adımlar, beklenen sonuç, gerçekleşen sonuç ve süre yazılır:

| ID | Senaryo | Beklenen |
|---|---|---|
| R3 | Sohbet sırasında bir laptopun Wi-Fi'si kapatılır | Sunucu ≤45 sn içinde kullanıcıyı düşürür, diğerlerine `LEAVE` gider (sunucu logundan süre okunur) |
| R4 | Sunucu kapatılıp 10 sn sonra açılır | İstemciler ≤60 sn içinde kendiliğinden bağlanır, beklerken yazılan mesajlar gider |
| R5 | Bir istemci Görev Yöneticisi'nden zorla kapatılır; sunucu yeniden başlatılır | Diğerleri etkilenmez; geçmiş mesajlar yeniden başlatmadan sonra da görünür |
| R6 | Sunucu kapalıyken mesaj gönderilir ve ~20 sn beklenir | Mesajın yanında ✗ "Teslim edilemedi" görünür |

**Grup 3 Bitti Sayılır:** 7 test geçiyor · GUI'siz bir Python scriptiyle sunucuya bağlanıp mesaj gönderilebiliyor · R3–R6 tablosu dolduruldu.
**Önerilen bölüşüm:** A → 3A + `test_reliability.py` · B → 3B + `test_client_net.py`. 3D'yi ikisi birlikte yapar.

---

### GRUP 4 — Çok İş Parçacıklı Sunucu
**Elif Dalmış & Zeynep Erva Depeler** · Dosyalar: `server.py`, `tests/test_server.py`

#### 4A. İskelet (Gün 2–5, diğer modüller için stub kullanarak)
1. Komut satırı (`argparse`):
   `python server.py --host 0.0.0.0 --port 5000 --db chat.db [--tls --cert cert.pem --key key.pem] [--test-mode] [--log-level INFO]`
2. Başlangıçta sunucunun yerel IP adresi ekrana yazılır. Kullanıcılar bunu istemciye girecek. Yöntem: `socket.socket(AF_INET, SOCK_DGRAM)` ile `8.8.8.8:80`'e `connect` (paket gönderilmez) → `getsockname()[0]`. Hata olursa `127.0.0.1`.
3. `logging` hem konsola hem `server.log` dosyasına yazar: bağlantı, giriş, çıkış, hata, düşürülen bağlantı (R3 süresi buradan ölçülecek).
4. `ClientSession` sınıfı: `sock`, `addr`, `username=None`, `send_lock=threading.Lock()`, `heartbeat`, `rate_limiter`, `alive=True`, `connected_at`.
5. Paylaşılan durum (hepsi `clients_lock` altında):
   - `sessions: dict[str, ClientSession]` → giriş yapmış kullanıcılar
   - `all_sessions: set[ClientSession]` → giriş yapmamışlar dahil hepsi (50 sınırı için)
   - `ip_counts: dict[str, int]`
6. Dinleyici: `socket(AF_INET, SOCK_STREAM)` → `setsockopt(SOL_SOCKET, SO_REUSEADDR, 1)` → `bind` → `listen(50)` → `accept` döngüsü.
   - 50 dolu → `STATUS SERVER_FULL` gönder, kapat.
   - IP'de 5 bağlantı var → `TOO_MANY_FROM_IP` gönder, kapat. (`--test-mode`'da bu kontrol atlanır.)
   - TLS açıksa `context.wrap_socket(conn, server_side=True)`. El sıkışma hatası olursa sadece o bağlantı kapanır.
   - Her bağlantı için `threading.Thread(target=worker, args=(session,), daemon=True)`.
7. `safe_send(session, pkt)`: `send_packet(session.sock, pkt, session.send_lock)`. `OSError` olursa `session.alive = False` yapılır ve soket kapatılır. **Hiçbir yerde `sock.sendall` doğrudan çağrılmaz.**
8. `broadcast(pkt, exclude=None)`: `clients_lock` altında oturum listesinin **kopyası** alınır, kilit bırakılır, sonra herkese `safe_send` yapılır. (Kilit tutulurken ağa yazmak, yavaş bir istemci yüzünden tüm sunucuyu kilitler.)

#### 4B. Worker thread (Gün 5–8)
1. `sock.settimeout(1.0)`, döngüde `recv(4096)` → `PacketBuffer.feed`.
2. Her 1 sn'lik timeout'ta kontrol edilir:
   - Giriş yapılmamış ve 10 sn geçti → `LOGIN_TIMEOUT`, kapat
   - `heartbeat.is_dead(now)` (45 sn sessiz) → logla, kapat
3. `LINE_TOO_LONG` hatası → kapat. Bozuk satır → `BAD_PACKET` gönder, devam et.
4. Her paket `validate_packet(pkt, authenticated)` ile kontrol edilir. Geçmezse ilgili STATUS kodu gönderilir.
5. Tipe göre işlem:
   - **`LOGIN`:**
     - `register` modunda: `validate_username` / `validate_password` → `INVALID_INPUT`; `hash_password` → `db.register_user` → `False` ise `USER_EXISTS`.
     - `login` modunda: `check_login(db, ...)` → `LOGIN_FAIL` / `LOCKED`.
     - Başarılıysa: `clients_lock` altında aynı kullanıcı adında eski oturum varsa ona `KICKED` gönderilip kapatılır. Yeni oturum `sessions`'a eklenir. Sonra sırayla `LOGIN_OK` (users), `HISTORY` (son 50), diğerlerine `JOIN` + `USER_LIST`.
   - **`MSG_BROADCAST` / `MSG_PRIVATE`:**
     - `rate_limiter.allow()` değilse `RATE_LIMIT` (`--test-mode`'da atlanır).
     - `payload = sanitize_text(payload)`.
     - `MSG_PRIVATE` ve `db.user_exists(receiver)` değilse `UNKNOWN_USER`.
     - **`sender = session.username`, `timestamp = now_hhmmss()` ile ezilir** (S6).
     - `message_queue.put((session, pkt, time.time()))`.
   - **`HISTORY`:** `db.get_recent_history` → `HISTORY` paketi.
   - **`PING`:** `PONG`.
   - **`LOGOUT`:** döngüden çık.
6. `finally` bloğu:
   - `clients_lock` altında: `sessions[username]` **gerçekten bu oturumsa** silinir. (KICKED durumunda yeni oturumu silmemek için bu kontrol şart.) `all_sessions` ve `ip_counts` güncellenir.
   - Soket kapatılır (`shutdown` + `close`) → TCP FIN.
   - Kullanıcı giriş yapmışsa diğerlerine `LEAVE` + `USER_LIST`.

#### 4C. Dispatcher thread — tek bir tane (Gün 6–8)
Sonsuz döngü: `session, pkt, created_at = message_queue.get()`
1. `DuplicateFilter.seen(msg_id)` veya `db.save_message(...) == False` ise **duplicate**: sadece gönderene `ACK` (tekrar), yayın yok.
2. Değilse kayıt başarılı → gönderene `ACK(msg_id)` (session hâlâ `alive` ise).
3. `MSG_BROADCAST` → `broadcast(pkt, exclude=session.username)`.
4. `MSG_PRIVATE` → alıcı çevrimiçiyse sadece ona `safe_send`. Çevrimdışıysa hiçbir şey yapılmaz (mesaj DB'de, alıcı HISTORY ile görecek).
5. Bütün döngü `try/except` içinde: bir mesajdaki hata dispatcher'ı **öldürmemeli** (hata loglanır, sıradakine geçilir).

**Sıralama garantisi (Faz 1 3.1.3):** Tek dispatcher olduğu için herkes grup mesajlarını aynı sırada görür. İkinci bir dispatcher eklemek yasak.

#### 4D. Kapanış ve testler (Gün 8–10)
1. `Ctrl+C` (`KeyboardInterrupt`) → dinleyici kapatılır, tüm oturumlara kapatma yapılır, `db.close()`, log'a "server stopped".
2. `tests/test_server.py` (en az 3 test, sunucu test içinde rastgele boş portta thread olarak başlatılır, `Database(":memory:")` veya geçici dosya ile):
   1. İki ham soket istemcisi kayıt olur. Birinin grup mesajı diğerine ulaşır, gönderene ACK gelir, gönderene mesajın kendisi **gelmez**.
   2. Özel mesaj sadece hedefe gider, üçüncü kişiye gitmez.
   3. Aynı kullanıcı ikinci kez giriş yapınca ilk bağlantıya `KICKED` gelir, ikinci bağlantı çalışmaya devam eder.

**Grup 4 Bitti Sayılır:** 3 test geçiyor · 2 GUI istemcisi ve 1 stres testi aynı anda sorunsuz çalışıyor · Ctrl+C ile temiz kapanıyor · Wi-Fi kopmasında 45 sn kuralı logda görünüyor.
**Önerilen bölüşüm:** A → 4A + 4D kapanış · B → 4B + 4C. `test_server.py`'yi ikisi birlikte yazar.

---

### GRUP 5 — Tkinter Arayüzü + Kullanım Kılavuzu
**Beyza Aksöz & Beyzanur Çevik** · Dosyalar: `client.py`, `README.md`

**Altın kural:** Tkinter widget'larına **sadece ana thread** dokunur. Ağdan gelen her şey `ClientConnection`'ın `event_queue` kuyruğundan, `root.after(50, self.process_events)` döngüsüyle okunur. Gün 2–7 arasında gerçek ağ yerine sahte bir `FakeConnection` (aynı metotlar, olayları zamanlayıcıyla üretir) kullanarak çalışın.

#### 5A. Giriş/Kayıt Penceresi (Gün 2–4)
1. Alanlar: Sunucu IP (varsayılan `127.0.0.1`), Port (`5000`), Kullanıcı adı, Şifre (`show="*"`), "TLS kullan" onay kutusu ve CA dosyası seçici (`filedialog`).
2. Butonlar: **Giriş Yap** ve **Kayıt Ol**. Basılınca:
   - Yerel kontrol: IP/port boş mu, port sayı mı, kullanıcı adı/şifre kurala uyuyor mu (`security.validate_username` / `validate_password` yeniden kullanılır).
   - Butonlar devre dışı + "Bağlanıyor..." yazısı → `ClientConnection(...).start()`.
   - `login_ok` olayı → sohbet penceresine geçilir.
   - `login_fail` → Türkçe hata mesajı (`LOGIN_FAIL`: "Kullanıcı adı veya şifre hatalı", `LOCKED`: "Çok fazla hatalı deneme, 60 sn bekleyin", `USER_EXISTS`, `INVALID_INPUT`, `SERVER_FULL` ...) ve butonlar tekrar aktif.
   - 5 sn'de bağlantı kurulamazsa: "Sunucuya ulaşılamadı. IP/port ve güvenlik duvarını kontrol edin."
3. Enter tuşu = Giriş Yap.

#### 5B. Ana Sohbet Penceresi (Gün 4–8)
1. **Sol panel:** `Listbox`. İlk satır her zaman `# Genel Sohbet`, altında çevrimiçi kullanıcılar (kendisi hariç). Okunmamış mesaj varsa `ayse (3)`. Seçilen satır o konuşmayı açar.
2. **Orta panel:** Konuşma başına bir `Text` widget'ı (salt okunur, kaydırma çubuklu), sözlükte tutulur (`"" → genel`, `"ayse" → özel`). Satır biçimi: `[14:32:05] ayse: Merhaba`.
   - Kendi mesajları farklı renkte. Sonlarında durum ikonu: `⏳` (bekliyor) → `✓` (ACK geldi) → `✗ Teslim edilemedi`. İkonun yeri `msg_id`'ye bağlı bir **Text mark/tag** ile tutulur, böylece ACK gelince güncellenebilir.
   - `JOIN` / `LEAVE` ve hata mesajları gri, italik "sistem" satırı olarak gösterilir.
   - Yeni mesaj gelince en alta kaydırılır.
3. **Alt panel:** Mesaj kutusu (`Entry` veya 3 satırlık `Text`) + `0/1024` karakter sayacı (1024'ü geçince kırmızı yanar ve Gönder devre dışı kalır) + **Gönder** butonu. Enter = gönder. Boş mesaj gönderilmez.
4. **Durum çubuğu (en alt):** `Bağlı: 192.168.1.20:5000 · Kullanıcı: ayse · TLS: Kapalı`. Bağlantı koparsa sarı: `Bağlantı koptu — yeniden bağlanılıyor (3. deneme, 4 sn)...`. Yeniden bağlanınca yeşil.
5. Gönder: `msg_id = conn.send_chat(text, receiver)` → satır hemen `⏳` ile eklenir.
6. `history` olayı: ilgili konuşmalara yerleştirilir. **Aynı `msg_id` zaten ekrandaysa tekrar eklenmez** (yeniden bağlanınca geçmiş tekrar geliyor).
7. Pencere kapatılırken (`WM_DELETE_WINDOW`) önce `conn.logout()` çağrılır, sonra pencere kapanır.
8. `KICKED` gelirse: "Bu hesapla başka bir yerden giriş yapıldı" uyarısı gösterilir ve giriş ekranına dönülür.
9. Türkçe karakter ve emoji (`ğüşıöç 😀`) gönderilip alındığında bozulmamalı.

#### 5C. README.md + ekran görüntüleri (Gün 10–12)
1. Kurulum: Python sürümü, `git clone`, `pip install -r requirements.txt` (sadece grafikler için gerekli).
2. Sunucuyu çalıştırma ve Windows Güvenlik Duvarı'nda 5000/TCP iznini verme adımları (ekran görüntüsüyle).
3. İstemciyi çalıştırma, başka bilgisayardan bağlanma (sunucunun yazdığı IP'yi girme).
4. TLS ile çalıştırma (Grup 2'nin openssl komutu).
5. Testleri çalıştırma: `python -m unittest discover tests -v`
6. Sorun giderme: "bağlanamıyorum" (güvenlik duvarı, aynı ağda olmamak, yanlış IP).
7. Rapor için ekran görüntüleri: giriş ekranı, genel sohbet (3 kullanıcı), özel mesaj, ⏳/✓/✗ durumları, yeniden bağlanma çubuğu, hata mesajları.

#### 5D. Testler (en az 2)
GUI'yi test etmek zor olduğu için mantık ayrı fonksiyonlara çıkarılır ve onlar test edilir:
1. `format_message_line(pkt, me)` doğru metni üretiyor.
2. Olay işleyici (`handle_event`) sahte olaylarla doğru konuşma sözlüğünü güncelliyor ve aynı `msg_id`'yi iki kez eklemiyor. (Bunu `tests/test_client_logic.py` olarak ekleyin.)

#### 5E. Kolay çalıştırma: `.bat` dosyaları ve Windows `.exe` (15 Aralık)
Repoda hazır başlatma dosyaları var (lider ekledi). Grup 5 bunların **gerçek kodla çalıştığını** doğrular:

| Dosya | Ne yapar |
|---|---|
| `sunucuyu_baslat.bat` | Sunucuyu açar (`--test-mode` gibi parametreler aynen aktarılır) |
| `istemciyi_baslat.bat` | Sohbet penceresini açar |
| `demo_baslat.bat` | Sunucu + 3 sohbet penceresi (ali, ayse, mehmet önceden yazılı). **Sunum için** |
| `testleri_calistir.bat` | Tüm unit testleri çalıştırır |

`client.py` şu parametreleri kabul etmeli ve giriş formunu bunlarla **önceden doldurmalı** (şifre asla parametreyle verilmez): `--host`, `--port`, `--user`. İskelette `parse_args()` hazır.

**Python kurulu olmayan bilgisayar için `.exe` (hocanın bilgisayarı dahil):**
1. Bir kez: `pip install pyinstaller`
2. İstemci: `pyinstaller --onefile --windowed --name RelayHub client.py`
3. Sunucu: `pyinstaller --onefile --console --name RelayHub-Server server.py`
4. `dist/` klasöründe `RelayHub.exe` ve `RelayHub-Server.exe` oluşur. **Bunlar git'e eklenmez** (`.gitignore`'da var).
5. GitHub'da repo → **Releases** → **Create a new release** → Tag: `v1.0` → iki `.exe` dosyası ek olarak yüklenir. Hoca ve ekip buradan indirir.
6. Python'u olmayan başka bir bilgisayarda (veya Windows Sandbox'ta) **çift tıklayınca açıldığı** test edilir. Windows SmartScreen "tanınmayan uygulama" uyarısı verebilir: "Ek bilgi → Yine de çalıştır". Bu durum README'ye yazılır.

**Grup 5 Bitti Sayılır:** 3 kişi aynı anda grup ve özel mesajlaşabiliyor · arayüz hiçbir durumda donmuyor (sunucu kapatıldığında da) · README'yi ilk kez okuyan biri tek başına kurup çalıştırabiliyor · `demo_baslat.bat` tek tıkla demo açıyor · `v1.0` release'inde iki `.exe` var.
**Önerilen bölüşüm:** A → 5A + 5C + 5E · B → 5B + 5D

---

## 4. Takvim ve Bağımlılıklar

> **Teslim tarihleri: Kod → 16 Aralık 2026 (Çarşamba) · Faz 2 raporu → 18 Aralık 2026 (Cuma).**
> Bu dosyadaki "Gün N" = **N Aralık** (Gün 1 = 1 Aralık Salı, Gün 5 = 5 Aralık ...).

```
Aralık:       1   2   3   4   5   6   7   8   9  10  11  12  13  14  15  16  17  18
Lider       [repo+kurulum]  [günlük kontrol ...................................]
G2 protocol     [==]  ← herkes buna bağlı, 2 Aralık akşamı main'de
G1 database     [==============]                [stres + grafikler====]
G2 security     [==============]                [S1–S6 + Wireshark====]
G3 reliability  [==============][client_net=========]   [R3–R6]
G4 server       [iskelet========][worker + dispatcher===]
G5 GUI          [FakeConnection ile========][gerçek bağlantı]
Entegrasyon                              [=========]
LAN test günü                                        [===]
Kod dondurma (sadece hata düzeltme)                       [==] → 16'da KOD TESLİM
Faz 2 raporu    (her grup modülü bitince kendi bölümünü yazar) ..... [=======] → 18'de RAPOR TESLİM
```

| Kilometre taşı | Tarih | Kontrol eden | Şart |
|---|---|---|---|
| M0 | **1 Aralık Sal** | Lider | Repo açık, herkes daveti kabul etti, GitHub Desktop + Python çalışıyor |
| M1 | **2 Aralık Çar** | Lider | `protocol.py` main'de |
| M2 | **6 Aralık Paz** | Lider | `database.py`, `security.py`, `reliability.py` PR'ları birleşti, testleri geçiyor |
| M3 | **9 Aralık Çar** | Lider | `server.py` + `client_net.py` birleşti; terminalden 2 istemci mesajlaşıyor |
| M4 | **11 Aralık Cum** | Lider | GUI gerçek sunucuya bağlı; 3 kişi aynı bilgisayarda mesajlaşıyor; tüm unit testler (≥23) geçiyor |
| M5 | **12–14 Aralık** (en geç 14 Pzt) | **LAN test sorumlusu: ______** + tüm gruplar, bkz. Bölüm 7 | **LAN test günü:** en az 3 bilgisayar aynı Wi-Fi'de, stres testi + grafikler, R3–R6, S1–S6, Wireshark |
| M6 | **15 Aralık Sal** | Lider | **Kod dondurma:** yeni özellik yok, sadece hata düzeltme. Her grubun rapor bölümü taslak olarak hazır |
| M7 | **16 Aralık Çar** | Lider | **KOD TESLİMİ** (repo linki veya zip, hocanın istediği şekilde) |
| M8 | **17 Aralık Per** | Lider | Rapor birleştirildi, tablo/şekil numaraları ve referanslar kontrol edildi |
| M9 | **18 Aralık Cum** | Lider | **FAZ 2 RAPOR TESLİMİ** |

> **Gecikme kuralı:** Bir kilometre taşı kaçarsa lider aynı gün o grubu ve ona bağlı grupları uyarır. M3 (9 Aralık) kaçarsa GUI ve stres testi kayar; bu yüzden **en kritik tarih 9 Aralık.**

**Birleştirme (merge) sırası:** `protocol` → `database` & `security` → `reliability` → `server` → `client_net` → `client` → `tools`. Bir önceki birleşmeden testler geçmiyorsa bir sonraki birleştirilmez.

---

## 5. Unit Test Dağılımı (Faz 1'de "23 test" yazıldı)

| Grup | Dosya | En az |
|---|---|---|
| G1 | `test_database.py` | 5 |
| G2 | `test_protocol.py` + `test_security.py` | 6 |
| G3 | `test_reliability.py` + `test_client_net.py` | 7 |
| G4 | `test_server.py` | 3 |
| G5 | `test_client_logic.py` | 2 |
| **Toplam** | | **23** |

Faz 1 raporunda "23 test geçti" diye geçmiş zamanla yazıldı. Faz 2'de bu sayının **gerçekten** çıktısı alınıp (ekran görüntüsü) rapora konulmalı.

---

## 6. Liderin (Ahsen) Görev Listesi

**Gün 1**
- [ ] GitHub'da `relayhub` reposunu aç (private), 10 üyeyi collaborator olarak ekle.
- [ ] Bölüm 2.2'deki klasör yapısını, `PROTOKOL.md`, `GOREVLER.md`, `.gitignore`, `requirements.txt` dosyalarını yükle.
- [ ] `main` için branch protection aç: "Require a pull request before merging" + "Require 1 approval".
- [ ] WhatsApp'a: repo linki, grup listesi, Gün 2 / 5 / 8 / 10 kilometre taşları.
- [ ] Her ikiliden A/B bölüşümünü iste ve bir tabloya yaz.

**Her gün (5 dk)**
- [ ] GitHub'da açık PR'lara bak: inceleme bekleyen var mı?
- [ ] Gruplara tek soru: "Bugün ne bitti, neye takıldınız?"
- [ ] Bir grup başka grubun bitmemiş kodunu beklediği için duruyorsa stub kullanmasını hatırlat.
- [ ] Protokol değişikliği talebi geldiyse karar ver, PROTOKOL.md sürümünü artır, duyur.

**Entegrasyon (8–11 Aralık)**
- [ ] Birleştirme sırasına göre PR'ları birleştir. Her birleştirmeden sonra `python -m unittest discover tests` çalıştır.
- [ ] Kendi bilgisayarında sunucu + 2 istemci açıp "duman testi" yap: kayıt, giriş, genel mesaj, özel mesaj, çıkış.

**LAN test günü (12–14 Aralık)** — yürütmeyi **LAN test sorumlusu** yapar (Bölüm 7). Liderin işi:
- [ ] Ortak Drive klasörünü açıp linkini gruba atmak (`LAN-Test-Sonuclari`)
- [ ] Test bitince her grubun dosyalarının klasörde olduğunu kontrol etmek
- [ ] (Önerilir) Demo kısmını izlemek; sunumda hoca soru sorabilir

**Faz 2 raporu**
- [ ] Bölüm sahipleri: G1 → DB uygulaması + performans sonuçları (RDT 3.0 formülleri, 3 grafik) · G2 → güvenlik uygulaması + S1–S6 sonuçları + TLS · G3 → reliability uygulaması + R1–R6 sonuçları · G4 → sunucu mimarisi (gerçekleşen hali) · G5 → arayüz + kullanım kılavuzu + ekran görüntüleri · Lider → giriş, entegrasyon, sonuç, Faz 1'den sapmalar.
- [ ] **Faz 1'den sapmalar bölümü** mutlaka yazılmalı (hoca bunu sorar): REGISTER'ın LOGIN içinde olması, şifrenin istemcide değil sunucuda hash'lenmesi, `--test-mode`, `KICKED` kuralı, `created_at` sütunu.
- [ ] Member Sheet: her üyenin satırına commit sayısı ve PR linki.
- [ ] Faz 1 Chapter 2'deki [7] ve [8] referanslarının gerçek olup olmadığını IEEE Xplore'da kontrol ettir. Bulunamazsa gerçek makalelerle değiştir.

---

## 7. LAN Test Günü (12–14 Aralık)

**Sorumlu: ______ (ekip belirleyecek).** Tarihi gruba sorup belirler, gün boyunca sırayı yönetir, sonuçların toplandığını kontrol eder.

**Gerekenler:** En az 3 laptop, hepsi aynı Wi-Fi'de (okul ağı port engelliyorsa birinin telefon hotspot'u), repo'nun main'deki son hali her laptopta, şarj aletleri.

| Sıra | Ne | Kim | Çıktı (Drive'a) |
|---|---|---|---|
| 0 | Sunucu laptopunu hazırla: `sunucuyu_baslat.bat`, Windows Güvenlik Duvarı'nda 5000/TCP izni (sadece **Özel** ağ), sunucunun yazdığı IP'yi herkese söyle | **G4: Elif & Erva** | `server.log` (gün sonunda) |
| 1 | 3 laptoptan bağlanıp genel + özel mesaj, ⏳/✓/✗ durumları, Türkçe karakter/emoji | **G5: Beyza & Beyzanur** | Ekran görüntüleri (rapora girecek) |
| 2 | Stres testi ve deneyler E1–E4 (sunucu `--test-mode` ile yeniden açılır), ardından grafikler | **G1: Nurevşan & Talha** | `results/*.csv`, 3 PNG grafik |
| 3 | R3–R6: Wi-Fi kapatma, sunucu yeniden başlatma, istemciyi zorla kapatma, sunucu kapalıyken mesaj | **G3: Ece & Rana** | Doldurulmuş `tools/failure_checks.md` |
| 4 | S1–S6 + Wireshark: TLS kapalı/açık karşılaştırma ekran görüntüsü | **G2: Zeynep Selin & Damla** | Script çıktıları, `.pcapng`, 2 Wireshark görüntüsü |
| 5 | Sunucu normal modda yeniden açılır, son bir genel demo | **G4 + G5** | — |

**Kurallar**
- Bir test başarısız olursa **düzeltmeye o gün uğraşılmaz.** Sonuç olduğu gibi yazılır, ilgili gruba issue açılır, 15 Aralık'ta düzeltilip sadece o test tekrarlanır.
- Sunucu loglarını G4 gün sonunda Drive'a yükler (R3 süreleri buradan okunur).
- LAN test sorumlusu gün sonunda gruba kısa bir özet atar: "Geçen / kalan testler ve kimde ne eksik".