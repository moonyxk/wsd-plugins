# wsd-plugins

Offizieller Plugin-Workspace f?r [Wireless Stream Deck](https://github.com/moonyxk/WirelessStreamDeck).
Dieses ?ffentliche Repository baut, pr?ft, signiert und ver?ffentlicht die vom Projekt bereitgestellten `.wsd`-Pakete.

## Status

Derzeit gibt es noch kein offizielles Plugin und keinen Plugin-Release. Das
PowerPoint-Plugin geh?rt zu Issue
[#12](https://github.com/moonyxk/WirelessStreamDeck/issues/12) und ist hier noch
nicht enthalten. `index.json` startet als leeres JSON-Array und wird sp?ter von
ver?ffentlichten Releases gepflegt; die Galerie ist Aufgabe von Issue #13.

## Struktur und Konventionen

Zuk?nftige Plugins liegen unter `plugins/<id>/` und enthalten mindestens
`Cargo.toml`, `plugin.toml` und den Quellcode f?r eine WASI-Preview-2-Komponente.
Manifest-ID und Ordnername m?ssen ?bereinstimmen. IDs d?rfen mit einem kleinen
ASCII-Buchstaben oder einer Ziffer beginnen und enthalten nur `a-z`, `0-9`, `-`
und `_`; Versionen verwenden SemVer.

Solange kein Plugin existiert, ist der Cargo-Workspace mit `members = []`
bewusst leer. Beim ersten Plugin wird `"plugins/<id>"` explizit zu `members`
hinzugef?gt; `plugins/*` bleibt vermieden, damit weder `.gitkeep` noch sp?tere
Hilfsdateien als Cargo-Pakete interpretiert werden. `plugins/.gitkeep` h?lt den
leeren Ordner im Repository.

Das Manifest, die Capabilities und das `.wsd`-Format beschreibt die
[Plugin-API](https://github.com/moonyxk/WirelessStreamDeck/blob/main/docs/plugin/plugin-api.md).

## Lokal bauen und verpacken

Voraussetzungen sind Rust, `wasm32-wasip2` und eine passende `wsd-plugin`-CLI:

```powershell
rustup target add wasm32-wasip2
wsd-plugin build plugins\<id>
wsd-plugin pack plugins\<id>
wsd-plugin verify <id>-<version>.wsd
```

Das leere Workspace kann jederzeit ohne CLI-Release gepr?ft werden:

```powershell
cargo metadata --format-version 1 --no-deps
python -B -m unittest discover -s tests -v
```

## Signierschl?ssel

Der private offizielle Ed25519-Schl?ssel wird nur als GitHub-Secret
`WSD_PLUGIN_SIGNING_KEY` in diesem Repository hinterlegt. Kein Schl?ssel geh?rt
in einen Commit, Build-Cache, Log, Issue-Kommentar oder in eine ?ffentliche
Variable.

Ein Schl?ssel wird lokal au?erhalb des Repositorys erzeugt:

```powershell
wsd-plugin keygen --output C:\secure\wsd-plugin-signing.key
Get-Content -Raw 'C:\secure\wsd-plugin-signing.key' |
  gh secret set WSD_PLUGIN_SIGNING_KEY --repo moonyxk/wsd-plugins
```

`wsd-plugin keygen` gibt den privaten Wert nicht auf der Konsole aus. Die Datei
bleibt nur mit Benutzerrechten gespeichert. F?r lokale Tests kann ein Paket so
signiert werden:

```powershell
wsd-plugin sign <id>-<version>.wsd --key C:\secure\wsd-plugin-signing.key
wsd-plugin verify <id>-<version>.wsd --public-key C:\secure\wsd-plugin-signing.key.pub
```

Release-Builds verwenden ausschlie?lich das Secret und geben den Schl?ssel oder
CLI-Fehlerausgaben des Signierschritts nicht aus. Der zugeh?rige ?ffentliche
Schl?ssel wird als `WSD_PLUGIN_PUBKEY` in Wireless Stream Deck eingebettet.

## CI und Releases

[`.github/workflows/ci.yml`](.github/workflows/ci.yml) l?uft f?r Pull Requests,
Pushes auf `main` und manuell. Es validiert TOML, `index.json`, Skripte sowie den
Cargo-Workspace; vorhandene Plugins werden ohne Signierschl?ssel gebaut,
gepackt und verifiziert. Solange keine Plugins vorhanden sind, darf eine noch
nicht ver?ffentlichte `wsd-plugin`-CLI lediglich als Warnung ?bersprungen
werden.

[`.github/workflows/release.yml`](.github/workflows/release.yml) reagiert auf
Tags im Format `<id>-v<version>` und kann manuell mit dem Eingabefeld `plugin`
neu angesto?en werden. Es validiert Pfad, ID, Version und Tag, baut das Paket mit
der ver?ffentlichten `wsd-plugin`-CLI, verifiziert das unsignierte Artefakt,
signiert es in einem getrennten Job und ver?ffentlicht unver?nderlich:

- Tag: `<id>-v<version>`
- Asset: `<id>-<version>.wsd`
- Metadaten: `index.json` mit genau einem Eintrag f?r das jeweilige Release
- optional: `<id>-<version>.png`

Ein Tag wird vor der Ver?ffentlichung aus einem zu `main` geh?renden Commit
angelegt und verschiebt sich nicht:

```powershell
git tag <id>-v<version>
git push origin <id>-v<version>
```

Der Tag-Push startet den Release-Workflow. Zum erneuten Abgleich eines bereits
existierenden Tags dient derselbe Workflow mit der Plugin-ID als Eingabe, z. B.
auf dem Tag:

```powershell
gh workflow run release.yml --repo moonyxk/wsd-plugins --ref <id>-v<version> -f plugin=<id>
```

### Voraussetzungen im leeren Starter-Repository

Vor dem ersten echten Plugin-Release muss der Repository-Owner:

1. ein stabiles Wireless-Stream-Deck-Release mit dem Linux-Musl-Archiv
   `wsd-plugin-v<version>-x86_64-unknown-linux-musl.tar.gz` ver?ffentlichen;
2. dessen offiziellen Tag und den SHA-256 des **Archivs** als Actions-Variablen
   `WSD_PLUGIN_RELEASE_TAG` und `WSD_PLUGIN_RELEASE_SHA256` setzen;
3. den privaten Schl?ssel ausschlie?lich als Secret
   `WSD_PLUGIN_SIGNING_KEY` hinterlegen;
4. den ?ffentlichen Gegenpart als `WSD_PLUGIN_PUBKEY` im App-Repository
   konfigurieren und die App neu ver?ffentlichen;
5. GitHub Actions f?r dieses Repository und `contents: write` f?r den
   Release-Job erlauben und Schreibrechte f?r `main`, Tags und Workflows auf
   vertrauensw?rdige Maintainer beschr?nken.

Aktuell gibt es noch kein offizielles App-/CLI-Release; deshalb bleiben reale
Signier- und Release-L?ufe blockiert, w?hrend die leere Workspace-CI gr?n
laufen kann.

## Galerieindex

Die Root-Datei `index.json` ist ein JSON-Array. Sie ist vor dem ersten Release
leer:

```json
[]
```

Nach einem Release wird das publizierte Plugin als Eintrag angeh?ngt. Ein
Eintrag enth?lt mindestens `id`, `name`, `version`, `description`,
`capabilities`, `size`, `sha256`, `signature_key`, `download_url` und
`icon_url`. Gr??e und Hash beziehen sich auf das signierte `.wsd`. Releases
sind unver?nderlich; dieselbe ID/Version kann nicht durch andere Inhalte ersetzt
werden. Die Galerie in #13 kann diesen Index konsumieren, muss Paket-Hash und
Signatur aber weiterhin selbst pr?fen.

## Beitr?ge und Sicherheit

Siehe [CONTRIBUTING.md](CONTRIBUTING.md) und [SECURITY.md](SECURITY.md).

## Lizenz

Dual-lizenziert nach Wahl unter [MIT](LICENSE-MIT) oder
[Apache-2.0](LICENSE-APACHE). Beitr?ge werden unter derselben Dual-Lizenz
bereitgestellt.