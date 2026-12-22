"""German messages for the media gallery."""
MESSAGES = {
    "The gallery view on Windows follows in the next step. Until then: ah01 --gallery list":
        "Die Galerie-Ansicht unter Windows folgt im nächsten Schritt. Bis dahin: ah01 --gallery list",
    "Refused: ah01 {action} cannot be run from an ah01 worker ({worker}). Only the "
    "conductor fills and tidies the gallery; name the checked image paths in your report.":
        "Abgelehnt: ah01 {action} ist aus einem ah01-Worker ({worker}) gesperrt. Nur der Dirigent "
        "befüllt und räumt die Galerie; nenne die geprüften Bildpfade im Bericht.",
    "Gallery changed. Check the selection before finishing.":
        "Die Galerie hat sich geändert. Prüfe die Auswahl vor dem Abschluss.",
    "Item is no longer in the gallery.":
        "Der Eintrag ist nicht mehr in der Galerie.",
    "Invalid gallery vote.":
        "Ungültige Bildbewertung.",
    "Note: {note}":
        "Notiz: {note}",
    "✓ Review saved ({up} ▲, {down} ▼) · ready for the next step":
        "✓ Bewertung gespeichert ({up} ▲, {down} ▼) · bereit für den nächsten Schritt",
    ", {notes} note(s)":
        ", Notizen: {notes}",
    "▶ Gallery review complete ({up} ▲, {down} ▼, {neutral} neutral{notes}): inspect {file}":
        "▶ Galerie-Bewertung abgeschlossen ({up} ▲, {down} ▼, {neutral} neutral{notes}): {file} prüfen",
    "✓ Review sent to the active client ({up} ▲, {down} ▼)":
        "✓ Bewertung an den aktiven Client gesendet ({up} ▲, {down} ▼)",
    "Note saved.":
        "Notiz gespeichert.",
    "Gallery updated; unsaved note discarded.":
        "Galerie aktualisiert; ungespeicherte Notiz verworfen.",
    "Gallery changed; note not saved.":
        "Galerie hat sich geändert; Notiz nicht gespeichert.",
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

Append files or directories with `ah01 --show PATH...` and jump to the first named item;
`ah01 --show --replace PATH...` starts a new selection. All actions only touch the manifest
(default `$BUS_DIR/gallery.json`), never the original files on disk.
Inspect votes and notes via `ah01 --gallery list --json` (or `$BUS_DIR/gallery.json`), and tidy
entries with `remove`, `prune --downvoted` or `clear`.

Keys in the gallery:
  ←/→, h/l, Space   browse items (Home/g first, End/G last)
  ↑/↓               vote (▲ upvote, ▼ downvote)
  c                 add or edit a note
  x                 remove item from gallery (original file stays on disk)
  Enter or s        finish review and notify the conductor
  o                 open externally     r   reload     q or Ctrl+C   close""":
        """Aufruf: ah01 --show [--replace] [--caption TEXT] [--no-open] PFAD...
        ah01 --gallery [DATEI]
        ah01 --gallery --open-pane | --toggle-pane | --path | clear [DATEI]
        ah01 --gallery list [--json] [DATEI]
        ah01 --gallery remove PFAD... [--file DATEI]
        ah01 --gallery prune [--downvoted] [DATEI]

Dateien oder Ordner mit `ah01 --show PFAD...` anhängen und zum ersten genannten Eintrag springen;
`ah01 --show --replace PFAD...` startet eine neue Auswahl. Alle Aktionen ändern nur das Manifest
(Standard `$BUS_DIR/gallery.json`), die Originaldateien bleiben immer auf der Platte.
Bewertungen und Notizen stehen in `$BUS_DIR/gallery.json` (`ah01 --gallery list --json`);
aufräumen mit `remove`, `prune --downvoted` oder `clear`.

Tasten in der Galerie:
  ←/→, h/l, Leertaste  blättern (Pos1/g Anfang, Ende/G Ende)
  ↑/↓                  bewerten (▲ Upvote, ▼ Downvote)
  c                    Notiz eintragen oder ändern
  x                    aus der Galerie entfernen (Originaldatei bleibt auf der Platte)
  Enter oder s         Bewertung abschließen und dem Dirigenten melden
  o                    extern öffnen   r   neu laden   q oder Strg+C   schließen""",
}
