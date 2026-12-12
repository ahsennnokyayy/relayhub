# RelayHub — Protokol ve Modül Arayüz Sözleşmesi (v1.1)

> **Bu dosya tüm grupların ortak sözleşmesidir.** Bir paket alanının adı, bir fonksiyonun imzası veya bir sabit değeri **yalnızca lider (Ahsen) onayıyla** ve bu dosyadaki sürüm numarası artırılarak değiştirilir. Değişiklik WhatsApp grubunda duyurulur.
>
> Kurallar Faz 1 raporuyla birebir uyumludur (Table 3.1, 3.2, 3.3, 3.4 ve Bölüm 3.1.6, 3.1.7, 3.2.1). Raporda karara bağlanmamış noktalar aşağıda **[KARAR]** etiketiyle netleştirilmiştir.
>
> **v1.1 (12 Aralık 2026):** Roller (admin, user, viewer), `KICK` ve `SET_ROLE` paketleri, `FORBIDDEN` ve `ROLE_CHANGED` kodları, `MSG_ID_LEN` ve `history_packets()` eklendi.

---

## 1. Genel Kurallar

| Konu | Kural |
|---|---|
| Python sürümü | **3.11 veya üstü** (herkes aynı sürüm; testler 3.13'te de çalışmalı) |
| Kütüphaneler | Sadece standart kütüphane (`socket`, `threading`, `queue`, `sqlite3`, `hashlib`, `hmac`, `ssl`, `json`, `tkinter`, `unittest`). **Tek istisna:** grafikler için `matplotlib` |
| Taşıma | TCP, port **5000**, sunucu `0.0.0.0` adresine bind eder |
| Kodlama | UTF-8 |
| Çerçeveleme | Her paket **tek satırlık bir JSON nesnesi + `\n`** |
| JSON üretimi | `json.dumps(pkt, ensure_ascii=False, separators=(",", ":"))` — herkes aynı satırı kullanır |
| Satır sınırı | `MAX_LINE_BYTES = 8192` (sonundaki `\n` hariç). Aşan satır → bağlantı kapatılır |
| Mesaj metni sınırı | `MAX_TEXT_CHARS = 1024` karakter, **temizlemeden (sanitize) sonra** 1–1024 arası olmalı |
| Zaman (gösterim) | `timestamp` alanı `"HH:MM:SS"` |
| Zaman (sıralama) **[KARAR]** | Veritabanı ayrıca `created_at` (Unix epoch, float) tutar. Raporda sadece HH:MM:SS var ama gün değişince sıralama bozulur |
| Kod dili | Değişken/fonksiyon adları ve yorumlar **İngilizce** (rapor İngilizce) |

---

## 2. Paket Yapısı (Tüm Paketler)

Her pakette **6 alanın hepsi bulunur.** Kullanılmayan alan boş string `""` olur. (Böylece `validate_packet` basit kalır.)

```json
{"type":"MSG_BROADCAST","sender":"ayse","receiver":"","timestamp":"14:32:05","payload":"Merhaba herkese","msg_id":"3f2a9c..."}
```

| Alan | Tip | Açıklama |
|---|---|---|
| `type` | str | Paket tipi (Bölüm 3) |
| `sender` | str | Gönderen kullanıcı adı. Sunucunun ürettiği paketlerde `"SERVER"` |
| `receiver` | str | Özel mesajda, `KICK` ve `SET_ROLE` paketlerinde hedef kullanıcı; diğerlerinde `""` |
| `timestamp` | str | `HH:MM:SS`. **Sohbet mesajlarında sunucu bu alanı ezer** |
| `payload` | str **veya** object | Tipine göre değişir (Bölüm 3) |
| `msg_id` | str | `uuid.uuid4().hex` (32 karakter). Sadece `MSG_*` ve `ACK` paketlerinde dolu |

---

## 3. Paket Tipleri

### 3.1 İstemci → Sunucu

| type | Ne zaman | receiver | payload | msg_id |
|---|---|---|---|---|
| `LOGIN` | Bağlantı kurulunca ilk paket | `""` | `{"username": "...", "password": "...", "mode": "login"}` veya `"mode": "register"` | `""` |
| `MSG_BROADCAST` | Genel sohbete mesaj | `""` | Mesaj metni (str) | **zorunlu** |
| `MSG_PRIVATE` | Tek kişiye mesaj | hedef kullanıcı | Mesaj metni (str) | **zorunlu** |
| `HISTORY` | Yeniden bağlanınca geçmiş isteği | `""` | `""` | `""` |
| `PING` | 15 sn'de bir | `""` | `""` | `""` |
| `LOGOUT` | Kullanıcı çıkış yapınca | `""` | `""` veya sebep metni | `""` |
| `KICK` | Admin bir kullanıcıyı atınca | hedef kullanıcı | `""` veya sebep metni (en fazla 1024 karakter) | `""` |
| `SET_ROLE` | Admin bir kullanıcının rolünü değiştirince | hedef kullanıcı | Yeni rol: `"admin"`, `"user"` veya `"viewer"` | `""` |

**[KARAR] Kayıt ayrı paket değil:** Faz 1 Table 3.1'de LOGIN paketi "kaydeder ve doğrular" diye tanımlı. Bu yüzden ayrı `REGISTER` tipi yok; `LOGIN` içindeki `mode` alanı belirler. Başarılı kayıt = otomatik giriş.

**[KARAR] Şifre düz metin gider:** Faz 1 Table 3.1'de "hashed credential" yazıyor ama 3.1.7'de hash'i sunucu hesaplıyor. Doğrusu: istemci şifreyi `payload.password` içinde gönderir, sunucu PBKDF2 ile hash'ler. LAN'da Wireshark ile görülebilir; bu yüzden TLS 1.3 seçeneği var (Grup 2). Faz 2 raporunda bu tutarsızlık düzeltilmeli.

### 3.2 Sunucu → İstemci

| type | Ne zaman | sender | payload | msg_id |
|---|---|---|---|---|
| `STATUS` | Giriş sonucu, hata, katıldı/ayrıldı, kullanıcı listesi | `"SERVER"` | `{"code": "...", "text": "...", "users": [...]}` | `""` |
| `ACK` | Mesaj SQLite'a yazıldıktan **sonra**, gönderene | `"SERVER"` | `""` | onaylanan mesajın `msg_id`'si |
| `PONG` | Her `PING`'e cevap | `"SERVER"` | `""` | `""` |
| `HISTORY` | Girişten hemen sonra ve `HISTORY` isteğine cevap | `"SERVER"` | Mesaj listesi (aşağıda) | `""` |
| `MSG_BROADCAST` / `MSG_PRIVATE` | Başkasının mesajı iletilirken | gerçek gönderen | Mesaj metni | orijinal `msg_id` |

`HISTORY` payload örneği (eskiden yeniye sıralı, en fazla 50):
```json
[{"msg_id":"...","sender":"ayse","receiver":"","timestamp":"14:32:05","payload":"Merhaba"}]
```

### 3.3 STATUS Kodları

| code | Anlamı | `users` dolu mu? | Bağlantı kapanır mı? |
|---|---|---|---|
| `LOGIN_OK` | Giriş/kayıt başarılı. `text` = kullanıcının rolü | Evet (çevrimiçi liste) | Hayır |
| `LOGIN_FAIL` | Kullanıcı adı veya şifre yanlış (**ikisi için aynı mesaj**) | Hayır | Hayır (tekrar denenebilir) |
| `LOCKED` | 5 hatalı deneme → 60 sn kilit | Hayır | Hayır |
| `USER_EXISTS` | Kayıtta kullanıcı adı alınmış | Hayır | Hayır |
| `INVALID_INPUT` | Kullanıcı adı/şifre kurala uymuyor | Hayır | Hayır |
| `USER_LIST` | Liste değişti (her katılma/ayrılmada) | Evet | Hayır |
| `JOIN` / `LEAVE` | Bir kullanıcı katıldı/ayrıldı. `text` = kullanıcı adı | Hayır | Hayır |
| `NOT_AUTH` | Girişten önce `LOGIN`/`PING` dışında paket | Hayır | Hayır |
| `BAD_PACKET` | JSON bozuk, alan eksik, tip bilinmiyor, metin boş/1024'ten uzun | Hayır | Hayır |
| `UNKNOWN_USER` | Özel mesajın hedefi veritabanında yok | Hayır | Hayır |
| `RATE_LIMIT` | Saniyede 5 mesaj aşıldı (mesaj düşürülür, ACK gelmez) | Hayır | Hayır |
| `SERVER_FULL` | 50 bağlantı dolu | Hayır | **Evet** |
| `TOO_MANY_FROM_IP` | Aynı IP'den 5 bağlantı var | Hayır | **Evet** |
| `LOGIN_TIMEOUT` | Bağlandıktan sonra 10 sn içinde LOGIN gelmedi | Hayır | **Evet** |
| `KICKED` | Aynı kullanıcı başka yerden giriş yaptı veya admin kullanıcıyı attı. `text` = sebep | Hayır | **Evet** |
| `FORBIDDEN` | Kullanıcının rolü bu işlemi yapamaz (ör. viewer mesaj gönderdi) | Hayır | Hayır |
| `ROLE_CHANGED` | Rol değişti, rolü değişen kullanıcıya gönderilir. `text` = yeni rol | Hayır | Hayır |

### 3.4 Roller ve Yetkiler

| Rol | `HISTORY`, `PING`, `LOGOUT` | `MSG_BROADCAST`, `MSG_PRIVATE` | `KICK`, `SET_ROLE` |
|---|---|---|---|
| `viewer` | Evet | Hayır | Hayır |
| `user` (varsayılan) | Evet | Evet | Hayır |
| `admin` | Evet | Evet | Evet |

- Yeni kayıt olan herkes `user` olur. İlk admin sunucuda `python server.py --admin ali` ile belirlenir.
- Yetki kontrolünü **sunucu** yapar: girişten ve `validate_packet`'ten sonra `check_permission(rol, paket tipi)` çağrılır, izin yoksa `FORBIDDEN` döner. Arayüzde düğmeyi kapatmak tek başına yeterli değildir.
- Rol veritabanından okunur. Rol değişince açık oturumda da hemen geçerli olur.
- **[KARAR] Rol, STATUS paketinin `text` alanında gönderilir** (`LOGIN_OK` ve `ROLE_CHANGED`). `status_packet`'e yeni alan eklenmez.
- **[KARAR] Admin kendini veya başka bir admini atamaz.** Sunucu `FORBIDDEN` döner.

---

## 4. Oturum Akışı (Sıralı)

1. İstemci `connect(server_ip, 5000)` → TCP 3-way handshake.
2. İstemci **10 sn içinde** `LOGIN` gönderir.
3. Sunucu doğrular:
   - Başarılıysa sırayla: `STATUS LOGIN_OK` (kullanıcı listesiyle) → `HISTORY` (son 50) → **diğer herkese** `STATUS JOIN` + `STATUS USER_LIST`.
   - **[KARAR] Aynı kullanıcı zaten çevrimiçiyse eski oturum `KICKED` ile kapatılır, yeni oturum kabul edilir.** Sebebi: Wi-Fi kopan istemci yeniden bağlandığında sunucu eski bağlantıyı 45 sn boyunca hâlâ açık sanar. Bu kural olmazsa yeniden bağlanma (R4) çalışmaz.
4. Sohbet:
   - İstemci mesajı ekrana **"⏳ bekliyor"** olarak koyar ve gönderir.
   - Sunucu `sender` ve `timestamp` alanlarını ezer → FIFO kuyruğa koyar → dispatcher SQLite'a yazar → gönderene `ACK` → iletir.
   - **[KARAR] Grup mesajı gönderenin kendisine geri gönderilmez** (kendi ekranında zaten var). ACK gelince "⏳" → "✓" olur.
   - **[KARAR] Özel mesajın hedefi çevrimdışıysa** mesaj yine kaydedilir ve ACK verilir. Alıcı sonraki girişinde `HISTORY` ile görür. Hedef hiç kayıtlı değilse `UNKNOWN_USER` döner ve ACK gelmez (istemci hemen "✗" gösterir).
5. Her 15 sn'de `PING` → `PONG`. Sunucu 45 sn hiçbir şey almazsa bağlantıyı kapatır.
6. `LOGOUT` → sunucu bağlantıyı kapatır → diğerlerine `LEAVE` + `USER_LIST`.

---

## 5. Sabitler (`protocol.py` içinde, başka yerde sayı yazılmaz)

```python
DEFAULT_PORT = 5000
MAX_LINE_BYTES = 8192
MAX_TEXT_CHARS = 1024
RECV_BUFSIZE = 4096
HISTORY_LIMIT = 50
MSG_ID_LEN = 32          # uuid4().hex uzunluğu

MAX_CLIENTS = 50
MAX_PER_IP = 5
RATE_LIMIT_PER_SEC = 5
LOGIN_TIMEOUT_SEC = 10

PING_INTERVAL_SEC = 15
IDLE_TIMEOUT_SEC = 45
ACK_TIMEOUT_SEC = 5
MAX_RETRIES = 3
BACKOFF_STEPS = [1, 2, 4, 8, 16, 30]
BACKOFF_JITTER = 0.20

PBKDF2_ITERATIONS = 600_000
SALT_BYTES = 16
MAX_FAILED_LOGINS = 5
LOCKOUT_SEC = 60

USERNAME_PATTERN = r"^[A-Za-z0-9_]{3,20}$"   # "SERVER" yasak
PASSWORD_MIN, PASSWORD_MAX = 6, 128

CLIENT_TYPES = {"LOGIN", "MSG_BROADCAST", "MSG_PRIVATE", "HISTORY", "PING", "LOGOUT",
                "KICK", "SET_ROLE"}
SERVER_TYPES = {"STATUS", "ACK", "PONG", "HISTORY", "MSG_BROADCAST", "MSG_PRIVATE"}

ROLES = ("admin", "user", "viewer")
DEFAULT_ROLE = "user"
FORBIDDEN = "FORBIDDEN"          # STATUS kodu
ROLE_CHANGED = "ROLE_CHANGED"    # STATUS kodu
```

---

## 6. Modül Arayüzleri (Gruplar Arası Sözleşme)

Her grup **sadece bu imzalara** güvenerek kod yazar. Başka grubun kodu henüz bitmediyse aynı imzayla sahte (stub) bir fonksiyon yazıp onunla test eder.

### 6.1 `protocol.py` — Grup 2
```python
class ProtocolError(Exception): ...           # .code alanı: "LINE_TOO_LONG", "BAD_JSON" ...
def new_msg_id() -> str                        # uuid4().hex
def now_hhmmss() -> str
def make_packet(type, sender="", receiver="", payload="", msg_id="", timestamp=None) -> dict
def encode_packet(pkt: dict) -> bytes          # JSON + b"\n"
def decode_line(line: bytes) -> dict           # hatalıysa ProtocolError
def status_packet(code, text="", users=None) -> dict
def history_packets(messages: list[dict]) -> list[dict]   # geçmişi 8192 B sınırına sığan paketlere böler
```

### 6.2 `database.py` — Grup 1
```python
class Database:
    def __init__(self, path="chat.db")          # check_same_thread=False + iç threading.Lock
    def init_db(self) -> None                   # WAL + tablolar
    def register_user(self, username, salt: bytes, password_hash: bytes) -> bool   # False = zaten var
    def user_exists(self, username) -> bool
    def get_user(self, username) -> dict | None # {username, salt, password_hash, failed_attempts, lockout_until}
    def update_login_status(self, username, failed_attempts: int, lockout_until: float) -> None
    def save_message(self, msg_id, sender, receiver, timestamp, payload, created_at: float) -> bool  # False = duplicate
    def get_recent_history(self, username, limit=50) -> list[dict]   # eskiden yeniye
    def count_messages(self) -> int             # stres testi için
    def get_role(self, username) -> str | None   # kullanıcı yoksa None
    def set_role(self, username, role) -> bool   # False = kullanıcı yok
    def close(self) -> None
```

### 6.3 `security.py` — Grup 2
```python
def hash_password(password: str, salt: bytes | None = None) -> tuple[bytes, bytes]   # (salt, hash)
def verify_password(password: str, salt: bytes, stored_hash: bytes) -> bool
def validate_username(name: str) -> bool
def validate_password(pw: str) -> bool
def check_login(db, username, password, now: float | None = None) -> str   # "OK" | "LOGIN_FAIL" | "LOCKED"
def sanitize_text(text: str) -> str
def validate_packet(pkt: dict, authenticated: bool) -> tuple[bool, str]      # (ok, status_code)
def check_permission(role: str, action: str) -> bool                         # action = paket tipi; girişten sonra çağrılır
class RateLimiter:
    def __init__(self, rate=5, per=1.0)
    def allow(self, now: float | None = None) -> bool
def create_server_ssl_context(certfile, keyfile) -> ssl.SSLContext          # TLS 1.3 minimum
def create_client_ssl_context(cafile) -> ssl.SSLContext
```

### 6.4 `reliability.py` — Grup 3
```python
def send_packet(sock, pkt: dict, send_lock: threading.Lock | None = None) -> None   # sendall
class PacketBuffer:
    def feed(self, data: bytes) -> list[dict | ProtocolError]   # >8192 B satırda ProtocolError FIRLATIR
class PendingTracker:                       # istemci tarafı ACK/tekrar
    def add(self, pkt: dict, now: float) -> None
    def ack(self, msg_id: str) -> bool
    def due_for_retry(self, now: float) -> list[dict]     # 5 sn geçmiş ve deneme < 3
    def expired(self, now: float) -> list[str]           # 3 denemeyi tüketmiş msg_id'ler (listeden çıkarır)
    def all_pending(self) -> list[dict]                  # yeniden bağlanınca hepsi tekrar gönderilir
class DuplicateFilter:                      # sunucu tarafı, son 1000 msg_id
    def seen(self, msg_id: str) -> bool     # ilk görüşte False döner ve kaydeder
def backoff_delay(attempt: int, rng=random) -> float     # attempt 0 → 1 sn ±%20 ... 5+ → 30 sn ±%20
class Heartbeat:
    def on_receive(self, now: float) -> None
    def needs_ping(self, now: float) -> bool
    def is_dead(self, now: float) -> bool
```

### 6.5 `client_net.py` — Grup 3 (Tkinter içermez; hem GUI hem stres testi kullanır)
```python
class ClientConnection:
    def __init__(self, host, port, username, password, mode, event_queue: queue.Queue,
                 use_tls=False, cafile=None)
    def start(self) -> None                  # arka plan thread'lerini başlatır, hemen döner
    def send_chat(self, text: str, receiver: str = "") -> str   # msg_id döner; thread-safe
    def request_history(self) -> None
    def kick(self, username: str) -> None
    def set_role(self, username: str, role: str) -> None
    def logout(self) -> None
    rtt_log: list[tuple[str, int, float]]    # (msg_id, paket_bayt, rtt_ms) — performans ölçümü için
```

`event_queue`'ya konan olaylar (GUI sadece bunları okur):

| Olay | Örnek |
|---|---|
| `("login_ok", users)` | `("login_ok", ["ali", "ayse"])` |
| `("role", role)` | `("role", "viewer")` — ilk girişte, yeniden bağlanınca ve `ROLE_CHANGED` gelince |
| `("login_fail", code, text)` | `("login_fail", "LOCKED", "...")` — yeniden bağlanma **denenmez** |
| `("message", pkt)` | gelen grup/özel mesaj |
| `("history", messages)` | Birden fazla gelebilir; GUI listeye ekler, listeyi silip yeniden yazmaz |
| `("users", users)` / `("join", name)` / `("leave", name)` | |
| `("ack", msg_id)` / `("not_delivered", msg_id)` | |
| `("status", code, text)` | `RATE_LIMIT`, `UNKNOWN_USER`, `BAD_PACKET` ... |
| `("disconnected", reason)` / `("reconnecting", attempt, delay)` / `("reconnected",)` | |

---

## 7. Veritabanı Şeması (Grup 1)

```sql
PRAGMA journal_mode=WAL;

CREATE TABLE IF NOT EXISTS users (
    username        TEXT PRIMARY KEY,
    salt            BLOB NOT NULL,
    password_hash   BLOB NOT NULL,
    failed_attempts INTEGER NOT NULL DEFAULT 0,
    lockout_until   REAL    NOT NULL DEFAULT 0,
    role            TEXT    NOT NULL DEFAULT 'user'   -- admin, user, viewer
);

CREATE TABLE IF NOT EXISTS messages (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    msg_id     TEXT NOT NULL UNIQUE,
    sender     TEXT NOT NULL,
    receiver   TEXT NOT NULL DEFAULT '',      -- '' = genel sohbet
    timestamp  TEXT NOT NULL,                 -- HH:MM:SS
    payload    TEXT NOT NULL,
    created_at REAL NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_messages_receiver ON messages(receiver);
CREATE INDEX IF NOT EXISTS idx_messages_sender   ON messages(sender);
```

Eski `chat.db` dosyalarında `role` sütunu yoktur. `init_db()` sütun eksikse `ALTER TABLE users ADD COLUMN role TEXT NOT NULL DEFAULT 'user'` ile ekler.
