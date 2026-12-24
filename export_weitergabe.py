"""Erstellt ein ZIP-Paket der gebauten App mit optionalen privaten Daten."""
import argparse
from datetime import datetime
from pathlib import Path
import zipfile

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--mit-privatdaten", action="store_true", help="Projekte, PDFs und Handschriftproben einpacken")
private = parser.parse_args().mit_privatdaten
ROOT = Path(__file__).resolve().parent
build = ROOT / "dist" / "Formelblatt"
if not (build / "Formelblatt.exe").is_file():
    raise SystemExit("Bitte zuerst EXE_erstellen.bat ausführen.")

output = ROOT / "Weitergabe"
output.mkdir(exist_ok=True)
prefix = "PRIVAT" if private else "App"
archive = output / f"Formelblatt_{prefix}_{datetime.now():%Y%m%d_%H%M%S_%f}.zip"
instructions = """FORMELBLATT – START

1. Das ZIP-Archiv vollständig in einen beschreibbaren Ordner entpacken.
2. Formelblatt.exe im entpackten Ordner starten.
3. Für Vorschau und PDF-Erstellung muss LuaLaTeX installiert und im PATH
   verfügbar sein, z. B. über MiKTeX. Bei Bedarf fehlende LaTeX-Pakete
   mit MiKTeX installieren. LuaLaTeX ist nicht in diesem Paket enthalten.

"""
if private:
    instructions += """Die Ordner projects und profiles enthalten die mitgegebenen Projekte und
Schriftprofile. Sie enthalten persönliche Inhalte und Handschriftproben.
Zum Umziehen des Programms beide Ordner mitnehmen. Beim Start wird ein
vorhandenes Projekt geöffnet; weitere unter Datei > Projekt öffnen.
"""
with zipfile.ZipFile(archive, "x", compression=zipfile.ZIP_DEFLATED, compresslevel=5, allowZip64=True) as package:
    def add(path, relative):
        package.write(path, (Path("Formelblatt") / relative).as_posix())
    add(build / "Formelblatt.exe", "Formelblatt.exe")
    for file in (build / "_internal").rglob("*"):
        if file.is_file(): add(file, file.relative_to(build))
    for folder in (("projects", "profiles") if private else ()):
        package.writestr(f"Formelblatt/{folder}/", "")
        root = ROOT / folder
        if root.exists():
            for file in root.rglob("*"):
                if not file.is_file() or ".seiten_cache" in file.parts:
                    continue
                if folder == "projects" and file.name not in ("projekt.json", "vorschau_sauber.pdf", "vorschau_handschrift.pdf", "original.pdf"):
                    continue
                add(file, Path(folder) / file.relative_to(root))
    example = ROOT / "Beispiel_Testprojekt.tex"
    if example.is_file(): add(example, example.name)
    package.writestr("Formelblatt/START_HIER.txt", instructions)
print(f"Weitergabepaket: {archive}")
