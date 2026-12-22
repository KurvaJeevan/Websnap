# WedSnap Uploader Agent

Watches a folder on the photographer's computer and uploads new JPEGs to a wedding in WedSnap. It does not talk to the
camera: use whatever your camera and computer support to save JPEGs into a folder (check your camera's manual; options
differ by model), then point this agent at that folder.

```powershell
cd uploader-agent
python -m venv .venv ; .\.venv\Scripts\Activate.ps1 ; pip install -r requirements.txt
python wedsnap_uploader.py --server https://photos.example.com --email you@example.com `
       --wedding-id <ID> --folder "C:\Wedding\Incoming"
```
The wedding ID is the last part of the address when you open the wedding in the photographer dashboard.
You are asked for your password; it stays in memory. The agent signs in again by itself if the session expires.

* Waits until a file has stopped growing before uploading, so half-copied photos are never sent.
* Only `.jpg`/`.jpeg` are sent; RAW files are ignored. Corrupt files are skipped with a message.
* Identical photos are never uploaded twice, even after a restart (state in `~/.wedsnap/`).
* If the internet drops, it retries with increasing delays until the connection returns.
* `--once` uploads what is there and exits. Run `python -m pytest` here to run its tests.
