# Privacy and data handling

This describes what the software does. **It is not legal advice.** Face templates are biometric data and sensitive;
before charging customers, have a lawyer review the consent text, retention and your obligations under India's
Digital Personal Data Protection Act 2023 and any other law that applies.

| Data | Where | How long | Who can see it |
|---|---|---|---|
| Guest selfie | Server memory only, during one search | Discarded when the search ends; never written to disk or logged | No one |
| Face templates of people in wedding photos | Database, encrypted (Fernet, key derived from `SECRET_KEY`) | Until the event's expiry date, or until the photographer deletes them | No role can read them; they are only used for matching |
| Consent records | Database (`guest_search_sessions`: consent version, time, number of results) | With the event | Aggregate counts only |
| Original photos | Google Drive (or local test folder in test mode) | Until the photographer deletes them (see below) | Photographer; staff only with an audited grant |
| Thumbnails and previews | Server cache, no EXIF/GPS | Deleted at expiry | Photographer; guests only for photos in their own results |
| Guest requests for removal | Database | With the event | Photographer |
| Audit log | Database, append-only | Indefinitely | Admin, Developer |

* **Consent first:** the camera/file picker opens only after the guest has read the notice and ticked the box; the
  server refuses a search without the current consent version.
* **Expiry:** when an event passes its expiry date the worker deletes all its face templates and cached previews and
  guest search switches off. The photographer can do this earlier with **Delete face data now**.
* **Originals are not auto-deleted.** They are the photographer's deliverable, so deleting them is a deliberate photographer
  action (photo delete). Decide your own policy for old events and delete them in Drive and in WedSnap.
* **Deletion requests:** guests can ask for photos or face data to be removed; the photographer sees the request and can
  delete photos or purge face data. WedSnap cannot link a template to a guest, so requests are handled by photo or event.
* **Backups** contain encrypted templates. Delete old backups when an event's retention ends.
* The database is set to overwrite deleted content (`secure_delete`). That does not cover disk snapshots or backups.
