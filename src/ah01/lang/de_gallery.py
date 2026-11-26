"""German messages for the media gallery."""
MESSAGES = {
    "Gallery changed. Check the selection before finishing.":
        "Die Galerie hat sich geändert. Prüfe die Auswahl vor dem Abschluss.",
    "Item is no longer in the gallery.":
        "Der Eintrag ist nicht mehr in der Galerie.",
    "Invalid gallery vote.":
        "Ungültige Bildbewertung.",
    "Note: {note}":
        "Notiz: {note}",
    "✓ Review saved ({up} ▲, {down} ▼) · conductor can read it next":
        "✓ Bewertung gespeichert ({up} ▲, {down} ▼) · Dirigent übernimmt beim nächsten Schritt",
    ", {notes} note(s)":
        ", Notizen: {notes}",
    "▶ Gallery review complete ({up} ▲, {down} ▼, {neutral} neutral{notes}): inspect {file}":
        "▶ Galerie-Bewertung abgeschlossen ({up} ▲, {down} ▼, {neutral} neutral{notes}): {file} prüfen",
    "✓ Review sent to conductor ({up} ▲, {down} ▼)":
        "✓ Bewertung an den Dirigenten gesendet ({up} ▲, {down} ▼)",
    "Note saved.":
        "Notiz gespeichert.",
    "Removed from gallery (file kept).":
        "Aus Galerie entfernt (Datei bleibt erhalten).",
    "▲ Upvote saved.":
        "▲ Upvote gespeichert.",
    "▼ Downvote saved.":
        "▼ Downvote gespeichert.",
    "Vote removed.":
        "Wertung entfernt.",
    "Gallery has {total} items. Start a round with --show --replace or tidy it with --gallery remove/clear.":
        "Galerie mit {total} Einträgen. Neue Runde mit --show --replace beginnen oder mit --gallery remove/clear aufräumen.",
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
    "←/→ browse · ↑/↓ vote · c note · x remove · Enter done · o open · q close": "←/→ blättern · ↑/↓ bewerten · c Notiz · x entfernen · Enter fertig · o öffnen · q",
    "Open the gallery in a terminal.": "Öffne die Galerie in einem Terminal.",
    "The system viewer could not open the file.": "Das Anzeigeprogramm konnte die Datei nicht öffnen.",
    "No active Rex window. Use ah01 --gallery in a terminal.":
        "Kein aktives Rex-Fenster. Starte ah01 --gallery in einem Terminal.",
    "The Rex window has no block for the gallery.": "Das Rex-Fenster hat keinen Block für die Galerie.",
    "Rex returned no gallery block ID.": "Rex hat keine Block-ID für die Galerie geliefert.",
    "Unknown gallery option: {option}": "Unbekannte Galerie-Option: {option}",
    """Usage: ah01 --show [--replace] [--caption TEXT] [--no-open] PATH...
       ah01 --gallery [FILE]
       ah01 --gallery --open-pane | --toggle-pane | --path | clear [FILE]
       ah01 --gallery list [--json] [FILE]
       ah01 --gallery remove PATH... [--file FILE]
       ah01 --gallery prune [--downvoted] [FILE]

Append files or directories and jump to the first named item. --replace starts a new selection.
Browse with ←/→, h/l or Space. Home/g and End/G jump to the ends. Press o to open, r to reload,
or q, Esc or Ctrl+C to close. Vote with ↑/↓, add a note with c, remove with x and finish with Enter/s.""":
        """Aufruf: ah01 --show [--replace] [--caption TEXT] [--no-open] PFAD...
        ah01 --gallery [DATEI]
        ah01 --gallery --open-pane | --toggle-pane | --path | clear [DATEI]
        ah01 --gallery list [--json] [DATEI]
        ah01 --gallery remove PFAD... [--file DATEI]
        ah01 --gallery prune [--downvoted] [DATEI]

Dateien oder Ordner anhängen und zum ersten genannten Eintrag springen. --replace ersetzt die Auswahl.
Mit ←/→, h/l oder Leertaste blättern. Pos1/g und Ende/G springen zum Anfang und Ende. Mit o öffnen,
mit r neu laden, mit q, Esc oder Strg+C schließen. Mit ↑/↓ bewerten, mit c kommentieren, mit x entfernen und mit Enter/s abschließen.""",
}
