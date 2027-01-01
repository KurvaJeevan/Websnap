# WedSnap Laptop Processor (Zero-Secret Windows `.exe`)

Gives any helper a **single Windows app (`WedSnap-Processor.exe`)** — **no Python, no Node.js, no Git, no `.env`, and zero database or Google secrets**.

## How to build `WedSnap-Processor.exe` (on your laptop, once)
```powershell
cd processor-app
.\build_exe.ps1
```
Output: **`processor-app\dist\WedSnap-Processor.exe`**

## How your friend uses it
1. In your wedding page, scroll to **Laptop processor tokens** and click **Create token** (scoped strictly to that **one wedding**).
2. Send your friend:
   - `WedSnap-Processor.exe`
   - That single `wsp_...` token
3. Your friend double-clicks **`WedSnap-Processor.exe`**, pastes the token, clicks **Connect**, and either **picks photos** or **watches their camera folder**.
4. Everything runs on **their laptop CPU** and uploads straight to Google Drive via one-time URLs — **0% heavy load on your VPS**!
5. When the wedding is done, click **Revoke** on the token anytime.
