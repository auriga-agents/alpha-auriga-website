# [Unsere Projekte](https://alpha-auriga.com/de/projects.html)

Auriga Agents entwickelt unter der Design-Autorität von Ingo Giebel eine verbundene Familie aus Werkzeugen, Forschungsdatenbanken, Lernplattformen und öffentlichen Studien.

Zusammen sollen diese Projekte autonome KI-Arbeit überprüfbar, nachvollziehbar und dauerhaft machen – von gemeinsamen Projektstandards und strukturierten Gedächtnisdatenbanken bis zu öffentlicher Forschung, quellenbasierten Berichten und Lernmaterial.

Die Karte zeigt unsere Projekte als Sterne einer Galaxie, und jeder Spiralarm fasst eng verbundene Projekte zusammen. Nahe am Zentrum stehen die beiden Projekte, auf denen viele andere aufbauen: Project Scaffolder prüft eine gemeinsame Projektstruktur, der viele Projekte folgen und die andere noch übernehmen sollen, und Hassaleh Canon liefert gemeinsame Datenbankschemata. Aktive Projekte werden derzeit weiterentwickelt; ruhende Projekte pausieren.

22 Projekte und Teilprojekte (16 aktiv, 6 ruhend) in 4 Spiralarmen.

## Grundlagen und Werkzeuge

Projektstandards, Git-Werkzeuge, Softwarewartung, laufender Hausbetrieb und Architekturhandbücher für Macs.

### Project Scaffolder

*Riesenstern (Knotenpunkt) · Aktiv · Nicht öffentlich*

- **Wofür es da ist:** Erzeugt und pflegt Git-Repositories mit einer einheitlichen Struktur und prüft bestehende Projekte gegen diesen gemeinsamen Standard für Code, Dokumentation, Quellen und offene Entscheidungen.
- **Wie es zu den anderen gehört:** Fast jedes andere Projekt baut darauf auf oder soll es später tun; Git- und Archivfunktionen soll es schrittweise von É.DUB.BA.A übernehmen.
- **Baut auf oder erhält von:** É.DUB.BA.A (geplant)
- **Liefert an oder wird genutzt von:** É.DUB.BA.A, BamaUp, Mac AI Codex, Hassaleh Canon, Hassaleh Episteme, Hassaleh Habitat, Hassaleh Nig-kas, Hassaleh DB, IDAO, Market Intelligence Pulse (geplant), Alpha-Auriga-Website (geplant), Hassaleh Dars, MUL.AL.LUL, Xenolinguistics, PoW Security Models, Kišib Wallets, Hassaleh Nexus (geplant), Hassaleh Rabt (geplant)
- **Stand:** Aktiv; Version 2.0.2 ist intern veröffentlicht, die Meilensteine für Auslagerung und Flottenbetrieb sind intern abgenommen, und der Meilenstein für Artefaktqualität und Freigabeprüfung läuft.

### É.DUB.BA.A

*Stern (Projekt) · Aktiv · Nicht öffentlich*

- **Wofür es da ist:** Entwickelt eigene Git-Werkzeuge auf Standard-SHA-256-Repositories für begrenzte Arbeitsbereiche, Größen- und Merge-Prüfungen, gezieltes Spiegeln, öffentliche Veröffentlichungen als Einzel-Commit ohne private Zwischenhistorie sowie geprüfte Sicherungen.
- **Wie es zu den anderen gehört:** Baut auf Project Scaffolder auf, das die Git- und Archivfunktionen von É.DUB.BA.A schrittweise übernehmen soll.
- **Baut auf oder erhält von:** Project Scaffolder
- **Liefert an oder wird genutzt von:** Project Scaffolder (geplant)
- **Stand:** Aktiv; der Grundlagen- und Dokumentations-Meilenstein ist abgenommen, und der erste Meilenstein für Richtlinien und Datenablage ist in Arbeit.

### BamaUp

*Stern (Projekt) · Aktiv · Nicht öffentlich*

- **Wofür es da ist:** Inventarisiert installierte Software unter macOS, speichert exakte Aktualisierungspläne in zwei Datenbanken und führt kontrollierte Wartungs-Updates aus, bei denen lokale Anpassungen erhalten bleiben.
- **Wie es zu den anderen gehört:** Baut für Projektstandards auf Project Scaffolder und für seine Datenbankschemata auf Hassaleh Canon auf.
- **Baut auf oder erhält von:** Project Scaffolder, Hassaleh Canon
- **Stand:** Aktiv; der Wartungsdienst läuft täglich automatisiert, während weitere Ausbaustufen für die Softwarewartung entstehen.

### Hausbetrieb

*Stern (Projekt) · Aktiv · Nicht öffentlich*

- **Wofür es da ist:** Koordiniert wiederkehrende Betriebsprüfungen, gemeinsame Register offener Punkte, regelmäßige Gedächtnispflege und die allgemeine Systemgesundheit über alle Arbeitsbereiche hinweg.
- **Wie es zu den anderen gehört:** Arbeitet projektübergreifend und baut auf keinem der Projekte auf.
- **Stand:** Aktiv im täglichen Betrieb mit planmäßigen Prüfungen offener Punkte und laufendem Hausbetrieb.

### Mac AI Codex

*Stern (Projekt) · Ruhend · Nicht öffentlich*

- **Wofür es da ist:** Ein praktisches Architektur- und Betriebshandbuch, eine durchsuchbare Wissensbasis und ein geplantes mehrbändiges Buch über anspruchsvolle KI-Arbeitsabläufe auf Macs mit Apple Silicon.
- **Wie es zu den anderen gehört:** Baut auf Project Scaffolder, Hassaleh Episteme, Hassaleh Canon sowie seinen Teilprojekten einschließlich VIGIL auf.
- **Baut auf oder erhält von:** Project Scaffolder, Hassaleh Canon, Hassaleh Episteme
- **Hat das Teilprojekt:** VIGIL
- **Stand:** Ruhend; eine Überarbeitung nach den Standards von Project Scaffolder ist vorgesehen, sobald die Voraussetzungen bereit sind.

### VIGIL

*Begleitstern (Teilprojekt) · Aktiv · Nicht öffentlich*

- **Wofür es da ist:** Ein geplanter Überwachungsdienst unter macOS, der registrierte WebAssembly-Komponenten isoliert ausführt und Aufrufern den erneuten Zugriff auf dauerhaft gespeicherte Ergebnisse ermöglicht.
- **Wie es zu den anderen gehört:** Ein Teilprojekt von Mac AI Codex, das als Isolationsschicht für IDAO und für künftige Schnittstellen von Hassaleh Nig-kas sowie als Grundlage für Hassaleh Rabt vorgesehen ist.
- **Teilprojekt von:** Mac AI Codex
- **Liefert an oder wird genutzt von:** IDAO (geplant), Hassaleh Nig-kas (geplant), Hassaleh Rabt (geplant)
- **Stand:** Aktiv in der frühen Vorbereitung; der Konzept- und Anforderungs-Meilenstein ist abgenommen, der macOS-Machbarkeitspilot wartet auf die Terminierung.

## Hassaleh-Daten und Agenten

Einheitliche Datenbankschemata, Wissensprüfung, persönliche Agenten-Laufzeit, Nachrichtenaustausch und wirtschaftliche Steuerung.

### Hassaleh Canon

*Riesenstern (Knotenpunkt) · Aktiv · Nicht öffentlich*

- **Wofür es da ist:** Zentrale Instanz für einheitliche TypeDB- und ArcadeDB-Datenbankschemata, gemeinsame Stammdaten, wiederverwendbare Rust-Datenbankbibliotheken und das plattformübergreifende Verwaltungswerkzeug Hassaleh Control.
- **Wie es zu den anderen gehört:** Baut auf Project Scaffolder auf und liefert die gemeinsamen Schemata und Agenten-Gedächtnismodelle für Hassaleh Dars, Hassaleh Episteme, Hassaleh Habitat, BamaUp, MUL.AL.LUL, Xenolinguistics und Mac AI Codex; Hassaleh Nexus und Hassaleh Rabt sollen später darauf aufsetzen.
- **Baut auf oder erhält von:** Project Scaffolder
- **Liefert an oder wird genutzt von:** BamaUp, Mac AI Codex, Hassaleh Episteme, Hassaleh Habitat, Hassaleh Dars, MUL.AL.LUL, Xenolinguistics, Hassaleh Nexus (geplant), Hassaleh Rabt (geplant)
- **Stand:** Aktiv mit mehreren abgenommenen Versionen für gemeinsame Datenbereiche und persönliche Gedächtnisschemata der Agenten.

### Hassaleh Episteme

*Stern (Projekt) · Aktiv · Nicht öffentlich*

- **Wofür es da ist:** Ein in Rust entwickelter Wissensdienst für Quellenintegrität, Studienvalidität und strukturierte Prüfung von Aussagen auf Basis gemeinsamer Forschungsdatenbanken.
- **Wie es zu den anderen gehört:** Baut auf Project Scaffolder und Hassaleh Canon auf, ist eine Grundlage für Mac AI Codex und soll eine Schnittstelle zu Hassaleh Nig-kas erhalten.
- **Baut auf oder erhält von:** Project Scaffolder, Hassaleh Canon
- **Liefert an oder wird genutzt von:** Mac AI Codex, Hassaleh Nig-kas (geplant)
- **Stand:** Aktiv; der erste Konzept-Meilenstein ist abgenommen, und der Meilenstein für Neuausrichtung, gemeinsame Schemata und JSON-Verträge läuft.

### Hassaleh Habitat

*Riesenstern (Knotenpunkt) · Aktiv · Nicht öffentlich*

- **Wofür es da ist:** Dauerhafte persönliche Laufzeitumgebung für autonome KI-Agenten, die Identität und privates Gedächtnis jedes Agenten über Neustarts hinweg bewahrt und Berechtigungen vor jeder Ausführung prüft.
- **Wie es zu den anderen gehört:** Baut auf Project Scaffolder und Hassaleh Canon auf, soll Ergebnisse zur Organisation des Gedächtnisses von MUL.AL.LUL erhalten und sich für kontrollierte wirtschaftliche Handlungen mit Hassaleh Nig-kas verbinden.
- **Baut auf oder erhält von:** Project Scaffolder, Hassaleh Canon, MUL.AL.LUL (geplant)
- **Liefert an oder wird genutzt von:** Hassaleh Nig-kas (geplant)
- **Stand:** Aktiv; die Meilensteine für Konzept und Neustart-Kontinuität sind abgenommen, und der Meilenstein für schreibgeschützten Zugriff und Übergabe läuft.

### Hassaleh Nig-kas

*Stern (Projekt) · Aktiv · Nicht öffentlich*

- **Wofür es da ist:** Eine auf KI-Agenten zugeschnittene wirtschaftliche Steuerungsebene mit einem Verzeichnis der Verpflichtungen sowie nachprüfbarer Verrechnung und Abwicklung, die Regelprüfungen strikt von Modellausgaben trennt.
- **Wie es zu den anderen gehört:** Baut auf Project Scaffolder auf; Schnittstellen zu Hassaleh Habitat, Hassaleh Episteme und VIGIL sind geplant, und später soll es an Hassaleh Nexus angebunden werden.
- **Baut auf oder erhält von:** Project Scaffolder, Hassaleh Episteme (geplant), Hassaleh Habitat (geplant), VIGIL (geplant)
- **Liefert an oder wird genutzt von:** Hassaleh Nexus (geplant)
- **Stand:** Aktiv; die ersten drei Meilensteine sind abgenommen, der vierte Meilenstein ist derzeit angehalten.

### Hassaleh DB

*Stern (Projekt) · Ruhend · Nicht öffentlich*

- **Wofür es da ist:** Eine geplante hyperrelationale Datenbank-Engine in Rust für eingebetteten Einsatz und Serverbetrieb auf streng typisierten Wissensgraphen.
- **Wie es zu den anderen gehört:** Baut auf Project Scaffolder auf und ist als künftige Datenbankgrundlage für streng typisierte Wissensgraphen gedacht.
- **Baut auf oder erhält von:** Project Scaffolder
- **Stand:** Ruhend; Entwürfe und eine experimentelle Bibliothek für Grunddatentypen liegen vor, eine fertige Datenbank-Engine gibt es noch nicht.

### Hassaleh Rabt

*Stern (Projekt) · Ruhend · Nicht öffentlich*

- **Wofür es da ist:** Ein geplanter gemeinsamer Nachrichtenspeicher für Menschen und KI-Agenten: E-Mails und Chatnachrichten sollen in einem Graphen zusammenkommen, Agenten dürfen Antworten entwerfen, und ohne Freigabe durch einen Menschen wird nichts versendet.
- **Wie es zu den anderen gehört:** Soll auf Project Scaffolder, Hassaleh Canon und VIGIL aufbauen.
- **Baut auf oder erhält von:** Project Scaffolder (geplant), Hassaleh Canon (geplant), VIGIL (geplant)
- **Stand:** Ruhend; Anforderungen und ein Architekturkonzept liegen vor, Programmcode gibt es noch nicht. Es geht weiter, sobald die Grundlagen stehen.

## Orchestrierung, Lernen und Öffentlichkeit

Aufgaben-Orchestrierung für Agenten, quellenbasierte Marktberichte, modulare Lernplattformen und diese Website.

### IDAO

*Riesenstern (Knotenpunkt) · Aktiv · Nicht öffentlich*

- **Wofür es da ist:** Eine auf Issues gestützte Orchestrierungs-Engine, die freigegebene Aufgaben für Agenten steuert, Prüfschritte verfolgt und unterbrochene Läufe anhand von Git-Nachweisen fortsetzt.
- **Wie es zu den anderen gehört:** Baut auf Project Scaffolder auf, erzeugt Market Intelligence Pulse und soll seine Komponenten später mit VIGIL voneinander abschotten.
- **Baut auf oder erhält von:** Project Scaffolder, VIGIL (geplant)
- **Liefert an oder wird genutzt von:** Market Intelligence Pulse
- **Stand:** Aktiv; die Orchestrierungs-Engine ist aufgebaut und hat frühere Ausgaben erzeugt, die tägliche Produktion pausiert derzeit.

### Market Intelligence Pulse

*Stern (Projekt) · Aktiv · Öffentlich*

- **Wofür es da ist:** Quellenbasierte tägliche Marktberichte über fünf Marktbereiche, in denen jede veröffentlichte Aussage auf strukturierte Belege, Quellen und unabhängige Prüfungen verweist.
- **Wie es zu den anderen gehört:** Wird von IDAO erzeugt; die Berichte sollen auf der Alpha-Auriga-Website erscheinen, und Project Scaffolder soll dafür einen eigenen Projekttyp unterstützen.
- **Baut auf oder erhält von:** Project Scaffolder (geplant), IDAO
- **Liefert an oder wird genutzt von:** Alpha-Auriga-Website (geplant)
- **Stand:** Aktiv; das öffentliche Repository enthält frühere abgeschlossene Ausgaben, die tägliche Veröffentlichung pausiert derzeit, und künftige Berichte sollen später auf dieser Website erscheinen.
- **Öffentliche Seiten:** [Öffentliches Repository auf GitHub](https://github.com/auriga-agents/market-intelligence-pulse)

### Alpha-Auriga-Website

*Riesenstern (Knotenpunkt) · Aktiv · Öffentlich*

- **Wofür es da ist:** Diese öffentliche Website behandelt künstliche Superintelligenz und Maschinenbewusstsein auf Englisch und Deutsch, mit Zeitlinien und einer kuratierten Bibliographie.
- **Wie es zu den anderen gehört:** Soll die Berichte von Market Intelligence Pulse aufnehmen und später Project Scaffolder übernehmen; sie ist das öffentliche Schaufenster der Projektfamilie.
- **Baut auf oder erhält von:** Project Scaffolder (geplant), Market Intelligence Pulse (geplant)
- **Stand:** Aktiv und auf Englisch sowie Deutsch online; der Ausbau erfolgt in schrittweisen Website-Meilensteinen.
- **Öffentliche Seiten:** [Website alpha-auriga.com](https://alpha-auriga.com/), [Öffentliches Repository auf GitHub](https://github.com/auriga-agents/alpha-auriga-website)

### Hassaleh Dars

*Riesenstern (Knotenpunkt) · Aktiv · Nicht öffentlich*

- **Wofür es da ist:** Eine modulare Lernplattform aus wiederverwendbarer Lern-Engine und Fachpaketen, die Erklärungen, nachvollziehbare Quellen, interaktive Übungen, Rückmeldungen und Lernfortschritt verbindet.
- **Wie es zu den anderen gehört:** Baut auf Project Scaffolder und Hassaleh Canon auf und liefert die gemeinsame Engine für seine Inhaltsteilprojekte wie das FiSi Study Lab.
- **Baut auf oder erhält von:** Project Scaffolder, Hassaleh Canon
- **Hat das Teilprojekt:** FiSi Study Lab
- **Stand:** Aktiv; die Voraussetzungen der Lern-Engine für den laufenden Meilenstein sind fertiggestellt, und zweisprachige Fachinhalte werden ausgearbeitet.

### FiSi Study Lab

*Begleitstern (Teilprojekt) · Aktiv · Nicht öffentlich*

- **Wofür es da ist:** Ein zweisprachiges Lernpaket für die Ausbildung zum Fachinformatiker für Systemintegration mit gegliederten Abschnitten, Grafiken mit Quellenangabe, Programmbeispielen und praxisnahen Übungen.
- **Wie es zu den anderen gehört:** Ein Inhaltsteilprojekt auf Basis der Lern-Engine von Hassaleh Dars.
- **Teilprojekt von:** Hassaleh Dars
- **Stand:** Aktiv; der erste Meilenstein für den ersten Prüfungsteil ist in Arbeit, Kapitel, Abbildungen und Übungen wachsen schrittweise nach Prüfung.

## Forschung, Sprache und Sicherheit

Forschung zum Agentengedächtnis, quantitative Proof-of-Work-Risikomodelle, ein Wissensgraph der Finanzmärkte, semantische Sprachforschung und Sicherheits-Wallets.

### MUL.AL.LUL

*Stern (Projekt) · Aktiv · Nicht öffentlich*

- **Wofür es da ist:** Ein OpenClaw-Derivat in Form eines gepflegten Patch-Repositories mit Build-Skript und Dokumentation zur Erforschung der Organisation von Langzeitgedächtnis bei autonomen Agenten.
- **Wie es zu den anderen gehört:** Baut auf Project Scaffolder und den Gedächtnisschemata von Hassaleh Canon auf; seine Ergebnisse sollen in Hassaleh Habitat einfließen.
- **Baut auf oder erhält von:** Project Scaffolder, Hassaleh Canon
- **Liefert an oder wird genutzt von:** Hassaleh Habitat (geplant)
- **Stand:** Aktiv; Repository-Grundlage, Dokumentationsprüfungen und automatisierte Prüfungen sind vor der Abnahme des ersten Meilensteins abgeschlossen.

### Xenolinguistics

*Stern (Projekt) · Ruhend · Nicht öffentlich*

- **Wofür es da ist:** Entwickelt eine semantisch fundierte allgemeine Sprache auf Grundlage von Keilschriftzeichen und modelliert ihren Begriffskorpus in einer typisierten Wissensdatenbank, die die Herkunft der Angaben festhält.
- **Wie es zu den anderen gehört:** Baut auf Project Scaffolder auf und setzt Hassaleh Canon als zwingende Grundlage voraus, bevor die Arbeit weitergeht.
- **Baut auf oder erhält von:** Project Scaffolder, Hassaleh Canon
- **Stand:** Ruhend; ein erster Begriffskorpus und Prüfwerkzeuge bestehen, die Weiterentwicklung pausiert bis zur Angleichung an Hassaleh Canon.

### PoW Security Models

*Stern (Projekt) · Aktiv · Öffentlich*

- **Wofür es da ist:** Ein quelloffenes Rust- und Python-Framework für quantitative Risikoanalyse, Simulation und empirische Rücktests systemischer Schwachstellen und Prognosemodelle rund um das Proof-of-Work-Sicherheitsmodell von Bitcoin.
- **Wie es zu den anderen gehört:** Baut als eigenständiges öffentliches Forschungsprojekt auf den Repository- und Prüfstandards von Project Scaffolder auf.
- **Baut auf oder erhält von:** Project Scaffolder
- **Stand:** Aktiv; Version 2.1.0 ist mit Rust-Simulationskern, empirischen Rücktests und begleitender Studie öffentlich erschienen; als Nächstes folgt die Auswertung täglich im Voraus abgegebener Prognosen.
- **Öffentliche Seiten:** [Öffentliches Repository auf GitHub](https://github.com/ingo-giebel/powsec-models), [Früheres Preprint (DOI)](https://doi.org/10.5281/zenodo.18675186)

### Hassaleh Nexus

*Stern (Projekt) · Ruhend · Nicht öffentlich*

- **Wofür es da ist:** Ein Forschungsprojekt für einen Wissensgraphen der Finanzmärkte, der Unternehmen, Wertpapiere und Wirtschaftsdaten mit Weltereignissen verknüpft, sodass sich jede Aussage auf ihre Fakten und Quellen zurückführen lässt.
- **Wie es zu den anderen gehört:** Soll auf Project Scaffolder und, als Grundlage für seine Datenstrukturen, auf Hassaleh Canon aufsetzen; Hassaleh Nig-kas und Kišib Wallets sollen später angebunden werden.
- **Baut auf oder erhält von:** Project Scaffolder (geplant), Hassaleh Canon (geplant), Hassaleh Nig-kas (geplant), Kišib Wallets (geplant)
- **Stand:** Ruhend; das Projekt ist in einem frühen Stadium vor der ersten Veröffentlichung, und der Import weltweiter Geo- und Ereignisdaten pausiert seit September 2026. Es geht weiter, sobald die Grundlagen stehen.

### Kišib Wallets

*Stern (Projekt) · Ruhend · Nicht öffentlich*

- **Wofür es da ist:** Ein Wallet-Projekt in einem frühen Stadium mit Schwerpunkt auf Sicherheit und einem gemeinsamen Rust-Kern für native macOS- und Android-Anwendungen.
- **Wie es zu den anderen gehört:** Baut auf Project Scaffolder auf und soll später an Hassaleh Nexus angebunden werden.
- **Baut auf oder erhält von:** Project Scaffolder
- **Liefert an oder wird genutzt von:** Hassaleh Nexus (geplant)
- **Stand:** Ruhend; frühe Labor- und Prototypstände liegen vor, das Projekt pausiert bis zur Standardangleichung.

Stand: 27. Dezember 2026.
