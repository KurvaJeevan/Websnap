# Security notes

## What is enforced and tested (backend, 84 automated tests)
* Every route declares a permission; ownership is applied in the query. A photographer cannot see, change, or even
  confirm the existence of another photographer's wedding (404). Every forbidden cell of the permission matrix is tested.
* Staff cannot read photo bytes without an active, time-limited, audited grant: the photographer grants it, or an
  administrator opens it with a written reason the photographer can see. Developers cannot self-grant.
* Guest access is one QR token per wedding (revocable, hashed in the database). Photo links are HMAC-signed per
  wedding and photo and expire after 2 hours, so a guest can only fetch photos from their own results, and a link
  from one wedding is rejected by another.
* Uploads: JPEG only, decoded and verified, size and pixel limits, content-hash duplicate detection, safe file names.
* Passwords: Argon2id, 12 characters minimum, lockout after repeated failures, generic login errors, single-use invite
  and reset links, sessions in httpOnly cookies with CSRF tokens, idle and absolute expiry.
* Secrets: the Drive refresh token and face templates are encrypted at rest; no secret is returned by any API;
  Google credentials live only in the server's `.env`.
* Rate limits on login, guest pages, selfie search, photo fetches, uploads and removal requests.
* Drive outages queue work locally. Nothing is ever sent to any other storage provider.

## Not done / needs your attention
* **2FA** for Admin and Developer is not implemented (a database column is reserved).
* **Rate limits are in memory:** run one API process, or move them to Redis if you scale out.
* **Email:** invite and reset links are shown on screen for you to pass on securely; no email is sent.
* **Penetration testing:** none has been done. The automated tests are not a substitute.
* **Dependencies:** pin and update them regularly; run `pip list --outdated` and `npm audit` before each event.
* **Server hardening** (SSH keys only, firewall, automatic security updates) is up to you.
* **Photo-link sharing:** a guest can forward their signed links for up to 2 hours.
