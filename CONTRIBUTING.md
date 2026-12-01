# Beitragen

Beitr?ge geh?ren als Pull Request gegen `main`. F?r kleine Korrekturen gen?gt ein
gezielter Conventional-Commit; neue Plugin- oder Release-Verhalten m?ssen
Tests und passende Dokumentation im selben Beitrag enthalten.

## Neues Plugin

1. Ordner `plugins/<id>/` mit regul?ren `Cargo.toml`- und `plugin.toml`-Dateien
   anlegen; ID und Versionsnummer m?ssen mit dem Ordner bzw. Release-Tag
   ?bereinstimmen.
2. `plugins/<id>` explizit zu `members` in `Cargo.toml` hinzuf?gen.
3. Nur deklarierte Capabilities verwenden und keine Anwendung starten, Dateien
   au?erhalb des Plugin-Vertrags ?ffnen oder private Host-Daten einbetten.
4. `wsd-plugin build plugins\<id>`, `wsd-plugin pack plugins\<id>` und
   `wsd-plugin verify <id>-<version>.wsd` lokal ausf?hren.
5. Keine bin?ren Zielartefakte, `.wsd`-Pakete, Schl?ssel oder Geheimnisse
   committen.

Das erste reale Plugin, PowerPoint, wird separat in
[#12](https://github.com/moonyxk/WirelessStreamDeck/issues/12) umgesetzt; dieses
Starter-Repository f?gt es nicht hinzu.

## Pr?fungen

```powershell
cargo metadata --format-version 1 --no-deps
python -B -m unittest discover -s tests -v
```

Nach dem ersten Rust-Plugin zus?tzlich `cargo fmt --all --check`,
`cargo clippy --workspace --all-targets -- -D warnings` und
`cargo test --workspace` ausf?hren. Die CI baut und packt vorhandene Plugins,
signiert aber Pull Requests nicht.

Signieren und Ver?ffentlichen bleibt dem Release-Workflow vorbehalten. Nur der
Owner legt `WSD_PLUGIN_SIGNING_KEY` als Actions-Secret fest; weder Maintainer noch
Beitr?ge ben?tigen den privaten Wert.

Durch einen Beitrag erkl?rst du dich mit der Dual-Lizenz aus
[LICENSE-MIT](LICENSE-MIT) und [LICENSE-APACHE](LICENSE-APACHE) einverstanden.