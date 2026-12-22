# Connecting Google Drive (one time)

WedSnap uses OAuth 2.0 with the narrow `drive.file` scope: it can only see files and folders it created itself,
never the rest of your Drive. Your Google credentials stay on the server; the browser never sees them.

1. Go to https://console.cloud.google.com and create a project (for example "WedSnap").
2. **APIs & Services > Library**: enable the **Google Drive API**.
3. **APIs & Services > OAuth consent screen**: choose *External*, fill in the app name and your email, and add
   `https://www.googleapis.com/auth/drive.file` as the only scope.
4. **Publish the app** (set its status to *In production*). If it stays in *Testing*, Google expires the refresh
   token after 7 days and Drive would disconnect weekly. Google classes `drive.file` as a non-sensitive scope,
   which should not need a verification review for personal use. Please confirm that in the console when you
   publish, as Google changes its rules. You may see a "Google hasn't verified this app" screen when you sign in;
   for your own account you can continue under *Advanced*.
5. **Credentials > Create credentials > OAuth client ID > Web application**. Under *Authorized redirect URIs* add
   exactly the value of `GOOGLE_REDIRECT_URI`, for example `http://localhost:3000/api/developer/drive/callback`
   for your laptop, or `https://photos.example.com/api/developer/drive/callback` on a server.
6. Put the client ID and secret in `backend/.env` (`GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`), then restart the API.
7. Sign in as the **Developer**, open the Drive card, press **Connect Google Drive**, approve, then press
   **Use Google Drive**. Folders `WedSnap/Wedding_001/{Originals,Thumbnails,EventAssets}` appear in your Drive as
   photographs arrive.

If Drive stops working later (password change, revoked access), the Drive card shows "needs reconnecting" and uploads
wait in the queue until you press **Reconnect**. Nothing is lost and nothing is sent anywhere else.
