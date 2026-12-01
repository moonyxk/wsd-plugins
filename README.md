# wsd-plugins
Official plugins for Wireless Stream Deck

Dieses öffentliche Repository enthält die Grundlage für offizielle Plugins von
[Wireless Stream Deck](https://github.com/moonyxk/WirelessStreamDeck). Es gibt
noch keine Plugin-Crates oder Plugin-Releases. Ein erstes Plugin und die Galerie
werden getrennt umgesetzt.

## Struktur und Entwicklung

`Cargo.toml` ist ein Workspace mit Mitgliedern unter `plugins/<id>/`. Jedes
künftige Plugin besitzt dort mindestens ein `Cargo.toml` und `plugin.toml`; der
Manifest-`id` entspricht dem Ordnernamen. IDs beginnen mit einem kleinen
ASCII-Buchstaben oder einer Ziffer und enthalten nur `a-z`, `0-9`, `-` und `_`.
Versionen sind SemVer. Die Dateien, Capabilities und das Paketformat beschreibt
die [Plugin-API](https://github.com/moonyxk/WirelessStreamDeck/blob/main/docs/plugin/plugin-api.md).
`description` in `plugin.toml` ist für den Galerieindex optional; ein
vorhandenes `icon.png` wird auch als Release-Asset veröffentlicht.

Lokal werden Rust, das Ziel `wasm32-wasip2` und eine veröffentlichte Version
von `wsd-plugin` benötigt. Für ein bereits vorhandenes Plugin:

```powershell
rustup target add wasm32-wasip2
wsd-plugin build plugins\<id>
wsd-plugin pack plugins\<id>
wsd-plugin verify <id>-<version>.wsd
```

Die spitzen Klammern stehen für Platzhalter. Workspace und Hilfsskripte lassen
sich auch ohne Plugin prüfen (Python 3.11+):

```powershell
cargo metadata --format-version 1 --no-deps
python -B -m unittest discover -s tests -v
```

## CI und Voraussetzungen für Releases

- Pushes auf `main`, Pull Requests und ein `workflow_dispatch` ohne Eingabe
  prüfen Layout, Tests, Rust und das installierte `wasm32-wasip2`-Ziel. Für
  vorhandene Plugins folgen `wsd-plugin build`, `pack` und `verify` ohne
  Signierschlüssel.
- Die CI lädt das Linux-Musl-Archiv `wsd-plugin-v<version>-x86_64-unknown-linux-musl.tar.gz`
  ausschließlich aus einem stabilen GitHub-Release des offiziellen App-Repos,
  prüft dessen SHA-256 und anschließend die CLI-Kommandos. Gibt es bei leerem
  `plugins/` noch kein solches Release, meldet sie eine **Warnung** und
  überspringt nur die CLI- und Plugin-Builds. Sobald ein Plugin oder ein
  Release-Tag existiert, ist das Fehlen ein Fehler.
- Am 2026-12-01 existierte [noch kein App-Release](https://github.com/moonyxk/WirelessStreamDeck/releases)
  und das npm-Paket `wsd-plugin` war nicht veröffentlicht. Bis ein offizielles
  CLI-Release existiert, sind echte CLI- und signierte Plugin-Releases nicht
  end-to-end ausführbar; die Tests verwenden ausdrücklich nur Fixtures.

Vor dem ersten Plugin-Release muss der Owner:

1. Ein stabiles App-Release mit dem genannten `wsd-plugin`-Linux-Archiv und
   GitHub-SHA-256-Digest oder `SHA256SUMS.txt` veröffentlichen.
2. In **diesem** Repo die Actions-Variablen `WSD_PLUGIN_RELEASE_TAG` (z. B.
   `v1.2.3`) und `WSD_PLUGIN_RELEASE_SHA256` (64-stelliger SHA-256 des
   **Archivs**, nicht des entpackten Binaries) auf das geprüfte Release setzen.
   Beide Pins sind für Release-Jobs verpflichtend; Validierungsjobs verwenden
   ohne Pins das neueste geeignete stabile Release.
3. Den privaten Ed25519-Schlüssel ausschließlich als Repo-Secret
   `WSD_PLUGIN_SIGNING_KEY` hinterlegen, nie als Variable, Commit oder Log.
   `wsd-plugin keygen --output <sicherer-pfad>` erzeugt ein Schlüsselpaar.
   Den privaten Schlüssel sicher außerhalb des Checkouts verwahren und
   sichern. Zum Beispiel liest `gh` den Schlüssel per Standard-Eingabe:

   ```powershell
   Get-Content -Raw 'C:\secure\wsd-plugin-signing.key' |
     gh secret set WSD_PLUGIN_SIGNING_KEY --repo moonyxk/wsd-plugins
   ```

4. Den dazugehörigen **öffentlichen** Schlüssel als `WSD_PLUGIN_PUBKEY` im
   App-Repo konfigurieren und die App damit neu bauen/veröffentlichen, damit
   sie die Signatur als offiziell erkennt. Rotation ist in der
   [Plugin-API](https://github.com/moonyxk/WirelessStreamDeck/blob/main/docs/plugin/plugin-api.md)
   beschrieben.
5. Actions `contents: write` für den Release-Job und Index-Commits auf `main`
   erlauben. Schreibrechte für `main`, Release-Tags und Workflows auf
   vertrauenswürdige Maintainer beschränken; Tag- und Workflow-Rechte erlauben
   die Nutzung des Signier-Secrets.

## Ein Plugin veröffentlichen

1. Plugin-Code und Manifest auf `main` prüfen und committen. Eine spätere
   Galerie-Implementierung liest die Capabilities aus den Paketmetadaten.
2. Auf einem von `main` erreichbaren Commit einen Tag
   `<id>-v<version>` anlegen und pushen; ID und Version müssen exakt dem
   Manifest entsprechen. Beispiel für ein hypothetisches Plugin:

   ```powershell
   git tag example-v1.2.3
   git push origin example-v1.2.3
   ```

   Alternativ den Workflow auf `main` manuell mit `release_tag` für einen
   **bereits vorhandenen** Tag starten. Ohne Eingabe erfolgt nur Validierung.
   Ein unbekannter oder nicht zu `main` gehörender Tag wird abgewiesen.
3. Der Build-Job erstellt ein unsigniertes Paket ohne Schreibrechte oder
   Schlüssel. Ein separater Job lädt dieselbe angepinnte CLI erneut, prüft das
   Paket, signiert es mit `wsd-plugin sign` und prüft die Signatur. Der
   Schlüssel liegt nur kurz in einer auf den Besitzer beschränkten Datei; der
   CLI-Output des Signierens wird unterdrückt und beide Dateien werden
   entfernt. Es gibt keinen Schlüssel im Repository oder im Build-Artefakt.
4. Die CI erstellt zunächst einen Draft, prüft die hochgeladenen SHA-256-Werte
   und veröffentlicht dann das GitHub-Release. Bereits veröffentlichte Assets
   werden niemals überschrieben. Nach einem unterbrochenen Draft oder einem
   fehlgeschlagenen Index-Update kann derselbe Tag per `workflow_dispatch`
   erneut ausgeführt werden; ein veröffentlichtes Release bleibt unverändert.

Pro Version entstehen der Tag `<id>-v<version>`, das signierte Asset
`<id>-<version>.wsd`, ein `index.json`-Asset und optional
`<id>-<version>.png`. Der Release-Body ist das JSON-Objekt des Eintrags.
Der Index im Repo-Root sammelt alle veröffentlichten Versionen; das
Release-Asset enthält denselben Schema-Container mit genau einem Eintrag:

```json
{ "schema_version": 1, "plugins": [] }
```

Ein Eintrag enthält `id`, `name`, `version`, `description`, `capabilities`,
`size`, `sha256`, `signature_key`, `download_url` und `icon_url` (`null` ohne
Icon). `sha256` und `size` beziehen sich auf das **signierte** `.wsd`; der
Signaturschlüssel ist nur der öffentliche Schlüssel. Die spätere Galerie kann
Release-Bodies oder den Root-Index konsumieren und muss Paket-Hash und
Signatur selbst prüfen. Gleichzeitige Index-Updates werden mit SHA-basierter
Konfliktprüfung wiederholt; dieselbe ID/Version darf nicht ersetzt werden.

## Lizenz

Dual-lizenziert unter [MIT](LICENSE-MIT) oder [Apache-2.0](LICENSE-APACHE).
