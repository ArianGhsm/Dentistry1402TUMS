# Protected Booklet Delivery

## Scope and source of truth

The existing `جزوات` action in Dent1402Bot remains a reply-keyboard workflow:
course, syllabus session, then `ویس`, `پاور`, `جزوه`, or `رفرنس`. It is not a
Mini App and does not recreate the retired website Reader. The exact private
Telegram management channel is the source-file authority. SQLite stores only
caption-derived routing, Telegram identifiers and delivery receipts.

PDF watermarking, recipient fingerprinting and the forensic detector were removed
from the bot for good by the owner (confirmed 2027-01-01). Do not bring them back.
The `booklet_issuances` table only keeps the history of earlier sends.

Caption parsing accepts allowlisted course/term tags, sessions 1 through 40 and
the four supported content kinds. Every request passes canonical bot
authentication, live Telegram membership and current course/term permission at
entry, enqueue, dequeue, every cached resend and immediately before final
delivery. Term 7 uses the shared Persian-calendar entitlement contract in
`TERM_SUBSCRIPTION_ACCESS_V1.md` from 1 Mehr 1405; before that date its prior
authenticated-open behavior remains.

### Course-level bulk retrieval (ordinary PDF booklets)

The session-list action **📓 دریافت یکجای جزوات عادی** is available only to
users with effective current booklet access and only when ordinary PDFs are
indexed for that syllabus course. It sits immediately below the course's
DentNote purchase/download action when that action exists. Its source query
uses the same active protected_media_sources records and course/session
catalog as individual retrieval, sorted by syllabus session number.
Cross-session duplicates are coalesced by Telegram file-unique ID or source
message identity. Only PDF records with contentKind=booklet enter the
existing enqueue_batch path; bought DentNotes/AI content, reference, voice,
and PowerPoint records are excluded. Each job has fresh permission checks at
enqueue and on delivery, and queue pressure yields an explicit partial-result
message. No bulk export archive or persistent PDF copies are created.

## Queue and transport

- A bounded queue, durable per-user rate limits and a same-document cooldown
  protect delivery.
- Every PDF is the original Telegram file, sent by `file_id`; no PDF bytes are
  downloaded, rewritten or stored on the server.
- AI booklets, ordinary booklets in original-delivery mode and DentNotes are sent
  without a forward lock after fresh authorization. They must come from the
  canonical private channel; a DentNote paid asset must match an active channel
  DentNote by source chat, message and Telegram unique-file identity.
- Other paid files, voice and non-PDF media are sent with `protect_content=true`.
- A Telegram `file_id` is never permission: entitlement and live membership are
  read again immediately before each send.
