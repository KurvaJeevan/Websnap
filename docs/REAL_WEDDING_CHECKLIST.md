# Before the first real wedding

Plan a full rehearsal at least a week ahead. None of this could be done by the person who wrote the code.

## 1. Measure face matching on real photos (30 to 60 minutes)
1. Install the models (`python -m app.scripts.download_models`) and confirm the Developer dashboard shows **Face recognition: ok**.
2. Create a test wedding. Upload 100 or more real event-style photos that include 8 to 10 volunteers (group shots,
   side faces, low light, people with glasses or masks).
3. Have each volunteer search with a normal selfie, then with a poor one (dim, tilted). Write down for each search:
   how many of their photos were found, how many were missed, and how many wrong photos appeared.
4. If there are many wrong photos, raise **Matching strictness**; if photos are missed, lower it, in steps of 0.03.
   Pick one value you are comfortable with and note it.
5. Check that a volunteer cannot see photos from another test wedding.

## 2. Google Drive
* Connect Drive, switch to **Use Google Drive**, upload 20 photos, and confirm the folders and files appear in Drive.
* Turn off Wi-Fi during an upload, then turn it on: photos should finish by themselves. Check the Developer dashboard.
* Check how much Drive space a typical wedding uses and when the 80% warning would show.

## 3. Camera to WedSnap
* Check your camera's manual for how it saves JPEGs to a computer or phone folder (cable, Wi-Fi, or the maker's
  transfer software). WedSnap does not talk to the camera; it watches a folder.
* Run `uploader-agent` against the rehearsal wedding and shoot 50 frames, including a burst. Time from shutter to "Ready for guests".
* Shoot RAW+JPEG to confirm RAW files are ignored.

## 4. The guest experience
* Open the QR code on several phones (Android and iPhone, different browsers) over mobile data, not just Wi-Fi.
* Ask two non-technical relatives to find their photos without help. Fix whatever confuses them.
* Test the printed QR size and contrast, and the full-screen QR on a tablet.

## 5. Wedding day
* Server or laptop on mains power with a stable connection; worker running; backup taken that morning.
* Keep a spare copy of the original photos on the camera cards until the gallery is confirmed complete.
* After the event: check **Failed** photos, then decide when to close the gallery and delete face data.
