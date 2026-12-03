"""server.py testleri. agy çağrılmaz; subprocess sahte cevapla değiştirilir.

Çalıştırma: uv run --with "mcp>=2.3" --with pytest pytest -q
"""
from __future__ import annotations

import json
import subprocess
from pathlib import Path, PurePath

import pytest

import server


@pytest.fixture
def depo(tmp_path: Path) -> Path:
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "a.py").write_text("print('a')\n", encoding="utf-8")
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "gizli.csv").write_text("x\n", encoding="utf-8")
    (tmp_path / ".env.local").write_text("KEY=1\n", encoding="utf-8")
    (tmp_path / "anahtar.pem").write_text("-----\n", encoding="utf-8")
    return tmp_path


# ------------------------------------------------------------------ filtreler
@pytest.mark.parametrize("yol, yasak", [
    ("src/a.py", False),
    ("data/gizli.csv", True),
    ("alt/data/x.csv", True),
    ("data.py", False),                  # klasör değil, dosya adı
    (".env", True), (".env.local", True), ("config/.env.production", True),
    ("anahtar.pem", True), ("deploy/id_ed25519", True), (".npmrc", True),
    (".git/config", True), ("node_modules/x/index.js", True),
])
def test_yasak_mi(yol, yasak):
    assert (server._yasak_mi(PurePath(yol)) is not None) is yasak


def test_haric_klasor_ortam_degiskeni(monkeypatch):
    monkeypatch.setenv("NEON_HARIC_KLASORLER", "veri, ham")
    assert server._yasak_mi(PurePath("veri/x.csv")) is not None
    assert server._yasak_mi(PurePath("ham/x.csv")) is not None
    assert server._yasak_mi(PurePath("data/x.csv")) is None       # varsayılanın yerine geçer
    assert server._yasak_mi(PurePath(".git/config")) is not None  # sabit liste kalır


def test_dosya_bolumu_filtreler(depo):
    metin, atlanan = server._dosya_bolumu(depo, ["src/a.py", "data/gizli.csv", ".env.local", "anahtar.pem", "yok.py"])
    assert "### Dosya: src/a.py" in metin and "print('a')" in metin
    assert "KEY=1" not in metin and "gizli" not in metin.split("### Dosya: src/a.py")[0]
    assert len(atlanan) == 4


def test_calisma_dizini_disi_okunmaz(depo, tmp_path_factory):
    dis = tmp_path_factory.mktemp("dis") / "sir.txt"
    dis.write_text("SIR\n", encoding="utf-8")
    metin, atlanan = server._dosya_bolumu(depo, [str(dis), f"../{dis.parent.name}/sir.txt", "src/../../x"])
    assert metin == ""
    assert all("çalışma dizini dışında" in a for a in atlanan)


# ------------------------------------------------------------------ diff
def _git(kok: Path, *arg: str) -> None:
    subprocess.run(["git", "-C", str(kok), *arg], check=True, capture_output=True)


def test_diff_sir_ve_haric_klasoru_cikarir(depo):
    _git(depo, "init", "-q"); _git(depo, "config", "user.email", "t@t"); _git(depo, "config", "user.name", "t")
    _git(depo, "add", "-A"); _git(depo, "commit", "-qm", "ilk")
    (depo / "src" / "a.py").write_text("print('b')\n", encoding="utf-8")
    (depo / "data" / "gizli.csv").write_text("y\n", encoding="utf-8")
    (depo / ".env.local").write_text("KEY=2\n", encoding="utf-8")
    (depo / "anahtar.pem").write_text("=====\n", encoding="utf-8")
    d = server._diff(depo, "HEAD")
    assert "src/a.py" in d
    assert "gizli.csv" not in d and ".env.local" not in d and "anahtar.pem" not in d


def test_diff_secenek_enjeksiyonu_reddedilir(depo):
    with pytest.raises(RuntimeError, match="geçersiz diff aralığı"):
        server._diff(depo, "--output=x.txt")


# ------------------------------------------------------------------ agy çağrısı
class _Sahte:
    def __init__(self, stdout: str, returncode: int = 0):
        self.stdout, self.stderr, self.returncode = stdout.encode("utf-8"), b"", returncode


def test_neon_review_komut_ve_cevap(depo, monkeypatch):
    yakalanan = {}

    def sahte_run(komut, **kw):
        yakalanan["komut"], yakalanan["girdi"], yakalanan["cwd"] = komut, kw["input"].decode("utf-8"), kw["cwd"]
        olay = {"event": "result", "result": {"status": "SUCCESS", "response": "Sorun yok.", "duration_seconds": 3}}
        return _Sahte("başka satır\n" + json.dumps(olay) + "\n")

    monkeypatch.setattr(server, "_agy", lambda: "agy")
    monkeypatch.setattr(server.subprocess, "run", sahte_run)
    cevap = server.neon_review("incele", dosyalar=["src/a.py", ".env.local"], calisma_dizini=str(depo))

    komut = yakalanan["komut"]
    assert {"--mode", "plan", "--sandbox"} <= set(komut)
    assert not any("dangerously" in k for k in komut)
    assert Path(yakalanan["cwd"]).resolve() != depo                 # agy depoda değil, boş klasörde çalışır
    istem = json.loads(yakalanan["girdi"])["message"]["content"]
    assert "print('a')" in istem and "KEY=1" not in istem
    assert cevap.startswith("Sorun yok.") and ".env.local" in cevap


def test_neon_review_sonuc_yoksa(depo, monkeypatch):
    monkeypatch.setattr(server, "_agy", lambda: "agy")
    monkeypatch.setattr(server.subprocess, "run", lambda komut, **kw: _Sahte("{}\n", returncode=1))
    assert "agy sonuç döndürmedi" in server.neon_review("x", calisma_dizini=str(depo))


def test_agy_bulunamazsa_acik_hata(monkeypatch, tmp_path):
    monkeypatch.setenv("AGY_PATH", str(tmp_path / "yok.exe"))
    monkeypatch.setattr(server.shutil, "which", lambda _: None)
    monkeypatch.setattr(server, "AGY_WINGET", tmp_path / "o-da-yok.exe")
    with pytest.raises(RuntimeError, match="agy bulunamadı"):
        server._agy()


# ------------------------------------------------------------------ plugin ayarları
@pytest.mark.parametrize("deger, beklenen", [
    (None, None), ("", None), ("  ", None), ("${user_config.model}", None), ("gemini-4-neon-low", "gemini-4-neon-low"),
])
def test_ayar_bos_ve_cozulmemis_degeri_yok_sayar(monkeypatch, deger, beklenen):
    if deger is None:
        monkeypatch.delenv("NEON_X", raising=False)
    else:
        monkeypatch.setenv("NEON_X", deger)
    assert server._ayar("NEON_X") == beklenen


def test_cozulmemis_haric_klasor_varsayilana_doner(monkeypatch):
    monkeypatch.setenv("NEON_HARIC_KLASORLER", "${user_config.haric_klasorler}")
    assert server._yasak_mi(PurePath("data/x.csv")) is not None


def test_calisma_dizini_claude_project_dir(depo, monkeypatch):
    yakalanan = {}
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(depo))
    monkeypatch.setattr(server, "_agy", lambda: "agy")

    def sahte_run(komut, **kw):
        yakalanan["istem"] = json.loads(kw["input"].decode("utf-8"))["message"]["content"]
        return _Sahte(json.dumps({"event": "result", "result": {"status": "SUCCESS", "response": "ok"}}) + "\n")

    monkeypatch.setattr(server.subprocess, "run", sahte_run)
    server.neon_review("x", dosyalar=["src/a.py"])
    assert "print('a')" in yakalanan["istem"]
