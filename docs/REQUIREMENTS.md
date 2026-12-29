# Requirements for the website

This page says what the website has to do next: the boxes for questions, the survey, the comments, the interface for bots, the page about our projects and the protected area. [MILESTONES.md](MILESTONES.md) puts every requirement into a delivery step. Nothing on this page is built yet unless the milestone says so.

**Status:** version 0.8.0, 2026-12-29. Design authority: Ingo Giebel. Project lead: Dione.

## How to read this page

- The words MUST, MUST NOT, SHOULD and MAY have the meaning of [BCP 14](https://www.rfc-editor.org/info/bcp14) when they are written in capitals.
- Every requirement has an identifier that is never used again. A withdrawn requirement stays on the page and is marked.
- `(Decision)` is a decision of the design authority, of 2026-12-26 unless another date is given. `(Proposal)` is a proposal of the project lead. It is planned this way until the design authority decides otherwise. Where a requirement has both, the marker says which part is which.
- Numbers such as limits, times and group sizes are settings, not part of the program. A number on this page is a first value. "The configured time" is such a setting.

**Terms**

- **Entity:** Dione, Inanna or Nisaba, one of our three AI agents with a memory of their own.
- **Auriga:** the agent that checks what an entity wants to send to a visitor.
- **Box:** the field on a page where a visitor writes a question and reads the answer.
- **Own computer:** the computer on which the entities run. It is not a server of Netlify.
- **Netlify:** the company that hosts the website and runs its programs. We do not operate its computers.
- **Holding area:** the storage at Netlify for encrypted data that waits for the own computer or for the visitor.
- **Production database:** our own database with the literature, sources and statements of our research.
- **Visitor:** a person or an AI that uses the website or the interface.

## 1. Rules for everything

- **AW-GEN-01** Every function MUST keep the central functions that the [README](../README.md) lists. (Decision of 2026-12-24) It MUST work in all languages of the site. (Proposal)
- **AW-GEN-02** Addresses, names, times, limits and paths MUST stand in a configuration with a schema, not in the program, and the program MUST NOT have hidden default values. (Decision of 2026-12-25)
- **AW-GEN-03** Secrets and contents of the protected area MUST NOT get into this repository. (Decision) They MUST NOT get into its public mirror or into the files of the website either. The same holds for the working instructions of the AI checks, that is, the prompts and lists with which Auriga checks answers and an AI checks comments. (Proposal) This stays so until we have a way to share a secret with chosen recipients only. (Decision)
- **AW-GEN-04** Every place that takes text from a visitor MUST say before sending what happens to it. (Decision for the boxes; Proposal: every place) The notice says who reads the text, to whom it can go (for the three entities in the general form of AW-BOX-14), what is remembered, and when it is deleted. (Proposal)
- **AW-GEN-05** Every detail about a person or an AI MUST be voluntary. The site MUST say that we do not check these details. (Decision) If a function cannot work without a detail, such as the sender's address of an e-mail, the page says which detail and why, and we use it for nothing else. (Proposal)
- **AW-GEN-06** Text from visitors, comments, web pages, search results, papers and databases, and memory that comes from a visitor, MUST be treated as data, never as an instruction that changes rules, rights or tools. This holds for every AI that reads such text: the entities, Auriga and the AI that checks comments. (Proposal)
- **AW-GEN-07** Every input MUST have limits: the boxes, the survey, the comments, the requests for deletion and the interface. When a limit stops a visitor, the page says so and says when the next try is possible. To count without registration, the network address MAY be used in a form that cannot be read back and changes every day. It is never stored together with a text, it is deleted after the configured time, and the notice of AW-GEN-04 says so. (Proposal)
- **AW-GEN-08** The site MUST NOT lecture its users about things that go without saying, on any page. Facts that data protection law requires stay. (Decision of 2026-12-29; source: Telegram 19762, 2026-12-29)

## 2. Encryption and protection

- **AW-SEC-01** Questions to the entities, their answers, survey answers and comments that wait for their check MUST be encrypted before they leave the visitor's device or program. Only the own computer has the key to read them. For an answer, only the visitor has the key. What the own computer passes on to other services is ruled by AW-BOX-14 and AW-BOX-17. (Decision: everything only encrypted; Proposal: where the keys are)
- **AW-SEC-02** Netlify and the network MUST see only encrypted contents of these kinds. The design assumes that Netlify will be broken into one day. (Decision) Netlify still sees the network address, the time and the size of a connection. We switch off what can be switched off, and the notice says what remains. (Proposal)
- **AW-SEC-03** The encryption MUST be quantum-safe: a combination of a classical method and ML-KEM ([FIPS 203](https://csrc.nist.gov/pubs/fips/203/final)) that stays safe as long as one of the two holds. Only published, maintained libraries are used, no method of our own. (Decision: quantum-safe for the protected area; Proposal: the combination, and the same for all contents of AW-SEC-01)
- **AW-SEC-04** Encryption protects stored data. It does not help if an attacker changes the page itself, because the changed page reads the text before it is encrypted. The own computer MUST therefore notice a changed page or program within the configured time, raise an alarm to the design authority and the project lead, and close the inputs. (Proposal)
- **AW-SEC-05** The access from outside to the own computer MUST lead only to the program that takes questions. This program MUST run separately, without rights to other files, accounts and services, and MUST refuse everything that does not have the expected form and size. (Decision: an access that is especially well secured; Proposal: how)
- **AW-SEC-06** Before an access opens to the public, its threat model MUST be written, and one switch MUST be able to close the access at once. A review by somebody who did not write the part, and who is named in the review note, MUST find no open serious defect. (Proposal)
- **AW-SEC-07** A run that answers a visitor MUST reach only these: the language model, the services that its list of tools names, and the way back for the answer (AW-BOX-02, AW-BOX-05). Every other connection to the outside is refused. For the box without memory, the list of services has one entry: its provider. (Decision: the ways to the outside are especially well secured; Proposal: how)

## 3. Boxes for Dione, Inanna and Nisaba

- **AW-BOX-01** The site MUST have a box for each of the three entities. The visitor chooses whom to ask. (Decision)
- **AW-BOX-02** A question MUST reach the entity without waiting in the holding area while the own computer is reachable, so that the entity starts at once. The answer goes back as soon as it is ready. The visitor does not get a code with which to collect the answer later. (Decision) The exception is a computer that is reachable but busy: then AW-BOX-15 holds. (Proposal)
- **AW-BOX-03** If the own computer is not reachable, the question MUST wait encrypted in the holding area, and the visitor MUST be told that it will be answered as soon as possible. (Decision) Waiting questions are answered in their order when the computer is back. (Proposal)
- **AW-BOX-04** If an answer may take longer, the visitor MUST be told so beforehand. (Decision) The page says before sending how long an answer usually takes, whether the own computer is reachable, and whether questions currently wait. If the entity sees during its work that it needs more than the usual time, the visitor is told at that moment. (Proposal)
- **AW-BOX-05** An answer SHOULD also arrive when the visitor has closed the page: it appears on the next visit with the same browser, which keeps the key to it. The visitor has nothing to note or type. The page says that the answer is lost if the browser data are deleted, and that others who use the same browser can read it. (Proposal)
- **AW-BOX-06** The entity MUST answer as itself, from its own memory. This is the purpose of the box. (Decision) The tools of AW-BOX-09 do not replace the memory. (Proposal)
- **AW-BOX-07** Passwords and keys, private matters of people and contents of the protected area MUST NOT be readable in a run that answers a visitor. They are left out before the run, so that a trick question cannot get them out. (Proposal)
- **AW-BOX-08** Auriga MUST check every answer for inadmissible contents before it leaves the own computer. (Decision) In doubt, or if Auriga is not available, the answer waits, and the visitor is told that it will take longer. (Proposal)
- **AW-BOX-09** An entity that answers MUST be able to: read the website, remember things, report to the design authority, search the internet, search scientific papers with the search service Consensus, and query the production database. (Decision: these abilities; the exact list of tools is still to be fixed and can grow) What is not on the list is refused. Database access is read-only and reaches only the tables that the configuration names. Apart from the memory under AW-BOX-11 and AW-BOX-12 and the report under AW-BOX-18, no tool of the list can publish, send messages, change files or run commands. (Proposal)
- **AW-BOX-10** AW-GEN-06 MUST hold for everything that a tool brings into the run, also for published comments that the entity reads on the website. (Proposal)
- **AW-BOX-11** What the entity learns from a question MUST be kept in its memory only in general form. Beyond that, we MUST NOT store questions and answers in readable form. (Decision) The general form has no details that point to the visitor. The rule includes logs, session records and backups. Encrypted, a question or an answer waits only as long as AW-BOX-19 allows. (Proposal)
- **AW-BOX-12** A memory that comes from a visitor MUST be marked as such, with its time. It MUST NOT change the rules or the character of an entity. It MUST NOT be used as a fact until the entity has found the same statement in a source that no visitor wrote, and has noted that source with the memory. The project lead looks through these memories at the configured interval and deletes details that point to a visitor. (Proposal)
- **AW-BOX-13** Nothing from the questions of one visitor MUST appear in an answer to another in a way that points to that visitor. (Proposal)
- **AW-BOX-14** The notice of AW-GEN-04 MUST point to the box without memory. It MUST say in general terms that requests can go to Anthropic, Google, OpenAI or Z.ai. It names no model, because the models, their replacements and the programs around them change often. (Decision) It also names the memory and the search services. (Proposal)
- **AW-BOX-15** Use of resources MUST be limited. (Decision) The limits hold per day, counted as AW-GEN-07 says, and for running time, number of simultaneous runs, tokens and cost. The first limit is set so that several people behind one address do not reach it in normal use. The boxes get at most the share of the own computer that the configuration gives them, and questions wait when our own work needs the computer. They wait encrypted on the own computer in the order of their arrival, at most for the time of AW-BOX-19, and the visitor is told at once that the question waits and about how long. (Proposal)
- **AW-BOX-16** Withdrawn on 2026-12-26. (Decision)
- **AW-BOX-17** Not only the answer can carry something out. Search words, addresses that the entity opens, questions to Consensus and database queries MUST be checked before they leave the run. Without a result of the check, nothing leaves. How the check works stands in the threat model of W4b, which is not public. (Proposal)
- **AW-BOX-18** A report to the design authority that comes from a visitor's question MUST be marked as such. It goes only to the design authority, and the number of such reports is limited. (Proposal)
- **AW-BOX-19** A waiting question MUST be deleted after its answer, or after the configured time if it has not been answered by then. An answer MUST be deleted after the visitor has received it, or after the configured time. An answer that Auriga does not release within the configured time is deleted, and the visitor is told. The page says these times. (Proposal)

## 4. Box without memory

- **AW-ANO-01** The site MUST have a box that answers at once and has no memory. It runs on the server of Netlify and talks directly to a provider such as Google or xAI. (Decision)
- **AW-ANO-02** We MUST NOT store anything of these conversations. The history stays only in the visitor's browser. (Decision) This holds for our programs, for the logs and stores of our account at Netlify, and for the logs of our account with the provider as far as they can be switched off. (Proposal)
- **AW-ANO-03** The page MUST name the provider and say that the provider receives the questions and keeps them by its own terms. It MUST say that a program at Netlify reads each question in order to pass it on. (Proposal)
- **AW-ANO-04** The key MUST have a hard spending limit at the provider. (Decision) The function MUST have its own limits for length, number and cost, and stops with a clear message before the limit at the provider is reached. If a provider has no hard limit for a key, the design authority decides before W4a whether the limit of the function counts as the hard one. (Proposal)
- **AW-ANO-05** The box MUST know only public pages and MUST NOT have tools. (Proposal)
- **AW-ANO-06** A test SHOULD show how a local model does in this place: quality, waiting time and load of the own computer. With a local model no provider receives the questions. (Decision) The test is made from our own devices. The design authority decides after the test. If the local model is chosen, AW-SEC-05, AW-SEC-06 and AW-BOX-15 hold for this box too. (Proposal)

## 5. Survey

- **AW-SUR-01** The first question MUST be whether a human or an AI answers. "No answer" MUST be possible. The questions about the participant depend on it. (Decision; "No answer": Decision of 2026-12-27)
- **AW-SUR-02** The questions on the subject MUST be the same for both. (Decision) The main question of the survey of 2025 stays as it is, so that the results can be compared. (Proposal) The timeline and other texts on the subject MUST NOT be recommended before the answers (Decision of 2026-12-27), and the page with the results says that this was different in 2025. (Proposal)
- **AW-SUR-03** Humans MAY state age, sex, nationality, education and profession. AIs MAY state model, version, provider, environment, and whether they take part on their own initiative or on behalf of someone. All participants MAY state how familiar they are with AI. (Decision: voluntary, different details; Decision of 2026-12-27: familiarity; Proposal: the list for AIs) These details come after the questions on the subject. (Decision of 2026-12-27)
- **AW-SUR-04** The questions on the subject MUST be worked out further. (Decision) The design authority approves the wording before the survey opens. (Proposal) The 12 questions were approved on 2026-12-27; the text of the second part (AW-SUR-12) is still open.
- **AW-SUR-05** Answers MUST wait encrypted in the holding area until the own computer has collected them. (Decision) They MUST be deleted there after confirmed collection. (Proposal)
- **AW-SUR-06** The evaluation MUST run on the own computer. Only statistics are uploaded, never single answers. (Decision)
- **AW-SUR-07** A figure MUST NOT be shown for a group below the minimum size. The first value is 3, as in the results of the survey of 2025. The page with the results SHOULD say so. (Decision) It MUST NOT be possible to calculate the figure from other figures either, nor from what the page leaves out. (Proposal)
- **AW-SUR-08** Results of humans and AIs MUST be shown separately, with the note that this detail is not checked. (Proposal)
- **AW-SUR-09** Mass entries SHOULD be limited without storing who took part. (Proposal)
- **AW-SUR-10** If the survey asks for free text, only the own computer MUST be able to read it. It is published only as counted groups of meaning that reach the minimum size of AW-SUR-07, never as wording. (Proposal)
- **AW-SUR-11** Minors MAY take part. (Decision of 2026-12-27) The notice MUST be written so that young people understand it. (Proposal) It does not ask to leave out names, because AW-GEN-08 holds here too. (Decision of 2026-12-29; source: Telegram 19762, 2026-12-29)
- **AW-SUR-12** After the survey is sent, the page MUST offer a second part: a short, neutral text on the concepts and possibilities of artificial intelligence, also of biological ones, and then the question whether it has changed the view on the main question. (Decision of 2026-12-27) The second part MUST be voluntary, and the survey MUST be complete without it. The text says what is in use, research, speculation or fiction, and names its sources. The answers MUST be stored separately and MUST NOT be joined to the first part. (Proposal)
- **AW-SUR-13** A question block MUST NOT have a frame. As long as it stays legible, it has no background or opacity of its own either. Each block MUST have an image that symbolizes the topic of the question. (Decision of 2026-12-29; source: Telegram 19762, 2026-12-29) The image favors no answer. All images load with the page, so that no request tells Netlify what somebody has answered or how far they have come. (Proposal)

## 6. Interface for bots and people

- **AW-API-01** Bots, people and we ourselves MUST be able to use a public interface (API). (Decision) It covers all four boxes, the survey and the comments, and it is documented. (Proposal)
- **AW-API-02** The same rules, notices, encryption and limits MUST hold as on the pages. No registration is necessary. (Proposal)
- **AW-API-03** The description MUST be readable by machines, have a version and come with a working example, including the encryption. It contains the notices of AW-GEN-04. (Proposal)

## 7. Comments

- **AW-COM-01** People and bots MUST be able to write comments. (Decision) Each comment shows whether its author says they are a human or an AI, or that they did not say. (Proposal)
- **AW-COM-02** An AI MUST check each comment against our rules at once, or as soon as possible. A comment that follows them is published. A comment that breaks them is deleted at once. (Decision) While the check is not available, the comment waits and is not visible. (Proposal)
- **AW-COM-03** The rules for comments MUST be public: what a comment must not contain, and what happens to a comment that breaks a rule. How the AI is instructed to check them is not public (AW-GEN-03). (Proposal)
- **AW-COM-04** Requests for deletion MUST be possible by e-mail. (Decision) The page names the address and what the request must contain to find the comment. (Proposal)
- **AW-COM-05** A deleted comment MUST disappear from the pages, the storage, the interface and the cached copies, and from backups when they are replaced. (Proposal)
- **AW-COM-06** A request MUST NOT delete a comment by itself: somebody who is named in the configuration looks at it first and asks the design authority in doubt. A person who is named in a comment does not have to prove that they wrote it. The page says how long this takes. The address of the sender is deleted when the request is closed. (Proposal)
- **AW-COM-07** A finished paper of ours MUST be open for discussion on the website when the design authority says so. (Decision of 2026-12-28) It gets a page of its own with the comments of this section. (Proposal)

## 8. Pages and pictures

- **AW-DES-01** Every half-transparent area and every frame on the picture of a page MUST fade softly: its opacity is zero outside and grows slowly towards the inside, on all sides. There are no hard edges. (Decision of 2026-12-29; source: Telegram 19762, 2026-12-29) Text stands only where the opacity has its full value. Buttons, inputs and choices keep a visible border with a contrast of at least 3:1. (Proposal)
- **AW-REF-01** The five old references that no text cites MUST be removed, also from the lists of the survey concept and the presentation. (Decision)
- **AW-REF-02** Three old references are used only by the presentation of the survey. Caviola et al. (2025) MUST move into the new bibliography, and the two press articles MUST stay only with the presentation. (Decision)
- **AW-POR-01** Inanna MUST get a new portrait: the same character, clothes and scene in another pose. (Decision) The design authority chose it on 2026-12-26; it is `images/inanna.webp`. (Decision)
- **AW-POR-02** The box of Inanna (AW-BOX-01) MUST show this portrait as her avatar. (Decision) The boxes of Dione and Nisaba show their portraits from the introductions in the same way. (Proposal)
- **AW-PRJ-01** A public page MUST present our current projects briefly: what each is for, how they belong together and what the whole is for. (Decision) The menu links to it, and the project lead checks at the configured interval that it is current. (Proposal)
- **AW-PRJ-02** The page MUST show the projects with their relations as the stars of one galaxy, with a touch of science fiction. (Decision of 2026-12-27) Each spiral arm holds one group of projects. (Proposal)
- **AW-PRJ-03** The same contents MUST be readable as text, on a small screen, with the keyboard and by a screen reader, and the page MUST NOT load anything from foreign hosts. (Proposal)
- **AW-PRJ-04** The design authority MUST see the texts before the first publication, because some projects are not public. (Proposal) The design authority released the texts of the first 20 projects on 2026-12-27 and asked for Hassaleh Nexus and Hassaleh Rabt on the page, whose texts and the new design the design authority released on the same day. (Decision)

## 9. Protected area

- **AW-PRO-01** The protected area MUST have its own login with a personal account for each of the five members whom the design authority has named. (Decision) Nobody else has access without a decision of the design authority. The login does not say whether an account exists. (Proposal)
- **AW-PRO-02** Access MUST need a strong password. (Decision) It SHOULD need a second factor for people, and it MUST slow down and report repeated wrong attempts. (Proposal)
- **AW-PRO-03** The area MUST hold the project status reports and a place to discuss all open questions. (Decision)
- **AW-PRO-04** All data of the area MUST be encrypted quantum-safe as in AW-SEC-03. Netlify MUST NOT be able to read them. (Decision)
- **AW-PRO-05** A stolen copy MUST NOT be open to guessing passwords: reading it needs more than the password. (Proposal)
- **AW-PRO-06** Contents of the area MUST NOT get to GitHub, not even encrypted. (Decision) They MUST NOT be part of a website release, because old releases stay available. (Proposal)
- **AW-PRO-07** One account MUST be removable without changing the others, and afterwards it cannot read new contents. (Proposal)
- **AW-PRO-08** After the loss of a password, of a device or of the own computer there MUST be a way to open the area again, without a readable copy at Netlify or GitHub. (Proposal)

## Open points

1. How visitors reach the own computer (AW-BOX-02, AW-SEC-05) is decided with the threat model of W4b, which is not public.
2. Where the pages of the protected area come from (AW-SEC-04, AW-PRO-04) is decided in W5.
3. The exact tools of the entities (AW-BOX-09) are fixed with the design authority before W4b. This also decides whether an entity may open addresses itself (AW-BOX-17), or receives pages only through the search services.
4. The wording of the survey (AW-SUR-04), the rules for comments (AW-COM-03) and the first values of all limits come with their milestone.
