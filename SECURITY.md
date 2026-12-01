# Sicherheit

## Unterst?tzte St?nde

Sicherheitskorrekturen beziehen sich auf `main` und die jeweils ver?ffentlichten
Plugin-Releases. ?ltere Releases werden nicht ver?ndert, da ihre Pakete,
SHA-256-Werte und Signaturen unver?nderlich bleiben.

## Schwachstelle melden

Verwende nach M?glichkeit **Privates Melden von Sicherheitsl?cken** im GitHub-
Security-Bereich dieses Repositorys. Falls diese Option nicht aktiviert ist,
kontaktiere den Maintainer ?ber GitHub mit einer kurzen, nicht ?ffentlichen
Beschreibung und bitte um einen privaten Kanal. Bitte keine funktionsf?higen
Exploits, Zugangsdaten oder privaten Schl?ssel in ?ffentlichen Issues posten.

Nenne m?glichst:

- betroffene Datei, Workflow- oder Plugin-Version;
- reproduzierbare Schritte und erwartete/effektive Auswirkung;
- ob Signaturpr?fung, Paketinhalt, Capabilities oder GitHub Actions betroffen
  sind;
- sichere Kontaktm?glichkeit und Zeitpunkt einer verantwortlichen Offenlegung.

Schwachstellen der Desktop-App oder des Hosts geh?ren nach
[moonyxk/WirelessStreamDeck](https://github.com/moonyxk/WirelessStreamDeck/security/advisories/new).

## Verbotener Inhalt in Meldungen

`WSD_PLUGIN_SIGNING_KEY`, ?ffentliche Tokens, lokale Schl?sseldateien und
Produktionsgeheimnisse d?rfen niemals geteilt oder committed werden. Wird eine
m?gliche Exposition eines Signierschl?ssels festgestellt, ist unverz?glich der
Maintainer zu informieren, der Schl?ssel zu rotieren und
`WSD_PLUGIN_PUBKEY` mit den g?ltigen ?ffentlichen Schl?sseln zu aktualisieren.