# Architecture

```
Guest phone ──► Caddy (HTTPS) ──► Next.js website ──/api──► FastAPI API ──► SQLite (metadata, encrypted face templates)
Staff browser ─┘                                                │
Photographer laptop: Uploader Agent (folder watcher) ──HTTPS────┤
                                                                ▼
                                         Background worker: thumbnails → Drive upload → face templates
                                                                │
                                                     Google Drive (originals; the only cloud store)
```

* **Storage rule:** originals live in Google Drive only. Local disk holds temporary staging files, a thumbnail/preview
  cache (resized, no metadata), the database, and, in explicit *test mode*, a local test folder. Staging files are kept
  until face processing finishes, then deleted.
* **Queue:** photos are accepted, saved to local staging and recorded, then the worker processes them. If Drive or the
  face models are unavailable, jobs wait and retry without losing anything. Real failures back off (15 s doubling to
  30 min, 8 attempts) and then appear as "Needs attention" with a Retry button.
* **Face search:** per-wedding in-memory cosine search (20,000 faces: about 10 ms warm, 0.2 s cold on the test machine).
* **Roles:** Developer (system), Admin (operations), Photographer (events); guests are anonymous and tied to one wedding by a QR token.

## Where the build differs from the original brief
* Drive scope is `drive.file`; the Drive folders are created when the first photo for a wedding is uploaded.
* Cover-image upload is not built (the wedding page uses names and the welcome message). The `EventAssets` folder is created for it.
* 2FA, email delivery and a Canon-specific integration are not built. The folder-watching agent works with any software that saves JPEGs to a folder.
* "Guests using the gallery" is counted as gallery visits and searches, since guests are anonymous.
* Developer configuration pages are read-only; settings change in the server's `.env`.
