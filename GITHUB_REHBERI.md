# GitHub Rehberi — RelayHub Ekibi

Bu rehber iki bölüm: **A) Lider (Ahsen) bir kez yapar** · **B) Her üye yapar**.
Komut satırı bilmek gerekmiyor; her şey GitHub web sitesi ve **GitHub Desktop** programıyla yapılır.

---

## A) LİDER — Kurulum (1 Aralık, yaklaşık 30 dakika)

### A1. Repoyu oluştur
1. github.com → sağ üstte **+** → **New repository**
2. Repository name: `relayhub`
3. Description: `COME413 Group 10 — Simple Chat Application (Phase 2)`
4. **Public** (repo herkese açık; sadece eklenen üyeler kod yükleyebilir).
5. "Add a README", ".gitignore" ve "license" seçeneklerinin **hepsini boş bırak** (bizde zaten var).
6. **Create repository**

### A2. İskelet dosyalarını yükle (Git kurmadan)
1. Yeni repo sayfasında **"uploading an existing file"** bağlantısına tıkla.
2. Bilgisayarında `computer-network\relayhub` klasörünü aç. **İçindekilerin hepsini** seç (klasörün kendisini değil, içini: `.gitignore`, `tests`, `tools`, `results`, `.py` ve `.md` dosyaları) ve tarayıcıya sürükle.
3. Alttaki "Commit changes" kutusuna şunu yaz: `Initial skeleton: protocol contract, tasks, module stubs`
4. **Commit changes**
5. Kontrol: Repo ana sayfasında `tests/` ve `tools/` klasörleri ile `.gitignore` görünmeli. `.gitignore` gelmediyse **Add file → Upload files** ile onu ayrıca yükle.

### A3. Üyeleri ekle
1. Repo → **Settings** → **Collaborators** → **Add people**
2. 10 üyenin GitHub kullanıcı adlarını tek tek ekle (WhatsApp'tan iste).
3. Üyelere davet e-postası gider. **Kabul etmeden repoyu göremezler**, bunu WhatsApp'ta hatırlat.

### A4. main dalını koru (kuruldu ✅)
Repo → **Settings** → **Rules** → **Rulesets** → `protect-main` kuralı açık:
- **Require a pull request before merging**, **1 onay** gerekli. PR'ı açan kişi kendi PR'ını onaylayamaz.
- **Restrict updates**: main'i sadece **lider (repo sahibi)** güncelleyebilir, o da sadece PR birleştirerek. Yani **Merge butonunu sadece lider görür ve kullanır.**
- Silme ve force push engelli.

**Rol dağılımı:**
| Adım | Kim | Ne yapar |
|---|---|---|
| PR açar | Kodu yazan üye | Kendi dalından main'e PR |
| **Approve** | İnceleyen grup (G1→G2, G2→G3, G3→G4, G4→G5, G5→G1) | Kodu kontrol eder, onaylar |
| **Merge** | Sadece lider | Aşağıdaki kontrol listesine bakar ve birleştirir |

> ✅ Repo **Public** olduğu için bu kural ücretsiz hesapta da çalışır. Herkes, lider dahil, main'e sadece PR ile yazar.
> Herkese açık repoya **şifre, `.pem` anahtarı, okul numarası veya telefon numarası yüklemeyin.**

### A5. Görev panosu — ekran görüntüsündeki "Create project" penceresi
GitHub **Projects**, her görevin bir kart olduğu bir Trello panosu gibi çalışır. "Kim neyi yaptı, ne bitti?" sorusuna buradan cevap verilir ve Member Sheet için de kanıt olur.

1. Repo → **Projects** sekmesi → **New project** (ekran görüntüsündeki pencere açılır).
2. Soldan **Featured → Kanban** şablonunu seç. (Alternatif: "Start from scratch → Board".)
3. Proje adı: `RelayHub Faz 2` → **Create project**
4. Sütunlar: **Todo · In Progress · In Review · Done**. Kanban şablonunda zaten benzerleri var; adlarını bu şekilde düzenle.
5. Sağ üstte **⋯ → Settings → Custom fields** bölümünden iki alan ekle:
   - **Grup** (Single select: G1, G2, G3, G4, G5, Lider)
   - **Bitiş** (Date)
6. Her görev için bir **Issue** aç (Repo → **Issues** → **New issue**) ve projeye bağla. Başlık önerileri (GOREVLER.md'den):

| Issue başlığı | Grup | Bitiş |
|---|---|---|
| [G2] protocol.py — constants and packet helpers | G2 | 2 Ara |
| [G1] database.py — schema + 8 methods | G1 | 5 Ara |
| [G1] test_database.py — 5 tests | G1 | 6 Ara |
| [G2] security.py — hashing, lockout, sanitize, validate, rate limit | G2 | 5 Ara |
| [G2] TLS 1.3 contexts + cert instructions | G2 | 8 Ara |
| [G2] test_protocol.py + test_security.py — 6 tests | G2 | 6 Ara |
| [G3] reliability.py — PacketBuffer, PendingTracker, DuplicateFilter, backoff, Heartbeat | G3 | 5 Ara |
| [G3] test_reliability.py — 6 tests | G3 | 6 Ara |
| [G3] client_net.py — ClientConnection | G3 | 9 Ara |
| [G3] test_client_net.py — reconnect test | G3 | 10 Ara |
| [G4] server.py — listener, sessions, safe_send, broadcast | G4 | 6 Ara |
| [G4] server.py — worker thread + LOGIN/KICKED | G4 | 8 Ara |
| [G4] server.py — dispatcher (store-before-broadcast) | G4 | 8 Ara |
| [G4] test_server.py — 3 tests | G4 | 9 Ara |
| [G5] client.py — login window | G5 | 5 Ara |
| [G5] client.py — chat window + status icons | G5 | 9 Ara |
| [G5] connect GUI to client_net | G5 | 11 Ara |
| [G5] test_client_logic.py — 2 tests | G5 | 11 Ara |
| [G1] stress_test.py + experiments E1–E4 | G1 | 13 Ara |
| [G1] plot_results.py — 3 figures | G1 | 14 Ara |
| [G2] security_checks.py + Wireshark (S1–S6, TLS) | G2 | 14 Ara |
| [G3] failure_checks.md (R3–R6) | G3 | 14 Ara |
| [G5] README + screenshots | G5 | 14 Ara |

7. Her issue'yu ilgili kişiye **Assignees** ile ata. Kart sütunları:
   - Kişi işe başlayınca: **In Progress**
   - PR açınca: **In Review**
   - Birleşince: **Done** (otomatik)

### A6. Lider olarak her gün (5 dakika)
- **Pull requests** sekmesi: onay bekleyen veya onaylanmış PR var mı? Onaylı olanı **Merge pull request** → **Create a merge commit** ile birleştir. (Squash kullanma; herkesin commit'i ayrı görünsün, katkı kanıtı bu.)
- **Merge'den önce lider kontrol listesi** (kod bilgisi gerekmez):
  - [ ] PR'da yeşil **Approved** var mı? (Başka gruptan biri onaylamış olmalı)
  - [ ] Açıklamada kapattığı issue yazıyor mu? (`Closes #7`)
  - [ ] **Files changed** sekmesinde sadece o grubun kendi dosyaları mı değişmiş? Başka grubun dosyası değiştiyse sor.
  - [ ] Açıklamada "testler geçti" yazıyor mu?
  - [ ] Birleştirme sırasına uyuyor mu? `protocol` → `database` & `security` → `reliability` → `server` → `client_net` → `client` → `tools`
  - [ ] Ekranda "This branch has conflicts" yazıyorsa **birleştirme**; PR sahibine "Update from main yapıp çakışmayı çöz" de.
- **Projects** panosu: "In Progress"te 2 günden uzun kalan kart var mı? O kişiye sor.
- **Insights → Contributors**: kim ne kadar commit atmış. Member Sheet'te kullanılacak.

---

## B) HER ÜYE — Kurulum ve Günlük Çalışma

### B1. Bir kez kurulum (1 Aralık)
1. GitHub hesabın yoksa github.com'dan aç. Kullanıcı adını lidere gönder.
2. E-postana gelen **repo davetini kabul et**.
3. **Python 3.11+** kur (python.org). Kurulumda **"Add Python to PATH"** kutusunu işaretle.
4. **GitHub Desktop** kur (desktop.github.com) ve GitHub hesabınla giriş yap.
5. **VS Code** kur (code.visualstudio.com) ve "Python" eklentisini yükle.
6. GitHub Desktop → **File → Clone repository** → `relayhub` → klasör olarak `Belgeler\GitHub\relayhub` seç.
   > OneDrive / Masaüstü içindeki klasörleri **seçme**: OneDrive senkronizasyonu git dosyalarını bozabilir.
7. Kontrol: VS Code'da klasörü aç, Terminal'e `python -m unittest discover tests -v` yaz. "OK (skipped=7)" görmelisin.

### B2. Göreve başlarken (her görev için bir kez)
1. GitHub Desktop'ta üstte **Current branch: main** olduğundan emin ol → **Fetch origin** → **Pull origin** (en güncel hali al).
2. **Current branch → New branch** → isim: `g<grup>-<isim>-<konu>`, örnek `g3-rana-packetbuffer` → **Create branch** → **Publish branch**.
3. Projects panosunda kartını **In Progress** sütununa taşı.

### B3. Çalışırken (günde en az 1 kez)
1. Kodunu VS Code'da yaz. **Sadece kendi dosyalarına dokun.** Başka grubun dosyasında bir hata görürsen değiştirme, ona haber ver.
2. Testleri çalıştır: `python -m unittest discover tests -v`
3. GitHub Desktop'ta sol tarafta değişen dosyalar görünür. Alta kısa bir açıklama yaz:
   `[G3] PacketBuffer: handle split UTF-8 characters`
4. **Commit to g3-rana-packetbuffer** → **Push origin**.
   > Küçük ve sık commit at. "Hepsini son gün tek commit" yapma; katkın görünmez olur.
5. main'deki yenilikleri kendi dalına almak için (her gün): **Branch → Update from main**.

### B4. İş bitince: Pull Request
1. GitHub Desktop → **Create Pull Request** (tarayıcıda açılır).
2. Başlık: `[G3] PacketBuffer and PendingTracker`
3. Açıklama:
   ```
   Closes #7

   Ne yaptım:
   - ...
   Test:
   - python -m unittest discover tests → 6 test geçti
   ```
   (`#7` = issue numarası; PR birleşince issue otomatik kapanır.)
4. Sağda **Reviewers**: inceleyecek grubun üyelerini seç. Sıra: G1→G2'yi, G2→G3'ü, G3→G4'ü, G4→G5'i, G5→G1'i inceler.
5. **Create pull request** → kartını **In Review**'a taşı → WhatsApp'a "PR açtım, #12" yaz.

### B5. Başkasının PR'ını incelerken
1. PR → **Files changed** sekmesi.
2. Kontrol listesi:
   - [ ] Fonksiyon adları ve parametreleri PROTOKOL.md ile aynı mı?
   - [ ] Sabit sayı yazılmış mı? (`5000`, `1024` gibi değerler `protocol.py`'den gelmeli)
   - [ ] `print` var mı?
   - [ ] Testler var mı ve anlamlı mı?
   - [ ] (İstersen) Kendi bilgisayarında dalı aç ve testleri çalıştır: GitHub Desktop → Current branch → o dalı seç.
3. Bir satıra yorum yazmak için satırın yanındaki **+** işaretine tıkla.
4. **Review changes** → **Approve** (sorun yoksa) veya **Request changes** (düzeltilmesi gereken varsa).

### B6. Çakışma (conflict) çıkarsa
GitHub Desktop "conflict" derse panik yok:
1. Dosyayı VS Code'da aç. `<<<<<<<`, `=======`, `>>>>>>>` işaretli bölümleri gör.
2. Hangi kodun kalacağına karar ver (emin değilsen o satırı yazan kişiye sor), işaretleri sil, kaydet.
3. GitHub Desktop → **Continue merge** → Push.
4. Çözemezsen WhatsApp'a ekran görüntüsü at, **hiçbir şeyi silme.**

---

## Altın Kurallar
1. **main'e doğrudan commit yok**, her şey PR ile.
2. Herkes **kendi hesabından** commit atar. Arkadaşının kodunu kendi hesabından yükleme; Member Sheet buna göre değerlendirilecek.
3. `chat.db`, `.pem`, `results/` git'e girmez (`.gitignore` bunları zaten engelliyor).
4. Fonksiyon adı veya paket alanı değişecekse önce lidere sor. **PROTOKOL.md sözleşmedir.**
5. Takıldığın yerde 1 saatten fazla bekleme, gruba yaz.
