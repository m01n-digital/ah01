"""German messages for the media gallery."""
MESSAGES = {
    "This block itself carries the gallery label. Start ah01 --gallery here.":
        "Dieser Block trägt selbst das Galerie-Label. Starte hier ah01 --gallery.",
    "The gallery block {block} could not be replaced ({error}).":
        "Der Galerie-Block {block} konnte nicht ersetzt werden ({error}).",
    "The gallery pane did not confirm the selected manifest.": "Das Galerie-Pane hat das gewählte Manifest nicht bestätigt.",
    "Invalid gallery manifest.": "Ungültiges Galerie-Manifest.",
    "Missing or unsupported media file: {path}": "Mediendatei fehlt oder wird nicht unterstützt: {path}",
    "No supported media files found.": "Keine unterstützten Mediendateien gefunden.",
    "Invalid PNG header.": "Ungültiger PNG-Dateikopf.",
    "Media file is missing or unreadable.": "Mediendatei fehlt oder ist nicht lesbar.",
    "Gallery is empty.": "Die Galerie ist leer.",
    "Video · o to play": "Video · o zum Abspielen",
    "Video: {name} · Press o to play externally": "Video: {name} · Mit o extern abspielen",
    "No image preview. Install an image converter or press o.":
        "Keine Bildvorschau. Installiere einen Bildkonverter oder drücke o.",
    "←/→ browse · o open · r reload · q close": "←/→ blättern · o öffnen · r neu laden · q schließen",
    "Open the gallery in a terminal.": "Öffne die Galerie in einem Terminal.",
    "The system viewer could not open the file.": "Das Anzeigeprogramm konnte die Datei nicht öffnen.",
    "No active Rex window. Use ah01 --gallery in a terminal.":
        "Kein aktives Rex-Fenster. Starte ah01 --gallery in einem Terminal.",
    "The Rex window has no block for the gallery.": "Das Rex-Fenster hat keinen Block für die Galerie.",
    "Rex returned no gallery block ID.": "Rex hat keine Block-ID für die Galerie geliefert.",
    "Unknown gallery option: {option}": "Unbekannte Galerie-Option: {option}",
    """Usage: ah01 --show [--replace] [--caption TEXT] [--no-open] PATH...
       ah01 --gallery [FILE]
       ah01 --gallery --open-pane | --toggle-pane | --path | list | clear [FILE]

Append files or directories and jump to the first named item. --replace starts a new selection.
Browse with ←/→, h/l or Space. Home/g and End/G jump to the ends. Press o to open, r to reload,
or q, Esc or Ctrl+C to close.""":
        """Aufruf: ah01 --show [--replace] [--caption TEXT] [--no-open] PFAD...
        ah01 --gallery [DATEI]
        ah01 --gallery --open-pane | --toggle-pane | --path | list | clear [DATEI]

Dateien oder Ordner anhängen und zum ersten genannten Eintrag springen. --replace ersetzt die Auswahl.
Mit ←/→, h/l oder Leertaste blättern. Pos1/g und Ende/G springen zum Anfang und Ende. Mit o öffnen,
mit r neu laden, mit q, Esc oder Strg+C schließen.""",
}
