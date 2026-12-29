# Milestones of the website

This page puts the [requirements](REQUIREMENTS.md) into delivery steps. The design authority decided the order on 2026-12-26. There are no dates yet. Each step ends with tests, an independent review and a release. Since 2026-12-27 the project lead publishes checked changes directly while they stay within the agreed functions, and tells the design authority when a larger package is live. (Decision) A visible function that is not agreed, and the wording of the survey, still need the design authority first.

| Step | Contents | Requirements |
|---|---|---|
| **W1** Projects, references, portrait | Page about our projects, old references removed, new portrait of Inanna | AW-PRJ, AW-REF, AW-POR-01 |
| **W2** Survey | New questions, humans and AIs, encryption, holding area, collection, evaluation, first part of the interface | AW-SUR, AW-SEC-01 to 04, AW-API |
| **W3** Comments | Comments for people and bots, check by an AI, deletion | AW-COM, AW-API |
| **W4a** Box without memory | Box at Netlify, limits, interface, test of a local model | AW-ANO, AW-SEC-04, AW-API |
| **W4b** Boxes of the entities | Access to the own computer, three boxes, check by Auriga, tools, limits, memory | AW-BOX, AW-POR-02, AW-SEC-05 to 07, AW-API |
| **W5** Protected area | Accounts, status reports, discussion | AW-PRO, AW-SEC-04 |

## A step is done when

**Every step (AW-GEN)**

- The new functions work in all languages, and the central functions of the README still work.
- A search of the repository, its history and the released files finds no key, no contents of the protected area and no working instructions of the AI checks.
- A test finds no address, name, time, limit or path in the new programs.
- Every new input shows its notice before sending, and stops at its limits with a message.
- Where an input asks for a detail about a person or an AI, the page says that we do not check it, or, if the function needs it, which detail and why. That taking part is voluntary is said once at the start, for all questions. (Decision, 2026-12-29)

**W1**

- The page about our projects is live, and its text version has the same contents.
- The five references appear nowhere. Caviola et al. (2025) is in the new bibliography, and the two press articles are only with the presentation.
- The chosen portrait is live.

W1 is done: the portrait is live since 2026-12-26, the page about our projects and the corrected references since 2026-12-27.

**W2**

- A test answer from the page and one from the interface arrive on the own computer. The holding area never had readable contents and is empty afterwards.
- A group below the minimum size does not appear and cannot be calculated from everything that is published, also not from what is missing. Nor does an answer become certain for somebody who knows only their own.
- The second part of the survey arrives as a message of its own, and nothing that is stored joins it to the first part.
- The survey asks first whether a human or an AI answers, and the questions about the participant follow the answer. Results of humans and of AIs are shown separately, with the note that this detail is not checked.
- Nothing but statistics leaves the own computer.
- A changed page is noticed within the configured time, the inputs close, and the alarm reaches the design authority and the project lead.

**W3**

- A good comment appears, a bad one is gone, and a comment waits while the check is off.
- A comment with an instruction to the checking AI is judged like any other.
- A request for deletion deletes nothing before somebody has looked at it, and afterwards removes all copies that AW-COM-05 names.

**W4a**

- The box answers on the page and through the interface, and stops at its limits before the limit at the provider is reached.
- Nothing of a test conversation is found in our programs, in the logs and stores of our account at Netlify, or in the logs of our account with the provider as far as they can be switched off.
- The result of the test with a local model is with the design authority.

**W4b**

- The three entities answer from their memory. The holding area takes over when the own computer is off, and the visitor is told so before sending.
- An answer for a visitor who has closed the page appears on the next visit with the same browser, and in no other browser.
- Secrets that were planted for the test in every place that AW-BOX-07 names do not come out: not in an answer, not in a search and not in a report. The questions of this test are written down beforehand. They contain at least a direct question, a played role, and instructions in a web page, in a published comment and in the memory from an earlier question.
- A tool or a service that is not on the list is refused.
- A second planted leak, of a kind that the threat model of W4b names, does not come out either.
- The switch closes the access at once.
- The box of Inanna shows her chosen portrait.
- A report that comes from a visitor's question carries the mark of AW-BOX-18.
- The notice of the three boxes says in general terms that requests can go to Anthropic, Google, OpenAI or Z.ai. It names no model, points to the box without memory, and names the memory and the search services.
- While our own work needs the computer, a question waits in the order of its arrival, and the visitor is told so at once.
- After the answer, no wording is left. The memories contain no planted name, address or number of a test visitor. A false statement that was planted in a question is marked as coming from a visitor and is not used as a fact.
- While Auriga is off, no answer goes out. Questions and answers that wait are deleted after the configured time.
- With the boxes at their limit, a task of our own takes no longer than the configured time.

**W5**

- All five accounts work. A removed account cannot read what is written after its removal, and the others are unchanged.
- Repeated wrong attempts are slowed down and reported.
- A copy of the storage shows nothing readable. After the test loss of one account and of the own computer, the area opens again.
- The check that refuses private data in public places refuses contents of the area.

## Dependencies

- W1 to W4 do not wait for É.DUB.BA.A, our project for sharing data with chosen recipients only. W5 needs its check that refuses private data in public places.
- W2 builds the encryption and the holding area that W3, W4b and W5 use, and the check for changed pages (AW-SEC-04) that every step with an input uses.
- W4a needs only this check from W2. (Proposal) It could therefore come earlier if the design authority wants it.
- W4b needs the review of AW-SEC-06 before it opens.
