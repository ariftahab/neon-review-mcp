# /// script
# requires-python = ">=3.11"
# dependencies = ["mcp>=2.3"]
# ///
"""Neon review MCP sunucusu: Claude Code'dan Antigravity CLI (agy) üzerinden Gemini 4 Neon'a review yaptırır.

Tasarım:
- Dosya ve diff içeriğini sunucu kendisi okuyup isteme gömer; agy'ye araç kullanma yetkisi verilmez
  (--dangerously-skip-permissions yok, --mode plan, --sandbox, boş geçici çalışma klasörü). Neon yalnız okur, yazamaz.
- İstem stdin'den stream-json olarak gider: Windows'ta komut satırı ~32 bin karakterle sınırlı.
- Yalnız çalışma dizininin içindeki dosyalar okunur. Hariç klasörler (varsayılan data/) ve sır içerebilecek
  dosyalar (.env*, anahtarlar, kimlik dosyaları) ne dosya olarak ne diff'te isteme girer.

Ayarlar (ortam değişkeni, hepsi isteğe bağlı):
  AGY_PATH                agy'nin yolu (PATH'te ya da winget klasöründe değilse)
  NEON_MODEL              varsayılan model (varsayılan: gemini-4-neon-high)
  NEON_HARIC_KLASORLER    virgülle ayrılmış, isteme girmeyecek klasör adları (varsayılan: data)
Boş değer varsayılan sayılır (plugin userConfig'i boş bırakılınca).

Çalıştırma: uv run --script server.py   (Claude Code bunu stdio MCP sunucusu olarak başlatır)
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path, PurePath

from mcp.server.mcpserver import MCPServer
from mcp.types import ToolAnnotations

AGY_WINGET = (Path(os.environ.get("LOCALAPPDATA", "")) / "Microsoft/WinGet/Packages"
              / "Google.AntigravityCLI_Microsoft.Winget.Source_8wekyb3d8bbwe/agy.exe")
def _ayar(ad: str) -> str | None:
    """Ortam değişkeni; boş ya da çözülmemiş plugin değişkeni (${user_config.x}) ise None."""
    deger = (os.environ.get(ad) or "").strip()
    return None if not deger or deger.startswith("${") else deger


VARSAYILAN_MODEL = _ayar("NEON_MODEL") or "gemini-4-neon-high"
DOSYA_SINIRI = 200_000          # tek dosya, karakter
TOPLAM_SINIR = 600_000          # istemin tamamı, karakter

# Her zaman hariç: araç / ortam klasörleri. Projeye özel olanlar NEON_HARIC_KLASORLER ile (varsayılan data).
SABIT_KLASOR = {".git", ".venv", "venv", "node_modules", ".ssh", ".aws", ".gnupg", ".azure", ".kube"}
YASAK_AD = {"credentials.json", "settings.local.json", "oauth_creds.json", "id_rsa", "id_ed25519", "id_ecdsa",
            ".npmrc", ".pypirc", ".netrc", ".git-credentials", "secrets.toml", "secrets.json"}
YASAK_UZANTI = {".pem", ".key", ".p12", ".pfx", ".p8", ".jks", ".keystore", ".kdbx"}


def _haric_klasorler() -> set[str]:
    ek = _ayar("NEON_HARIC_KLASORLER") or "data"
    return SABIT_KLASOR | {k.strip().lower() for k in ek.split(",") if k.strip()}


SISTEM = """Sen kıdemli bir kod ve doküman reviewer'ısın. Türkçe yaz; ML ve yazılım terimleri İngilizce kalabilir.
Kurallar:
- Araç kullanma, dosya okumaya ya da değiştirmeye çalışma: incelenecek her şey bu mesajın içinde.
- Bulguları önem sırasına göre ver (kritik / önemli / küçük). Her bulguda dosya ve mümkünse satır, sorun ve somut öneri olsun.
- Emin olmadığın şeyi kesinmiş gibi yazma; "doğrulanmalı" diye işaretle. Mesajda olmayan bir şeyi varsayma.
- Sorun yoksa bunu açıkça söyle; bulgu uydurma.
- Yazım, noktalama, kelime seçimi ve üslup gibi dil konularına takılma; bunları bulgu olarak yazma. Yalnız işin
  doğruluğuna, eksikliğine, tutarlılığına ve hatalarına bak."""

mcp = MCPServer("neon", instructions="neon_review: Gemini 4 Neon'a (Antigravity CLI) kod / doküman review'ı yaptırır.")


def _agy() -> str:
    for aday in (_ayar("AGY_PATH"), shutil.which("agy"), str(AGY_WINGET)):
        if aday and (Path(aday).is_file() or shutil.which(aday)):
            return aday
    raise RuntimeError("agy bulunamadı. Antigravity CLI'yi kur (Windows: 'winget install --id Google.AntigravityCLI "
                       "--exact') ya da AGY_PATH ortam değişkenine agy'nin yolunu yaz.")


def _yasak_mi(goreli: PurePath) -> str | None:
    """Çalışma dizinine göreli yol isteme giremiyorsa nedenini döndürür."""
    klasorler = {p.lower() for p in goreli.parts[:-1]}
    if klasorler & _haric_klasorler():
        return "hariç tutulan klasörde"
    ad = goreli.name.lower()
    if ad.startswith(".env") or ad in YASAK_AD or PurePath(ad).suffix in YASAK_UZANTI:
        return "sır içerebilecek dosya"
    return None


def _dosya_bolumu(kok: Path, dosyalar: list[str]) -> tuple[str, list[str]]:
    parcalar, atlanan = [], []
    for d in dosyalar:
        yol = (kok / d).resolve()                      # ../ ve symlink'ler burada çözülür
        if not yol.is_relative_to(kok):
            atlanan.append(f"{d} (çalışma dizini dışında)"); continue
        neden = _yasak_mi(yol.relative_to(kok))
        if neden:
            atlanan.append(f"{d} ({neden})"); continue
        if not yol.is_file():
            atlanan.append(f"{d} (dosya yok)"); continue
        metin = yol.read_text(encoding="utf-8", errors="replace")
        if len(metin) > DOSYA_SINIRI:
            atlanan.append(f"{d} ({len(metin)} karakter, sınır {DOSYA_SINIRI})"); continue
        parcalar.append(f"### Dosya: {d}\n```\n{metin}\n```")
    return "\n\n".join(parcalar), atlanan


def _diff_haric_desenleri() -> list[str]:
    desen = [f":(exclude,glob)**/{k}/**" for k in sorted(_haric_klasorler())]
    desen += [":(exclude,glob)**/.env*"] + [f":(exclude,glob)**/{a}" for a in sorted(YASAK_AD)]
    desen += [f":(exclude,glob)**/*{u}" for u in sorted(YASAK_UZANTI)]
    return desen


def _diff(kok: Path, aralik: str) -> str:
    if aralik.startswith("-"):
        raise RuntimeError(f"geçersiz diff aralığı: {aralik!r}")
    sonuc = subprocess.run(["git", "-C", str(kok), "diff", aralik, "--", ".", *_diff_haric_desenleri()],
                           capture_output=True, text=True, encoding="utf-8", errors="replace")
    if sonuc.returncode != 0:
        raise RuntimeError(f"git diff {aralik} başarısız: {sonuc.stderr.strip()[:300]}")
    return sonuc.stdout


def _istem(kok: Path, talimat: str, dosyalar: list[str] | None, diff_araligi: str | None) -> tuple[str, list[str]]:
    bolumler = [SISTEM, f"## Görev\n{talimat}"]
    atlanan: list[str] = []
    if diff_araligi:
        d = _diff(kok, diff_araligi)
        bolumler.append(f"## Diff ({diff_araligi})\n```diff\n{d}\n```" if d.strip() else f"## Diff ({diff_araligi})\n(boş)")
    if dosyalar:
        metin, atlanan = _dosya_bolumu(kok, dosyalar)
        if metin:
            bolumler.append("## Dosyalar\n" + metin)
    return "\n\n".join(bolumler), atlanan


# readOnlyHint: depoda hiçbir şey değiştirmez; openWorldHint: içerik dış bir modele (Google) gider.
@mcp.tool(annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=True))
def neon_review(talimat: str, dosyalar: list[str] | None = None, diff_araligi: str | None = None,
                calisma_dizini: str | None = None, model: str = VARSAYILAN_MODEL,
                zaman_asimi_sn: int = 900) -> str:
    """Gemini 4 Neon'a (Antigravity CLI üzerinden) review yaptırır ve cevabını döndürür.

    talimat: Neon'dan ne istendiği (ör. "bu şemayı issue'daki kapsama göre incele").
    dosyalar: calisma_dizini'ne göre göreli dosya yolları; içerikleri isteme gömülür. Çalışma dizini dışındaki,
              hariç klasörlerdeki (varsayılan data/) ve sır içerebilecek dosyalar atlanır.
    diff_araligi: git diff aralığı, ör. "main...HEAD" ya da "HEAD~1"; aynı dosyalar diff'ten de çıkarılır.
    calisma_dizini: depo kökü; verilmezse Claude Code'un proje klasörü (CLAUDE_PROJECT_DIR), o da yoksa sunucunun
                    çalıştığı klasör.
    model: agy model kimliği (ör. gemini-4-neon-low|medium|high|xhigh).
    zaman_asimi_sn: Neon'un cevap için en fazla bekleyeceği süre. Uzun istemlerde birkaç dakika sürebilir.
    """
    kok = Path(calisma_dizini or _ayar("CLAUDE_PROJECT_DIR") or os.getcwd()).resolve()
    istem, atlanan = _istem(kok, talimat, dosyalar, diff_araligi)
    if len(istem) > TOPLAM_SINIR:
        return f"İstem çok uzun ({len(istem)} karakter, sınır {TOPLAM_SINIR}). Dosya sayısını ya da diff aralığını daralt."

    satir = json.dumps({"event": "user", "message": {"content": istem}}, ensure_ascii=False) + "\n"
    komut = [_agy(), "--input-format", "stream-json", "--output-format", "stream-json", "--model", model,
             "--mode", "plan", "--sandbox", "--disable-slash-commands", "--print-timeout", f"{zaman_asimi_sn}s"]
    with tempfile.TemporaryDirectory(prefix="neon_review_") as bos:      # repo agy'nin çalışma alanına girmez
        try:
            p = subprocess.run(komut, input=satir.encode("utf-8"), capture_output=True, cwd=bos,
                               timeout=zaman_asimi_sn + 60)
        except subprocess.TimeoutExpired:
            return f"Neon {zaman_asimi_sn} sn içinde cevap vermedi."
    sonuc = None
    for s in p.stdout.decode("utf-8", errors="replace").splitlines():
        try:
            olay = json.loads(s)
        except json.JSONDecodeError:
            continue
        if isinstance(olay, dict) and olay.get("event") == "result":
            sonuc = olay.get("result") or {}
    if sonuc is None:
        return f"agy sonuç döndürmedi (çıkış kodu {p.returncode}): {p.stderr.decode('utf-8', 'replace')[-500:]}"
    alt = (f"\n\n---\nmodel: {model} · durum: {sonuc.get('status')} · süre: {sonuc.get('duration_seconds') or 0:.0f} sn"
           f" · istem: {len(istem)} karakter · konuşma: {sonuc.get('conversation_id')}")
    if atlanan:
        alt += "\nisteme girmeyen dosyalar: " + "; ".join(atlanan)
    if sonuc.get("status") != "SUCCESS":
        return f"Neon hata döndürdü: {sonuc.get('error') or '(açıklama yok)'}{alt}"
    return (sonuc.get("response") or "").strip() + alt


if __name__ == "__main__":
    mcp.run()
