"""German messages for the conductor chat server."""

MESSAGES = {
    "Usage: ah01 --web [--host HOST] [--port PORT] [--state-dir PATH]...\n"
    "Serve conductor chats on 127.0.0.1:8787 by default. Port 0 selects a free port.\n"
    "Repeat --state-dir to include additional run storage.":
        "Aufruf: ah01 --web [--host HOST] [--port PORT] [--state-dir PFAD]...\n"
        "Der Chat für Dirigenten läuft standardmäßig auf 127.0.0.1:8787. Port 0 wählt einen freien Port.\n"
        "Mit --state-dir lassen sich weitere Zustandsverzeichnisse einbinden, auch mehrfach.",
    "Unknown option: {name}": "Unbekannte Option: {name}",
    "Option {name} expects a value.": "Option {name} erwartet einen Wert.",
    "Port must be between 0 and 65535.": "Der Port muss zwischen 0 und 65535 liegen.",
    "Warning: this server has no authentication. Use 127.0.0.1 with a tunnel or VPN "
    "(for example, tailscale serve).":
        "Warnung: Dieser Server läuft ohne Authentifizierung. Verwende 127.0.0.1 mit einem Tunnel oder VPN "
        "(zum Beispiel tailscale serve).",
    "Could not start the web server: {error}": "Der Chatserver konnte nicht starten: {error}",
    "Conductor chat at {url} (Ctrl+C to stop).": "Dirigenten-Chat unter {url} (Beenden mit Ctrl+C).",
    "Invalid Rex session list.": "Ungültige Session-Liste von Rex.",
    "Resource not found.": "Ressource nicht gefunden.",
    "Request header rejected.": "Kennung der Anfrage abgelehnt.",
    "Request host rejected.": "Host der Anfrage abgelehnt.",
    "Request origin rejected.": "Herkunft der Anfrage abgelehnt.",
    "Expected a JSON object with non-empty text.": "Erwartet wird ein JSON-Objekt mit einem nicht leeren Text.",
    "Invalid body length.": "Ungültige Länge der Anfrage.",
    "Expected a JSON object.": "Die Anfrage muss ein JSON-Objekt enthalten.",
    "Invalid gallery review request.": "Ungültige Anfrage zur Galeriebewertung.",
    "Gallery manifest too large.": "Die Galeriedatei ist zu groß.",
    "Gallery is busy. Try again.": "Die Galerie wird gerade bearbeitet. Bitte versuche es erneut.",
    "Media file too large.": "Die Mediendatei ist zu groß.",
    "Invalid media range.": "Der angeforderte Dateibereich ist ungültig.",
    "Invalid start option: {field}.": "Ungültige Startoption: {field}.",
    "Select an available conductor.": "Wähle einen verfügbaren Dirigenten aus.",
    "Select an existing directory.": "Wähle ein vorhandenes Arbeitsverzeichnis aus.",
    "Select an existing Rex session.": "Wähle eine vorhandene Rex-Session aus.",
    "Rex returned incomplete start information.": "Rex hat den Start mit unvollständigen Angaben beantwortet.",
    "Request body too large.": "Der Inhalt der Anfrage ist zu groß.",
    "Could not verify the foreground process.": "Der Vordergrundprozess ließ sich nicht bestätigen.",
    "Rex request failed.": "Die Anfrage an Rex ist fehlgeschlagen.",
}
