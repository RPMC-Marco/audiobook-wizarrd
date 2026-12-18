"""Archive in Downloads entpacken. Usenet entpackt SABnzbd selbst; Torrents (auch über Real-Debrid) und Hoster-Downloads
kommen dagegen oft als RAR- oder ZIP-Archiv mit den Audiodateien darin. Entpackt wird mit bsdtar (libarchive, kann RAR
bis RAR5, ZIP und 7z) neben das Archiv; danach wird das Archiv gelöscht, die Prüfung sieht nur noch die Audiodateien."""
import logging
import re
import shutil
import subprocess
from pathlib import Path

log = logging.getLogger("abw.unpack")
ARCHIVE = re.compile(r"\.(rar|zip|7z)$", re.I)
# Weitere Teile eines mehrteiligen Archivs: name.part2.rar, name.r00, name.7z.002, name.z01
LATER_PART = re.compile(r"(\.part0*(?:[2-9]|\d{2,})\.rar|\.r\d\d|\.\d{3}|\.z\d\d)$", re.I)
WORK = ".abw-entpacken"


def archives(folder: Path) -> list[Path]:
    """Erste Teile der Archive im Ordner (ohne die Folgeteile mehrteiliger Archive)."""
    if not folder.is_dir():
        return []
    return sorted(p for p in folder.rglob("*") if p.is_file() and ARCHIVE.search(p.name) and not LATER_PART.search(p.name)
                  and WORK not in p.parts)


def unpack(folder: Path) -> list[str]:
    """Entpackt alle Archive im Ordner. Gibt Fehlermeldungen zurück (leer, wenn alles geklappt hat oder nichts zu tun war).
    Ein Archiv, das sich nicht entpacken lässt, bleibt liegen; die Prüfung meldet dann «Archivteile im Ordner»."""
    errors = []
    for arc in archives(folder):
        work = arc.parent / WORK
        shutil.rmtree(work, ignore_errors=True)  # Rest eines abgebrochenen Versuchs
        work.mkdir()
        try:
            r = subprocess.run(["bsdtar", "-x", "-f", str(arc), "-C", str(work)], capture_output=True, text=True, timeout=3 * 3600)
            if r.returncode != 0:
                raise RuntimeError((r.stderr or "").strip().splitlines()[-1] if r.stderr.strip() else f"Rückgabewert {r.returncode}")
            for item in work.iterdir():
                dest = arc.parent / item.name
                if dest.exists():
                    raise RuntimeError(f"«{item.name}» liegt schon im Ordner")
            for item in list(work.iterdir()):
                item.rename(arc.parent / item.name)
            base = re.sub(r"(\.part0*1)?\.(rar|zip|7z)$", "", arc.name, flags=re.I)
            parts = [arc] + [p for p in arc.parent.iterdir() if p.is_file() and LATER_PART.search(p.name)
                             and re.sub(LATER_PART, "", p.name).removesuffix(".7z").removesuffix(".zip") == base]
            for p in parts:
                p.unlink()
            log.info("%s entpackt", arc)
        except Exception as exc:  # noqa: BLE001 - jedes Archiv für sich
            errors.append(f"{arc.name} liess sich nicht entpacken: {exc}"[:300])
        finally:
            shutil.rmtree(work, ignore_errors=True)
    return errors
