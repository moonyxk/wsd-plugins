# wsd-plugins

Offizieller Plugin-Workspace f?r [Wireless Stream Deck](https://github.com/moonyxk/WirelessStreamDeck).
Dieses ?ffentliche Repository baut, pr?ft, signiert und ver?ffentlicht die vom Projekt bereitgestellten `.wsd`-Pakete.

## Status

Das offizielle PowerPoint-Plugin aus Issue
[#12](https://github.com/moonyxk/WirelessStreamDeck/issues/12) ist unter
`plugins/powerpoint/` implementiert. Es ist noch **nicht ver?ffentlicht**:
`index.json` bleibt `[]`, bis ein unver?nderliches, offiziell signiertes
`.wsd`-Release existiert. Der ben?tigte Host-Bridge-Code wird separat im
Hauptrepository entwickelt.

## Struktur und Konventionen

Zuk?nftige Plugins liegen unter `plugins/<id>/` und enthalten mindestens
`Cargo.toml`, `plugin.toml` und den Quellcode f?r eine WASI-Preview-2-Komponente.
Manifest-ID und Ordnername m?ssen ?bereinstimmen. IDs d?rfen mit einem kleinen
ASCII-Buchstaben oder einer Ziffer beginnen und enthalten nur `a-z`, `0-9`, `-`
und `_`; Versionen verwenden SemVer.

Aktive Plugins werden explizit in `Cargo.toml` als `"plugins/<id>"` zu
`members` hinzugef?gt. `plugins/*` wird bewusst nicht verwendet, damit Hilfsdateien
nicht als Cargo-Pakete interpretiert werden. Aktuell ist
`plugins/powerpoint` das einzige Mitglied.

Das Manifest, die Capabilities und das `.wsd`-Format beschreibt die
[Plugin-API](https://github.com/moonyxk/WirelessStreamDeck/blob/main/docs/plugin/plugin-api.md).

## Lokal bauen und verpacken

Voraussetzungen sind Rust, `wasm32-wasip2` und eine passende `wsd-plugin`-CLI:

```powershell
rustup target add wasm32-wasip2
wsd-plugin build plugins\<id>
wsd-plugin pack plugins\<id> --output <id>-<version>.wsd
wsd-plugin verify <id>-<version>.wsd
```

Rust-Tests und Komponenten-API-Pr?fungen laufen direkt im Workspace:

```powershell
cargo metadata --format-version 1 --no-deps
cargo fmt --all --check
cargo clippy --workspace --all-targets -- -D warnings
cargo test --workspace
python -B -m unittest discover -s tests -v
```

CI baut die `wsd-plugin`-CLI deterministisch aus demselben fest gepinnten
Wireless-Stream-Deck-Commit wie das Plugin-SDK, wenn kein ver?ffentlichtes
CLI-Archiv konfiguriert ist. Der echte Release-Workflow nutzt weiterhin
ausschlie?lich das ver?ffentlichte und per SHA-256 gepinnte CLI-Archiv.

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
Cargo-Workspace; vorhandene Plugins werden als WASI-P2-Komponente ohne
Signierschl?ssel gebaut, gepackt und verifiziert. CI erzeugt danach einen
tempor?ren Testschl?ssel unter `target/`, signiert nur Kopien und l?scht den
ganzen Testordner wieder. Kein privater Schl?ssel wird committed.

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

### Voraussetzungen vor dem ersten Plugin-Release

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

Aktuell fehlen die offiziellen App-/CLI-Release-Variablen und der Signierschl?ssel;
deshalb bleiben reale Signier- und Release-L?ufe blockiert. Source-, Unit- und
Unsigned-Package-Pr?fungen k?nnen trotzdem in CI laufen.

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