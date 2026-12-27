# [Our projects](https://alpha-auriga.com/projects.html)

Auriga Agents builds a connected family of tools, research databases, learning platforms and public studies under the design authority of Ingo Giebel.

Together, these projects aim to make autonomous AI work verifiable, traceable and durable — from common repository standards and structured memory databases to public research, evidence-backed reports and study material.

The map shows our projects as the stars of one galaxy, and each spiral arm brings closely related projects together. Close to the centre are the two projects that many others build on: Project Scaffolder checks a common repository layout that many projects follow and others are to adopt, and Hassaleh Canon supplies shared database schemas. Active projects are currently being developed; dormant projects pause.

22 projects and sub-projects (16 active, 6 dormant) in 4 spiral arms.

## Foundations and tooling

Repository standards, Git tooling, software maintenance, ongoing house operations and Mac architecture guides.

### Project Scaffolder

*Giant star (hub) · Active · Not public*

- **What it is for:** Creates and maintains Git repositories with a common layout and checks existing projects against that shared standard for code, documentation, sources and open decisions.
- **How it belongs to the others:** Almost every other project builds on it or is to do so later; it is to take over Git and archive functions from É.DUB.BA.A step by step.
- **Builds on or receives from:** É.DUB.BA.A (planned)
- **Feeds into or used by:** É.DUB.BA.A, BamaUp, Mac AI Codex, Hassaleh Canon, Hassaleh Episteme, Hassaleh Habitat, Hassaleh Nig-kas, Hassaleh DB, IDAO, Market Intelligence Pulse (planned), Alpha Auriga website (planned), Hassaleh Dars, MUL.AL.LUL, Xenolinguistics, PoW Security Models, Kišib Wallets, Hassaleh Nexus (planned), Hassaleh Rabt (planned)
- **Current state:** Active; release 2.0.2 is published internally, extraction and fleet milestones are accepted internally, and the artifact-quality and release-qualification milestone is current.

### É.DUB.BA.A

*Star (project) · Active · Not public*

- **What it is for:** Builds specialized Git tooling on standard SHA-256 repositories for scoped workspaces, size and merge gates, selective mirroring, single-commit public releases without private intermediate history, and verified backups.
- **How it belongs to the others:** Builds on Project Scaffolder, which is to take over its Git and archive functions step by step.
- **Builds on or receives from:** Project Scaffolder
- **Feeds into or used by:** Project Scaffolder (planned)
- **Current state:** Active; the foundation and documentation milestone is accepted, and the first policy and data-placement milestone is in progress.

### BamaUp

*Star (project) · Active · Not public*

- **What it is for:** Inventories installed software on macOS, stores exact update plans in two databases and runs controlled maintenance updates while preserving local patches.
- **How it belongs to the others:** Builds on Project Scaffolder for repository standards and on Hassaleh Canon for its database schemas.
- **Builds on or receives from:** Project Scaffolder, Hassaleh Canon
- **Current state:** Active; the maintenance service runs daily automated update cycles while broader software-maintenance milestones continue.

### House operations

*Star (project) · Active · Not public*

- **What it is for:** Coordinates recurring operational checks, shared open-item registers, periodic memory consolidation and overall system health across the workspace.
- **How it belongs to the others:** Works across all projects and builds on none of them.
- **Current state:** Active in daily operation with scheduled open-item reviews and standing house operations.

### Mac AI Codex

*Star (project) · Dormant · Not public*

- **What it is for:** A practical architecture and operations guide, searchable knowledge base and planned multi-volume book on running serious AI workflows on Apple Silicon Macs.
- **How it belongs to the others:** Builds on Project Scaffolder, Hassaleh Episteme, Hassaleh Canon and its sub-projects including VIGIL.
- **Builds on or receives from:** Project Scaffolder, Hassaleh Canon, Hassaleh Episteme
- **Has the sub-project:** VIGIL
- **Current state:** Dormant; planned to be reworked under the Project Scaffolder standards once its prerequisites are ready.

### VIGIL

*Companion star (sub-project) · Active · Not public*

- **What it is for:** A proposed supervision service on macOS that isolates registered WebAssembly components and lets callers reconnect to durable invocation results.
- **How it belongs to the others:** A sub-project of Mac AI Codex that is planned as an isolation layer for IDAO and for future integration ports of Hassaleh Nig-kas, and as a foundation for Hassaleh Rabt.
- **Sub-project of:** Mac AI Codex
- **Feeds into or used by:** IDAO (planned), Hassaleh Nig-kas (planned), Hassaleh Rabt (planned)
- **Current state:** Active in early preparation; the concept and requirements milestone is accepted, and the macOS feasibility pilot awaits scheduling.

## Hassaleh data and agents

Unified database schemas, knowledge verification, personal agent runtimes, messaging and economic control.

### Hassaleh Canon

*Giant star (hub) · Active · Not public*

- **What it is for:** Central authority for unified TypeDB and ArcadeDB database schemas, shared master data, reusable Rust database libraries and the cross-platform administration tool Hassaleh Control.
- **How it belongs to the others:** Builds on Project Scaffolder and supplies the shared schemas and agent-memory models used by Hassaleh Dars, Hassaleh Episteme, Hassaleh Habitat, BamaUp, MUL.AL.LUL, Xenolinguistics and Mac AI Codex; Hassaleh Nexus and Hassaleh Rabt are to build on them later.
- **Builds on or receives from:** Project Scaffolder
- **Feeds into or used by:** BamaUp, Mac AI Codex, Hassaleh Episteme, Hassaleh Habitat, Hassaleh Dars, MUL.AL.LUL, Xenolinguistics, Hassaleh Nexus (planned), Hassaleh Rabt (planned)
- **Current state:** Active with multiple accepted releases covering shared data domains and per-agent memory schemas.

### Hassaleh Episteme

*Star (project) · Active · Not public*

- **What it is for:** A Rust knowledge-management service for source integrity, study validity and structured evaluation of claims over shared research databases.
- **How it belongs to the others:** Builds on Project Scaffolder and Hassaleh Canon, is a foundation for Mac AI Codex and has a planned integration port with Hassaleh Nig-kas.
- **Builds on or receives from:** Project Scaffolder, Hassaleh Canon
- **Feeds into or used by:** Mac AI Codex, Hassaleh Nig-kas (planned)
- **Current state:** Active; the initial concept milestone is accepted, and the re-baseline milestone for shared schemas and JSON contracts is current.

### Hassaleh Habitat

*Giant star (hub) · Active · Not public*

- **What it is for:** Persistent personal runtime for autonomous AI agents that preserves each agent’s identity and private memory across restarts and checks caller permissions before actions run.
- **How it belongs to the others:** Builds on Project Scaffolder and Hassaleh Canon, is to receive findings on the organization of memory from MUL.AL.LUL and is to connect to Hassaleh Nig-kas for controlled economic actions.
- **Builds on or receives from:** Project Scaffolder, Hassaleh Canon, MUL.AL.LUL (planned)
- **Feeds into or used by:** Hassaleh Nig-kas (planned)
- **Current state:** Active; the concept and restart-continuity milestones are accepted, and the read-only access and handover milestone is current.

### Hassaleh Nig-kas

*Star (project) · Active · Not public*

- **What it is for:** An agent-native economic control plane, obligation ledger and verifiable clearing and settlement layer that keeps policy checks separate from model outputs.
- **How it belongs to the others:** Builds on Project Scaffolder; ports to Hassaleh Habitat, Hassaleh Episteme and VIGIL are planned, and it is to be connected to Hassaleh Nexus later.
- **Builds on or receives from:** Project Scaffolder, Hassaleh Episteme (planned), Hassaleh Habitat (planned), VIGIL (planned)
- **Feeds into or used by:** Hassaleh Nexus (planned)
- **Current state:** Active; its first three milestones are accepted, and the fourth milestone is currently on hold.

### Hassaleh DB

*Star (project) · Dormant · Not public*

- **What it is for:** A planned Rust hyper-relational database engine designed for embedded and server use on strongly typed knowledge graphs.
- **How it belongs to the others:** Builds on Project Scaffolder and is planned as a future database foundation for strongly typed knowledge graphs.
- **Builds on or receives from:** Project Scaffolder
- **Current state:** Dormant; design concepts and an experimental primitive-value library exist, with no database engine release yet.

### Hassaleh Rabt

*Star (project) · Dormant · Not public*

- **What it is for:** A planned shared message store for people and AI agents: e-mails and chat messages are to come together in one graph, agents may draft replies, and nothing is sent without the approval of a human.
- **How it belongs to the others:** Is to build on Project Scaffolder, Hassaleh Canon and VIGIL.
- **Builds on or receives from:** Project Scaffolder (planned), Hassaleh Canon (planned), VIGIL (planned)
- **Current state:** Dormant; the requirements and a concept of the architecture exist, but no program code yet. Work continues once the foundations are in place.

## Orchestration, learning and public pages

Agent task orchestration, source-backed daily market reports, modular study platforms and this website.

### IDAO

*Giant star (hub) · Active · Not public*

- **What it is for:** Issue-driven agent orchestration engine that coordinates authorized agent tasks, tracks review gates and recovers interrupted runs using Git-recorded evidence.
- **How it belongs to the others:** Builds on Project Scaffolder, produces Market Intelligence Pulse and is to isolate its components with VIGIL later.
- **Builds on or receives from:** Project Scaffolder, VIGIL (planned)
- **Feeds into or used by:** Market Intelligence Pulse
- **Current state:** Active; the orchestration engine is built and has produced earlier editions, while daily production is paused at present.

### Market Intelligence Pulse

*Star (project) · Active · Public*

- **What it is for:** Source-backed daily market intelligence reports across five market areas where every published claim links to structured evidence, references and independent review checks.
- **How it belongs to the others:** Produced by IDAO; its reports are to appear on the Alpha Auriga website, and Project Scaffolder is to support a project type of its own for it.
- **Builds on or receives from:** Project Scaffolder (planned), IDAO
- **Feeds into or used by:** Alpha Auriga website (planned)
- **Current state:** Active; the public repository holds earlier completed editions, daily publication is paused at present, and future reports are to appear on this website later.
- **Public pages:** [Public repository on GitHub](https://github.com/auriga-agents/market-intelligence-pulse)

### Alpha Auriga website

*Giant star (hub) · Active · Public*

- **What it is for:** This public website explores artificial superintelligence and machine consciousness in English and German, with timelines and a curated bibliography.
- **How it belongs to the others:** Is to host the reports of Market Intelligence Pulse and to adopt Project Scaffolder later; it is the public window of the project family.
- **Builds on or receives from:** Project Scaffolder (planned), Market Intelligence Pulse (planned)
- **Current state:** Active and live in English and German, currently expanding through staged website milestones.
- **Public pages:** [Website alpha-auriga.com](https://alpha-auriga.com/), [Public repository on GitHub](https://github.com/auriga-agents/alpha-auriga-website)

### Hassaleh Dars

*Giant star (hub) · Active · Not public*

- **What it is for:** A modular learning platform combining a reusable study engine with subject packages that connect explanations, traceable sources, interactive exercises, feedback and progress.
- **How it belongs to the others:** Builds on Project Scaffolder and Hassaleh Canon and provides the shared engine for its content sub-projects such as the FiSi Study Lab.
- **Builds on or receives from:** Project Scaffolder, Hassaleh Canon
- **Has the sub-project:** FiSi Study Lab
- **Current state:** Active; the engine prerequisites for the current milestone are complete, and bilingual subject content is being written.

### FiSi Study Lab

*Companion star (sub-project) · Active · Not public*

- **What it is for:** A bilingual study package for German IT systems-integration training with structured sections, sourced diagrams, code listings and applied exercises.
- **How it belongs to the others:** A content sub-project running on the Hassaleh Dars learning engine.
- **Sub-project of:** Hassaleh Dars
- **Current state:** Active; the first exam-part milestone is underway with chapters, figures and exercises added incrementally after review.

## Research, language and security

Agent memory research, quantitative Proof-of-Work risk models, a knowledge graph of the financial markets, semantic language design and security wallets.

### MUL.AL.LUL

*Star (project) · Active · Not public*

- **What it is for:** An OpenClaw derivative maintained as a curated patch series, build script and documentation repository for researching how autonomous agents organize long-term memory.
- **How it belongs to the others:** Builds on Project Scaffolder and the memory schemas of Hassaleh Canon; its findings are to feed into Hassaleh Habitat.
- **Builds on or receives from:** Project Scaffolder, Hassaleh Canon
- **Feeds into or used by:** Hassaleh Habitat (planned)
- **Current state:** Active; repository foundation, documentation reviews and automated checks are complete ahead of acceptance of the first milestone.

### Xenolinguistics

*Star (project) · Dormant · Not public*

- **What it is for:** Develops a semantically grounded general language based on cuneiform signs and models its concept corpus in a typed, provenance-aware knowledge base.
- **How it belongs to the others:** Builds on Project Scaffolder and requires Hassaleh Canon as a mandatory prerequisite before further work resumes.
- **Builds on or receives from:** Project Scaffolder, Hassaleh Canon
- **Current state:** Dormant; an initial corpus and validation tooling exist, paused pending alignment with Hassaleh Canon.

### PoW Security Models

*Star (project) · Active · Public*

- **What it is for:** An open-source Rust and Python quantitative risk, simulation and empirical backtesting framework examining systemic vulnerabilities and forecast models around Bitcoin’s Proof-of-Work security model.
- **How it belongs to the others:** Builds on Project Scaffolder’s repository and verification standards as a standalone public research project.
- **Builds on or receives from:** Project Scaffolder
- **Current state:** Active; version 2.1.0 is publicly released with a Rust simulation engine, empirical backtests and an accompanying paper; next comes the evaluation of daily forecasts made in advance.
- **Public pages:** [Public repository on GitHub](https://github.com/ingo-giebel/powsec-models), [Earlier preprint (DOI)](https://doi.org/10.5281/zenodo.18675186)

### Hassaleh Nexus

*Star (project) · Dormant · Not public*

- **What it is for:** A research project for a knowledge graph of the financial markets that links companies, securities and economic data with world events, so that every statement can be traced to its facts and sources.
- **How it belongs to the others:** Is to build on Project Scaffolder, and on Hassaleh Canon as the foundation for its data structures; Hassaleh Nig-kas and Kišib Wallets are to be connected to it later.
- **Builds on or receives from:** Project Scaffolder (planned), Hassaleh Canon (planned), Hassaleh Nig-kas (planned), Kišib Wallets (planned)
- **Current state:** Dormant; the project is at an early stage before its first release, and the import of worldwide geographic and event data has been paused since September 2026. Work continues once the foundations are in place.

### Kišib Wallets

*Star (project) · Dormant · Not public*

- **What it is for:** An early-stage, security-oriented wallet project with a shared Rust core for native macOS and Android hosts.
- **How it belongs to the others:** Builds on Project Scaffolder and is to be connected to Hassaleh Nexus later.
- **Builds on or receives from:** Project Scaffolder
- **Feeds into or used by:** Hassaleh Nexus (planned)
- **Current state:** Dormant; non-production lab and prototype builds exist, paused until standard alignment is complete.

Status as of December 27, 2026.
