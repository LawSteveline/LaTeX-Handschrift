# LaTeX-Handschrift – Formelblatt

Lokaler Windows-Prototyp für eine zweispaltige LaTeX-Formelsammlung mit sauberer und handschriftlicher Vorschau, Glyphen-Schablone und PDF-Export.

## In ChatGPT-Fachprojekten verwenden

1. `Prompt_Formelsammlung.txt` als Datei zu jedem gewünschten ChatGPT-Fachprojekt hinzufügen.
2. Den Inhalt von `ChatGPT_Projektanweisung.txt` in den Einstellungen des jeweiligen ChatGPT-Projekts unter **Anweisungen** hinterlegen. Bestehende Fachanweisungen können dort ergänzt werden.
3. Im entsprechenden Projekt ausdrücklich eine „Formelsammlung für die Formelblatt-App“ anfordern. Den gelieferten LaTeX-Text in den Editor der App einfügen.
4. Wenn Codex die Referenzdatei oder Projektanweisung wegen einer App-Änderung aktualisiert, die Datei beziehungsweise den Anweisungstext in jedem betroffenen ChatGPT-Projekt manuell auf den neuen Stand bringen. Bereits hochgeladene Kopien werden durch lokale Änderungen nicht automatisch aktualisiert.

## Visueller Editor

Beim Aktualisieren der Handschrift misst die App in zweispaltigen Dokumenten umrahmte `fbox`-/`minipage`-Blöcke in beiden Schriften und verwendet gemeinsame Blockhöhen. Die gemeinsame Berechnung benötigt zusätzliche Satzläufe. Bei nicht synchronisierbaren Spalten- oder Seitenwechseln wird eine Fehlermeldung angezeigt; andere Layoutkonstruktionen werden dadurch nicht automatisch angeglichen.

Über **Ansicht → Visueller Editor** öffnest du den zusätzlichen, verschiebbaren Editor. Er verwendet denselben Quelltext wie die LaTeX-Quelle. Text und einfache Formeln lassen sich dort anklicken und bearbeiten; markierter Text kann über **Start** formatiert oder über **Einfügen** als Formel beziehungsweise Kasten eingefügt werden. Die saubere PDF-Vorschau wird bei aktivierter Live-Vorschau nach einer kurzen Schreibpause neu gesetzt. Die Handschrift wird weiterhin bewusst über **Handschrift aktualisieren** erzeugt.

Im visuellen Editor lösen geschriebene Wörter keine automatischen Formel-Kurzbefehle aus. Befehls-Tastenkürzel verwenden Strg; Pfeiltasten, Umschalt-Markierung und Löschtasten dienen weiterhin der normalen Bearbeitung. Sonderzeichen im normalen Text werden für LaTeX maskiert. Im Formelfeld haben Hoch- und Tiefstellung weiterhin ihre mathematische Funktion.

Gespeicherte App-Skizzen und einfache, isoliert setzbare TikZ-Zeichnungen erscheinen nach einem separaten LuaLaTeX-Satz als scharfe Vektorvorschau; dafür wird die LaTeX-Dokumentklasse `standalone` benötigt. Anklicken zeigt den bearbeitbaren LaTeX-Code; beim Verlassen wird die Grafik neu gesetzt. Bei einem Fehler bleibt der Code sichtbar. Ändert man den Code einer gespeicherten App-Skizze direkt, stimmen ihre internen Skizzendaten nicht mehr mit dem Code überein und sie lässt sich nicht ohne Weiteres grafisch weiterbearbeiten. Wenn benötigte Pakete, eigene Makros oder andere Abhängigkeiten fehlen, bleibt die Codeansicht verfügbar. Die saubere PDF zeigt das tatsächliche Ergebnis des gesamten Dokuments.

Unter **Bibliotheken → Mindmap und Graphen → Mindmap** öffnet sich der Skizzeneditor mit einem Startknoten. Über das Plus am ausgewählten Knoten oder **+ Knoten** ergänzt du einen verbundenen Knoten. Technische `% FORMELBLATT-...`-Zeilen bleiben für Skizzendaten und Paketangaben im Quelltext erhalten; in der visuellen Ansicht werden sie ausgeblendet.

## Freihand zeichnen

Im Reiter **Zeichnen** wählst du Stift, Textmarker, Radierer oder Auswahl sowie Farbe und Stärke. Zeichne mit Stift oder Maus direkt in **LaTeX sauber**, **Meine Handschrift** oder im Skizzeneditor. Mit **Navigieren** verschiebst du die Ansicht mit gedrückter linker Maustaste; in Skizzen funktioniert das Ziehen auf einer freien Rasterfläche. In **Auswahl** markierst du Striche einzeln oder ziehst ein Auswahlfenster auf: von links nach rechts werden vollständig umschlossene Striche ausgewählt, von rechts nach links auch berührte. Markierte Freihandstriche kannst du gemeinsam verschieben, mit Entf löschen sowie über Farbe und Stärke verändern. Im Skizzeneditor erfasst die Bereichsauswahl zusätzlich Bauteile und Verbindungen; die Zeichenregler verändern nur Freihandstriche. `Strg+Z` und `Strg+Y` arbeiten in der jeweils aktiven Zeichenfläche. Der Radierer entfernt einen ganzen berührten Strich. Unterstützte Stiftereignisse speichern auch den Druck.

Seitennotizen liegen getrennt vom LaTeX im Projekt und werden in beide PDF-Exporte als Vektorgrafik übernommen. Der `.tex`-Export enthält diese Seitennotizen nicht; Freihand innerhalb einer App-Skizze wird dagegen als TikZ mit exportiert. Seitennotizen sind an Seitennummer und Position gebunden: Nach Umbrüchen oder Seitenformatänderungen ihre Lage prüfen. Falls Notizen auf einer nicht mehr vorhandenen Seite oder außerhalb des neuen Formats liegen, wird der PDF-Export mit einer Meldung abgebrochen, damit nichts unbemerkt fehlt.

Der Editor ist ein erster Bearbeitungsmodus und kein vollständiger Word-Ersatz: Er zeigt keine echte Seitendarstellung, sondern eine bearbeitbare Dokumentansicht. Graue Bereiche stehen für nicht unterstützten LaTeX-Code und bleiben unverändert; komplexe Umgebungen und positioniert importierte PDFs müssen im Quelltext bearbeitet werden. Sehr große Dokumente über 250.000 Zeichen werden zum Schutz der Bedienbarkeit noch nicht visuell geöffnet. Formeln können durch den Formeleditor beim Bearbeiten umformatiert werden; prüfe daher das Ergebnis in der PDF-Vorschau. Der Formeleditor MathLive wird lokal mitgeliefert und benötigt keine Internetverbindung.

## Voraussetzungen und Start

Nach dem Klonen unter Windows im Projektordner eine Python-Umgebung einrichten und die App starten. Für beide Startvarianten wird LuaLaTeX benötigt.

~~~powershell
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe main.py
~~~

Eigene Dateien gehören in den lokal ignorierten Ordner `privat/`. Auch `projects/`, `profiles/`, `project/`, `data/`, App-Einstellungen, Builds und ZIP-Pakete bleiben lokal. Vor einem Commit die vorgemerkten Änderungen mit `git diff --cached` prüfen.

Nach dem Erstellen der EXE unter Windows kann `dist\Formelblatt\Formelblatt.exe` per Doppelklick gestartet werden. Der gesamte Ordner `dist\Formelblatt` wird benötigt; die Ordnerfassung startet schneller als die frühere einzelne EXE. Python muss dafür nicht installiert sein. LuaLaTeX (z. B. MiKTeX) und die für das jeweilige Dokument benötigten Pakete müssen jedoch weiterhin installiert und `lualatex` im PATH verfügbar sein. Innerhalb dieses Entwicklungsprojekts nutzt die EXE die vorhandenen Ordner `projects` und `profiles`. Beim Kopieren auf einen anderen Rechner den gesamten Programmordner und diese Datenordner mitnehmen; der Programmordner muss beschreibbar sein.

Falls im Projekt-Hauptordner vorhanden, startet die Verknüpfung `Formelblatt starten.lnk` die aktuelle Version unter `dist`. `Formelblatt_alte_Version.exe` ist die frühere Ein-Datei-Fassung und erhält keine automatischen Updates.

Zum Neuerstellen der EXE in der Entwicklungsumgebung einmal `.\.venv\Scripts\python.exe -m pip install pyinstaller` ausführen und anschließend `EXE_erstellen.bat` starten. Die EXE enthält kein TeX-System.

Für die Weitergabe danach `.\.venv\Scripts\python.exe export_weitergabe.py` ausführen. Das neue ZIP `Weitergabe/Formelblatt_App_*.zip` enthält die EXE, den Laufzeitordner `_internal`, eine Startanleitung und ggf. das mitgelieferte Testprojekt. Dafür einen frischen Build verwenden und keine eigenen Dateien in `_internal` ablegen. Mit `--mit-privatdaten` entsteht ein `Formelblatt_PRIVAT_*.zip` mit Projekten, gespeicherten Vorschauen, Original-PDFs und Schriftprofilen. Dieses Archiv und ältere Pakete können persönliche Daten enthalten und sollten privat bleiben. Auf dem Zielrechner muss LuaLaTeX separat installiert sein und die benötigten Pakete müssen vorhanden sein. Das Paket vollständig entpacken und `Formelblatt.exe` starten.

Alternativer Start aus dem Quellcode:

1. Python 3.11 oder neuer installieren.
2. Eine LuaLaTeX-Distribution (zum Beispiel MiKTeX oder TeX Live) installieren und `lualatex` im `PATH` verfügbar machen. Für das Beispiel werden `amsmath`, `amssymb` und `tikz` benötigt.
3. Im Projektordner ausführen:

```powershell
py -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python main.py
```

Unter **Datei → Projekt speichern** wird ein benannter Projektordner unter `projects` angelegt; dort liegen der LaTeX-Quelltext, das ausgewählte Schriftprofil und die zuletzt gerenderten PDF-Vorschauen. Projekte lassen sich über **Datei → Projekt öffnen** wieder öffnen. Beim Start wird das zuletzt geöffnete oder gespeicherte Projekt wiederhergestellt. Speichere Änderungen vor dem Schließen. Über **Schriftprofile → Aktuelle Schrift als Profil speichern** werden importierte Glyphen unter `profiles` abgelegt und können für weitere Projekte ausgewählt werden. Die ursprünglichen Dateien unter `project/glyphs` bleiben erhalten.

Bei **Datei → Neues Projekt** wird sofort ein Projektname abgefragt und das neue Projekt unter `projects` gespeichert. Ein vorhandener Ordner wird dabei nicht überschrieben; bei Abbruch bleibt das bisherige Projekt geöffnet.

Bei ungespeicherten Änderungen fragt die App vor dem Schließen oder Projektwechsel nach: **Speichern** sichert den aktuellen Stand, **Nicht speichern** verwirft die Änderungen. Das X im Dialog bricht den Vorgang ab. Wird ein Speicherdialog abgebrochen oder schlägt das Speichern fehl, bleibt das Projekt geöffnet.

Falls noch kein anderes Projekt gewählt wurde, steht das zweiseitige `Testprojekt` zur Verfügung. Es demonstriert Farben, Schriftgrößen, Formeln und Skizzen.

In jeder Vorschau liegen alle Seiten untereinander und können mit dem Mausrad oder der Bildlaufleiste durchgeblättert werden. Die gemeinsame Leiste oben im Hauptfenster steuert Zoom und Seitenzahl für die gekoppelten Vorschauen. Mit den Zoomknöpfen oder Strg und Mausrad wird vergrößert.

Unter **Format** fügt die Schaltfläche **Nr.** den Platzhalter `{Seite}` in Kopf- oder Fußzeile ein. Bei sehr schmalen unteren Rändern wird die Fußzeile kleiner und etwas höher gesetzt, damit sie auf dem Blatt bleibt; prüfe dort mögliche Überschneidungen mit dicht gesetztem Inhalt.

Quelltext und PDF-Vorschauen sind frei verschiebbare Andockfenster. An der Titelleiste ziehen, um sie nebeneinander oder übereinander anzuordnen; auf ein anderes Fenster ziehen, um beide als Tabs zu gruppieren. Ein Doppelklick auf die Titelleiste löst das Fenster beziehungsweise dockt es wieder an. Über **Ansicht** lassen sich geschlossene Bereiche wieder einblenden und die Anordnung zurücksetzen. Die Anordnung wird beim Schließen gespeichert. Original, saubere und handschriftliche PDF folgen einander beim vertikalen und horizontalen Scrollen sowie Zoomen; bei unterschiedlichen Seitenformaten, Zuschnitten oder Fenstergrößen ist die Position nur näherungsweise gleich. Bei expliziten Seitenumbrüchen folgt auch der Editor seitenweise und kann die PDF-Seite beim Scrollen wechseln. Eine exakte zeilen- oder positionsgenaue Zuordnung des Quelltextes ist nicht verfügbar. Strg+Mausrad zoomt auch im Editor synchron.

Gruppierte Andockfenster zeigen ihre Tabs oben ohne zusätzliche Titelleiste. Die Beschriftung des Tabs zeigt auch an, wenn eine Vorschau veraltet ist. Über **Zurück** und **Weiter** wird zwischen den PDF-Seiten gewechselt.

Ein gruppierter Tab kann über sein X geschlossen und über **Ansicht** wieder eingeblendet werden. Wird er aus der Tableiste herausgezogen, öffnet sich die zugehörige Ansicht als separates Fenster; dieses kann anschließend an seiner Titelleiste verschoben oder wieder an die Hauptansicht angedockt werden. Die Bedienung entspricht noch nicht vollständig einem Browser: Ein direktes Ablegen eines Tabs in einem anderen separaten Fenster wird nicht unterstützt.

**Strg+W** schließt den zuletzt aktivierten Tab beziehungsweise den fokussierten Bereich, auch wenn er als separates Fenster geöffnet ist. Ein geschlossener Bereich lässt sich über **Ansicht** wieder einblenden; der Projektinhalt bleibt erhalten.

Rechts in einer Tabgruppe löst **↗** den aktiven Tab; **×** schließt alle Tabs der Gruppe. Über **Ansicht → Anordnung zurücksetzen** werden auch abgelöste Bereiche wieder in die Hauptansicht eingeordnet. Dabei wird die Original-PDF als Tab zur sauberen Ansicht angeordnet, wenn eine Originaldatei im Projekt vorhanden ist.

## Arbeiten mit dem Editor

Über **Datei → Word- oder PDF-Datei importieren** können `.docx`- und `.pdf`-Dateien als Ausgangspunkt eingelesen werden. Der erkannte Text wird in bearbeitbaren LaTeX-Inhalt umgewandelt; anschließend **LaTeX aktualisieren**, den Inhalt prüfen und über **Projekt speichern unter** sichern. Beim PDF-Import werden Textfragmente und unterstützte Vektorpfade an ihren erkannten Positionen als TikZ ausgegeben; Word-Absätze und Tabellenzellen werden als Text übernommen. Alte `.doc`-Dateien bitte zuerst in Word als `.docx` speichern.

Der Import rekonstruiert kein exaktes Original-Layout. Eingebettete Rasterbilder werden nicht übernommen; komplexe Vektorpfade, Schriftzeichen und Formeln können fehlen oder abweichen. Positionierte Textfragmente sind noch keine semantischen LaTeX-Formeln. Textfarben und die Breite der importierten Textfragmente werden, soweit möglich, in beiden Ansichten übernommen. Die Handschriftumwandlung ist für solche Seiten möglich, aber ihre festen Positionen können zu engen Abständen oder Überschneidungen führen. Word-Formelobjekte erscheinen als Prüfhinweis und müssen von Hand in LaTeX übertragen werden. Für gescannte PDFs oder Handschrift ist keine Texterkennung (OCR) eingebaut. Prüfe den importierten Text und die Vorschau vor dem Export.

Beim Öffnen älterer PDF-Importprojekte mit gespeicherter Original-PDF werden exakt wiedererkannte, unveränderte Textfragmente automatisch an die verbesserte Breite angepasst. Selbst veränderte oder nicht eindeutig erkannte Fragmente bleiben bestehen. Die Aktualisierung liegt zunächst nur im Editor; **Projekt speichern** sichert sie, danach die Vorschauen aktualisieren. Ohne gespeicherte Original-PDF ist ein erneuter Import notwendig.

Beim PDF-Import zeigt der Bereich **Original-PDF** zusätzlich die unveränderte Originaldatei mit ihren Zeichnungen und Formeln an. Er lässt sich wie die anderen Bereiche verschieben oder über **Ansicht** wieder einblenden. Beim Speichern wird die Originaldatei als `original.pdf` im Projekt abgelegt und beim Öffnen wiederhergestellt. Über **Datei → Original-PDF speichern unter** lässt sie sich unverändert exportieren. Der normale PDF-Export erstellt weiterhin die Handschriftansicht aus dem bearbeitbaren LaTeX; das Original wird dabei nicht automatisch in Handschrift umgewandelt. Original-PDFs werden nur mit `--mit-privatdaten` ins Weitergabepaket aufgenommen.

Im Editor kann gewöhnlicher LaTeX-Inhalt oder ein vollständiges Dokument mit eigener Präambel und `\begin{document}` eingegeben werden. Ohne Präambel ergänzt die App ein A4-Dokument mit Standardpaketen. LaTeX bestimmt dann die Seitenumbrüche; für zwei Spalten kann ein vollständiges Dokument beispielsweise das Paket `multicol` verwenden. Die benötigten Pakete müssen in der LuaLaTeX-Installation vorhanden sein. Nicht jede beliebige Paketkombination und nicht jedes eigene Makro ist mit der automatischen Handschriftumwandlung kompatibel; externe Dateien werden im temporären Satzverzeichnis nicht automatisch bereitgestellt. Bei Fehlern liefert LuaLaTeX eine Meldung.

Vorhandene Projekte mit `\begin{SheetBlock}{id}{x}{y}{breite}{hoehe} ... \end{SheetBlock}` funktionieren weiterhin im bisherigen positionsbasierten Modus. Maße sind Millimeter ab der linken oberen nutzbaren Blattkante. `SheetWideBlock` kennzeichnet einen breiten Block. Die Blockbearbeitung in der Oberfläche ist ausgeblendet; die Werte bleiben bei Bedarf im Quelltext änderbar.

Jeder Block erhält einen dünnen schwarzen Rahmen. Die Option **Abstände verkleinern** misst die Inhalte in beiden Fassungen und rückt freie Lücken zusammen; beide Vorschauen verwenden anschließend dieselben Positionen. Dies benötigt zusätzliche Satzläufe. Ausschalten, um die ursprünglichen y-Koordinaten zu verwenden. Die Statusleiste warnt, wenn ein kompakt gesetzter Block über den unteren Seitenrand hinausreicht.

**LaTeX aktualisieren** setzt nur die saubere Ansicht. **Handschrift aktualisieren** erstellt die Handschriftfassung und gleicht bei kompaktem Layout bei Bedarf die Positionen beider Ansichten an. Unter **Exportieren** kann danach die aktuelle Handschriftfassung als PDF gespeichert werden. Wenn Text oder Schriftprofil inzwischen geändert wurden, ist die alte Handschriftansicht als veraltet markiert und der Export gesperrt, bis sie aktualisiert wurde.

Bei aktivierter **Live-Vorschau** wird die saubere Ansicht nach einer kurzen Schreibpause automatisch im Hintergrund aktualisiert. Die Handschrift wird weiterhin nur auf Anforderung gesetzt. Bei unvollständigem oder fehlerhaftem LaTeX bleibt die letzte gültige Vorschau erhalten; die Statusleiste meldet den Fehler. Die Option lässt sich oben ausschalten.

Oben lässt sich das Schriftprofil direkt im Dropdown wählen; **Schriftgröße** skaliert die Schriftproben für das aktuelle Projekt. Eine dauerhafte Anzeige meldet, ob ein Profil fehlt, die Handschrift noch nicht erstellt oder nicht mehr aktuell ist. Unter **Datei → Exportieren** kann zwischen Handschrift-PDF, sauberer LaTeX-PDF, LaTeX-Quelltext und einer vorhandenen Original-PDF gewählt werden. Schriftvorlage erzeugen und importieren befinden sich im Menü **Schriftprofile**. Der Fortschrittsbalken zählt abgeschlossene Seiten beziehungsweise Seitenläufe. Bei ganzen Dokumenten wird die Gesamtzahl anhand einer vorhandenen Vorschau oder expliziter Seitenumbrüche geschätzt; ohne Anhaltspunkt wird nur die Anzahl bereits gesetzter Seiten gezeigt. Saubere und handschriftliche Fassung zählen jeweils als eigener Seitenlauf. Einzelne Seiten können unterschiedlich lange dauern; daraus ergibt sich keine genaue Restzeitschätzung. Bei Fehlern wird keine Fertigmeldung angezeigt.

**Projekt speichern** sichert die jeweils vorhandenen Vorschauen unabhängig voneinander. Wird der Text, das Profil oder die Layoutoption danach geändert, zeigt die App beim erneuten Öffnen den alten Stand als veraltet an. PDF-Dateien für die Vorschau liegen im jeweiligen Projektordner.

Beim Aktualisieren werden unabhängig darstellbare Seiten lokal im Projektordner unter `.seiten_cache` zwischengespeichert. Beim ersten Lauf werden alle Seiten gesetzt; danach werden unveränderte Seiten wiederverwendet. LaTeX kann getrennt von der Handschrift zwischengespeichert werden. Die Auswahl der Schriftvarianten beginnt auf jeder Seite neu und bleibt dort bei gleichem Inhalt gleich. Änderungen an Schriftprofil, Schriftabständen oder Layoutoptionen betreffen die entsprechenden Seiten. Verweise, externe Dateien oder andere seitenübergreifende Befehle führen zu einem vollständigen Satzlauf. Der Cache kann bei geschlossener App gelöscht werden; er wird anschließend neu aufgebaut.

Beim Aktualisieren der Handschrift werden die saubere und die handschriftliche Fassung parallel in getrennten LuaLaTeX-Prozessen gesetzt. Unabhängig renderbare Blockseiten laufen zusätzlich parallel, begrenzt auf höchstens vier Seiten beziehungsweise acht Satzprozesse. Für freies LaTeX wird das Dokument als Ganzes gesetzt, da sich Seitenumbrüche und Verweise gegenseitig beeinflussen können. Die Statusleiste zeigt nach dem Rendern die verstrichene Zeit an. Einzelne Blöcke werden nicht unabhängig gesetzt, weil ihre Anordnung und Schriftvarianten vom Seitenzusammenhang abhängen.

Für mehrere Seiten in Blockprojekten `\SheetPage` auf eine eigene Zeile zwischen die Blöcke setzen. Auf jeder neuen Seite beginnen die Koordinaten erneut oben links bei `(0, 0)`. Bestehende Dateien mit `\clearpage`, `\newpage` oder `\null\clearpage` auf eigener Zeile können ebenfalls verwendet werden. Unter **Datei → LaTeX-Textdatei öffnen** lassen sich `.tex`- und `.txt`-Dateien laden; anschließend kann das Projekt gespeichert werden. Im Blockmodus wird Text außerhalb der Blöcke nicht gesetzt; für freien Text das Dokument ohne SheetBlock-Umgebungen schreiben.

In der Handschriftansicht werden Buchstaben, Zahlen und häufige Zeichen in normalen Texten und Formeln automatisch durch importierte Proben ersetzt. Normale Klammern, Klammern von `pmatrix` und `bmatrix`, Summen und Integrale verwenden vorhandene Schriftproben. Runde, eckige und geschweifte Klammerpaare mit `\left` und `\right` werden anhand ihres Inhalts skaliert, wenn beide Schriftproben vorhanden sind. Für Minuszeichen und Bruchstriche wird die Minusprobe verwendet und für den Bruch auf dessen Breite gestreckt. Wurzeln ohne optionalen Wurzelexponenten verwenden die skalierte Wurzelprobe mit einem gesetzten Überstrich. Fehlen Proben, übernimmt LaTeX die Zeichen. Andere Begrenzer, `\middle` und Wurzeln mit optionalem Exponenten bleiben im LaTeX-Satz. Bei gängigen TikZ-Beschriftungen werden ebenfalls Schriftproben verwendet; Zeichnungslinien bleiben exakt. Nicht erfasste Zeichen bleiben in der normalen Schrift. Die automatische Umwandlung unterstützt gängige LaTeX-Eingaben; bei komplexen eigenen Makros kann eine manuelle Anpassung nötig sein.

Über **Schriftabstände…** können der zusätzliche Zeichenabstand und der zusätzliche Wortabstand für die Handschriftansicht eingestellt werden. `0,05 em` ist ein kleiner Zuschlag; `0` behält den bisherigen Abstand bei. Nach Änderungen aktualisieren und das Projekt speichern. Die Werte werden pro Projekt gespeichert.

Über **Format einfügen** können Vorlagen an der Cursorposition eingefügt werden. Die Befehle funktionieren auch ohne `SheetBlock`:

```latex
\SheetBold{Wichtiger Text}
\SheetColor{red}{Rote Beschriftung}
\SheetMark{Gelb markierter Text}
\SheetFormula{$\Delta x = a + b$}
\SheetBox{\SheetBold{Merksatz}\par Erklärung und $x_1$}
```

Für `\SheetColor` sind `red`, `blue`, `green` und `orange` vorgesehen. `\textbf{...}` wird in der Handschriftansicht ebenfalls fett gesetzt. Die Markierung ist für kurze Textstellen gedacht; für einen längeren Abschnitt verwende `\SheetBox`. Formeln stehen in `\SheetFormula` zwischen `$`-Zeichen.

Tabellen können innerhalb eines Blocks mit `tabular` gesetzt werden, zum Beispiel:

```latex
\begin{tabular}{|l|p{5cm}|}\hline
Zeichen & Bedeutung \\\hline
$T$ & Ausfallzeit \\\hline
$R(t)$ & Zuverlässigkeit \\\hline
\end{tabular}
```

## Schriftvorlage

Über **Schriftvorlage erzeugen** wird eine mehrseitige A4-PDF mit drei beschrifteten Feldern je Zeichen erstellt. **Schrift-PDF importieren** schneidet die bekannten Felder aus dem ausgefüllten Formular aus. Bei einer PDF mit Stiftpfaden werden diese als Vektoren gespeichert; Rastervorlagen bleiben Bilder. Die Felder lassen sich in der Glyphenliste prüfen, einem anderen Zeichen zuweisen oder durch ein Bild ersetzen. Höhe, Grundlinienversatz und Abstand sind einstellbar. Der Prototyp erzeugt keine Font-Outlines; die Vektorproben werden als PDF-Grafiken eingebettet.

Beim Import werden dunkle Striche automatisch freigestellt; leere Felder werden übersprungen. Höhe und Grundlinie werden nach Zeichenklassen voreingestellt, etwa für Kleinbuchstaben, Großbuchstaben und Unterlängen. Die Werte sind Näherungen und können in der Schriftverwaltung korrigiert werden. Für diese Einstellungen die ausgefüllte Vorlage erneut importieren. Bereits vorhandene Proben in leeren Feldern bleiben erhalten.

Beim erneuten Import werden die Strichstärken von echten, nicht gefüllten PDF-Stiftpfaden abhängig von der späteren Zeichengröße vereinheitlicht. Gefüllte Konturen und Rasterbilder behalten ihre vorhandene Stärke; eine Mittellinie wird nicht rekonstruiert. Bestehende Profile werden nicht automatisch verändert. Der Überstrich der Wurzel wird passend zum Inhalt gesetzt.

## Hinweise

Die Vorschau und der PDF-Export verwenden LuaLaTeX; der PDF-Export übernimmt die handschriftliche Fassung. Die Vorschau wird beim Zoomen aus dem PDF neu gerendert. Vektorproben und TikZ-Grafiken bleiben im exportierten PDF vektorbasiert. Der Export ist für A4 eingerichtet und enthält die gewählten Farben.
