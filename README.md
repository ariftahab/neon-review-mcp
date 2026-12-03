# neon-review-mcp

Claude Code'dan **Gemini 4 Neon**'a (Antigravity) kod ve doküman review'ı yaptıran küçük bir MCP sunucusu.
Claude bir işi bitirince "Neon'a review ettir" dersin; sunucu ilgili dosyaları ve `git diff`'i Neon'a gönderir,
cevabı Claude'a geri getirir.

```
Claude Code ──(MCP: neon_review)──► server.py ──(stdin, stream-json)──► agy (Antigravity CLI) ──► Gemini 4 Neon
```

Tek dosya (`server.py`), bağımlılıkları dosyanın başında (PEP 723). `uv` kendisi kurar; ayrı bir sanal ortam gerekmez.

## Güvenlik

- **Neon'a araç yetkisi verilmez.** `agy` `--mode plan --sandbox` ile, boş bir geçici klasörde çalışır;
  `--dangerously-skip-permissions` kullanılmaz. Dosyaları sunucu kendisi okuyup isteme koyar, Neon yalnız okur.
- **Yalnız çalışma dizininin içi okunur.** `../`, mutlak yol ya da dışarı çıkan symlink reddedilir.
- **İsteme girmeyenler** (hem dosya listesinde hem diff'te):
  - hariç klasörler: `data/` (ayarlanabilir), `.git`, `.venv`, `venv`, `node_modules`, `.ssh`, `.aws`, `.gnupg`, `.azure`, `.kube`
  - `.env` ile başlayan her dosya (`.env.local`, `.env.production` …)
  - `credentials.json`, `settings.local.json`, `oauth_creds.json`, `.npmrc`, `.pypirc`, `.netrc`, `.git-credentials`,
    `secrets.toml`, `secrets.json`, SSH anahtarları (`id_rsa`, `id_ed25519`, `id_ecdsa`)
  - `.pem`, `.key`, `.p12`, `.pfx`, `.p8`, `.jks`, `.keystore`, `.kdbx`

  Atlanan dosyalar cevabın sonunda "isteme girmeyen dosyalar" satırında listelenir.
- **İçerik Google'a gider.** Araç `openWorldHint` ile işaretli. Gizli veri, müşteri verisi ya da sır içeren dosyaları
  review'a verme; filtre yalnız bilinen adları yakalar, dosyanın içine bakmaz.

## Kurulum

Gerekenler: [uv](https://docs.astral.sh/uv/), [Claude Code](https://claude.com/claude-code), Gemini 4 Neon'a
erişimi olan bir Antigravity hesabı ve bu depoya GitHub okuma erişimi.

1. **Antigravity CLI'yi (`agy`) kur.** Windows:
   ```powershell
   winget install --id Google.AntigravityCLI --exact
   ```
   Diğer platformlarda Antigravity belgelerindeki kurulum yolunu kullan. `agy` PATH'te değilse yolunu kurulumda
   `agy_path` ayarına yaz (Windows'ta winget klasörü kendiliğinden bulunur).
2. **Antigravity'de oturum aç.** `agy` masaüstü uygulamasının oturumunu kullanır; giriş yapılmışsa ayrıca bir şey
   gerekmez.
3. **Plugin'i kur.** Claude Code oturumunda:
   ```
   /plugin install neon-review --marketplace ariftahab/neon-review-mcp
   ```
   ya da terminalde iki adımda:
   ```powershell
   claude plugin marketplace add ariftahab/neon-review-mcp
   ```
   ```powershell
   claude plugin install neon-review@neon-review-mcp
   ```
   Depo private olduğu için Claude Code git'i senin GitHub kimliğinle çalıştırır. HTTPS kullanıyorsan önce
   `gh auth login` ve `gh auth setup-git` yap.
4. **Kontrol et:** yeni bir Claude Code oturumunda `/mcp` listesinde `plugin:neon-review:neon` görünmeli.
   Aracın tam adı `mcp__plugin_neon-review_neon__neon_review` (izin kuralı yazacaksan bu adı kullan).

Güncelleme: `claude plugin update neon-review`. Kaldırma: `claude plugin uninstall neon-review`.

**Plugin olmadan** (yalnız MCP sunucusu olarak) da eklenebilir:
```powershell
claude mcp add --scope user neon -- uv run --quiet --script C:/yol/neon-review-mcp/server.py
```

## Kullanım

Claude Code'a doğal dille söylemen yeterli:

- "Neon'a `main...HEAD` diff'ini review ettir."
- "Neon'a `schemas/bulgu.py` ve testlerini issue'daki kapsama göre incelet."

Araç parametreleri:

| Parametre | Ne |
|---|---|
| `talimat` | Neon'dan ne istendiği |
| `dosyalar` | Çalışma dizinine göre göreli dosya yolları; içerikleri isteme gömülür |
| `diff_araligi` | `git diff` aralığı, ör. `main...HEAD`, `HEAD~1` |
| `calisma_dizini` | Depo kökü; verilmezse Claude Code'un proje klasörü (`CLAUDE_PROJECT_DIR`), o da yoksa sunucunun çalıştığı klasör |
| `model` | `gemini-4-neon-low`, `-medium`, `-high` (varsayılan) ya da `-xhigh` |
| `zaman_asimi_sn` | Cevap için en fazla bekleme (varsayılan 900 sn) |

Sınırlar: tek dosya 200 bin, istemin tamamı 600 bin karakter.

## Ayarlar

Kurulumda `--config` ile verilir ya da sonradan Claude Code içinde `/plugin configure neon-review@neon-review-mcp`
ile değiştirilir (`claude plugin configure neon-review` hangilerinin ayarlanmadığını gösterir). Boş ya da hiç
ayarlanmamış değer varsayılan sayılır.

| Plugin ayarı | Ortam değişkeni (plugin'siz kurulum) | Varsayılan | Ne |
|---|---|---|---|
| `model` | `NEON_MODEL` | `gemini-4-neon-high` | Varsayılan model |
| `haric_klasorler` | `NEON_HARIC_KLASORLER` | `data` | Virgülle ayrılmış, isteme girmeyecek proje klasörleri. Sabit liste (`.git`, `.ssh` …) her zaman geçerli. |
| `agy_path` | `AGY_PATH` | PATH'teki `agy`, sonra winget klasörü | `agy`'nin yolu |

Örnek: `claude plugin install neon-review@neon-review-mcp --config haric_klasorler=data,ham_veri`

`calisma_dizini` verilmezse Claude Code'un açık olduğu proje klasörü (`CLAUDE_PROJECT_DIR`), o da yoksa sunucunun
çalıştığı klasör kullanılır.

Neon'un sistem istemi Türkçe ve dil / yazım ayrıntısını bulgu olarak yazmamasını söylüyor; değiştirmek için
`server.py`'deki `SISTEM` metnini düzenle.

## Test

`agy` çağrılmaz; filtreler, diff hariç tutma ve komut satırı sahte bir `subprocess` ile sınanır:

```powershell
uv run --no-project --with "mcp>=2.3" --with pytest pytest -q
```

## Nasıl çalışıyor (neden böyle)

- **İstem stdin'den gider.** `agy -p` stdin okumuyor, Windows komut satırı da ~32 bin karakterle sınırlı. Bu yüzden
  istem `--input-format stream-json` ile tek bir `{"event":"user","message":{"content":...}}` satırı olarak verilir;
  cevap `--output-format stream-json` çıktısındaki `{"event":"result",...}` olayından okunur.
- **Neon'a "dosyayı oku" denmez.** Bu araç izni gerektirir ve izin verilmeyince print modu sessizce biter. İçeriği
  sunucunun gömmesi hem bu sorunu çözer hem Neon'un neyi gördüğünü tam kontrol eder.

## Lisans

MIT, bkz. [LICENSE](LICENSE).
