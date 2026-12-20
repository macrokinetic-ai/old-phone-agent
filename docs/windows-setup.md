# Windows setup (main guide)

This guide sets up a Windows 10/11 PC as the host and old phones as desk
terminals on the same Wi-Fi network. Every step is reversible. Section 6
undoes all of them.

> **Status:** CI runs the automated tests on `windows-latest`. Nobody has
> walked through these manual LAN/HTTPS steps end to end on a real Windows PC
> with real old phones yet. If something here is wrong, please open an issue.

The reference host has an NVIDIA RTX 3050 8 GB. **v0.1 does not use the
GPU.** No drivers or CUDA are needed. The GPU is kept for the Milestone 2
local model adapter.

## 1. Python 3.12 and the project

1. Install Python 3.12 from python.org, or with
   `winget install Python.Python.3.12`.
2. Open **PowerShell** (not as Administrator) and run:

```powershell
git clone https://github.com/macrokinetic-ai/old-phone-agent.git
cd old-phone-agent
py -3.12 -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
```

If PowerShell refuses to run `Activate.ps1`, allow local scripts for your
user only:
`Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`.

## 2. Run it on this PC only (no phones yet)

```powershell
python -m old_phone_agent serve
```

- Open `http://127.0.0.1:8000/host` in Edge or Chrome. This is the owner
  page, and it works only on this PC.
- Open `http://127.0.0.1:8000/` in a narrow window. This is the phone UI.
- Then follow the
  [90-second demo walkthrough](../README.md#90-second-demo-walkthrough-one-computer).

Stop the server with `Ctrl+C`. The data lives in `data\opa.sqlite3`, which
is git-ignored.

## 3. HTTPS certificate for your LAN address (mkcert)

Phones need HTTPS: the session cookie is `Secure`, so a phone on plain
`http://192.168...` would never stay paired. These steps use
[mkcert](https://github.com/FiloSottile/mkcert) to make a private
certificate authority (CA) and a certificate for your PC's LAN address.

1. Find your PC's LAN IPv4 address: run `ipconfig` and look at the Wi-Fi
   adapter, for example `192.168.1.20`. Give the PC a DHCP reservation in
   your router so the address does not change.
2. Install mkcert: `winget install FiloSottile.mkcert`. You can also use
   `choco install mkcert` or `scoop install mkcert`.
3. Make the certificate. Use your own address:

```powershell
mkdir certs
mkcert -cert-file certs\host.pem -key-file certs\host-key.pem 192.168.1.20
```

This creates a private CA the first time it runs. You do **not** need
`mkcert -install` on the PC, because the PC itself does not have to trust
the CA. Only the test phones do. Skipping that step keeps Windows' own trust
store unchanged.

`certs\` is git-ignored. **Never copy or share `rootCA-key.pem`.** Anyone
who has that file can make certificates your phones will trust.

4. Allow the port through Windows Defender Firewall. Allow it on **Private**
   networks and for your local subnet only. Run this in an **Administrator**
   PowerShell:

```powershell
New-NetFirewallRule -DisplayName "Old Phone Agent (LAN)" -Direction Inbound `
  -Protocol TCP -LocalPort 8443 -Action Allow -Profile Private -RemoteAddress LocalSubnet
```

Make sure Windows treats your Wi-Fi as a *Private* network: Settings >
Network & Internet > Wi-Fi > your network > Network profile type: Private.

5. Serve on the LAN address with the certificate (normal PowerShell, venv
   active):

```powershell
python -m old_phone_agent serve --host 192.168.1.20 --port 8443 `
  --certfile certs\host.pem --keyfile certs\host-key.pem
```

Binding to a specific address adds that address to the Host allowlist for
you. If you bind to `0.0.0.0` instead, also set
`$env:OPA_ALLOWED_HOSTS = "192.168.1.20"`.

When you serve on the LAN address only, use the **CLI** for owner actions.
Run these in a second PowerShell with the venv active:

```powershell
python -m old_phone_agent pair --role reviewer   # or --role viewer
python -m old_phone_agent demo
python -m old_phone_agent devices
python -m old_phone_agent revoke 2
```

## 4. Trust the certificate on test phones

Copy **only** the public CA certificate to the phone. To find it, run
`mkcert -CAROOT`: the file is `rootCA.pem` in that folder. Send it to the
phone in a way that does not leave a copy on a public service, for example
a USB cable, or a local file share that you turn off afterwards.

> The table in [device-test-matrix.md](device-test-matrix.md) shows which of
> these steps have been tried on which devices. At the moment, none have.

### iPhone / iPad (iOS 10.3 and later)

1. Rename the file to `rootCA.crt` so iOS recognises it, then open it on the
   phone (for example from Files or Mail). iOS says "Profile Downloaded".
2. Install it: Settings > General > **VPN & Device Management** (on iOS 12-14
   this is **Profiles**) > the mkcert profile > Install.
3. Turn on full trust: Settings > General > About > **Certificate Trust
   Settings** > enable the mkcert root.
4. In Safari, open `https://192.168.1.20:8443/` and pair.

On iOS 9-10.2 the profile installs and is trusted straight away. There is
no step 3.

### Android

The menu names differ between makers and versions.

- **Android 11 and later:** Settings > Security (or "Security & privacy") >
  Encryption & credentials > Install a certificate > **CA certificate** >
  choose `rootCA.pem` (or `rootCA.crt`).
- **Android 7-10:** Settings > Security > Install from storage (or "Install
  certificates").
- **Android 4.4-6:** Settings > Security > Install from device storage. On
  these versions Android insists on a screen lock.

Chrome on Android trusts user-installed CAs. Since Android 7, many other
apps do not, but the browser is all this project needs. Open
`https://192.168.1.20:8443/` in Chrome and pair.

## 5. Pair the phones

1. On the PC, run `python -m old_phone_agent pair --role reviewer`.
2. On the phone, type the 8 digits (spaces are fine) and press **Pair**.
3. For a read-only desk display, use `--role viewer` instead.
4. To make the phone easy to reach, add the page to the home screen. In
   Safari: Share > Add to Home Screen. In Chrome: menu > Add to Home screen.

## 6. Undo everything (revoke and remove)

### Revoke a phone's session

Run `python -m old_phone_agent devices`, then
`python -m old_phone_agent revoke <id>`. The phone loses access on its next
request and shows the pairing screen.

### Remove the CA from phones

- **iOS:** Settings > General > VPN & Device Management (or Profiles) >
  the mkcert profile > **Remove Profile**. This also removes the trust
  setting.
- **Android 9 and later:** Settings > Security > Encryption & credentials >
  **User credentials**. Tap the mkcert entry, then **Remove**. On some
  phones it is under Trusted credentials > **User** tab > mkcert > Remove.
- **Android 4.4-8:** Settings > Security > Trusted credentials > **User**
  tab > the mkcert entry > Remove. Alternatively, "Clear credentials"
  removes every user certificate.

### Revoke the CA on the Windows host

A mkcert CA has no revocation list. Revoking it means destroying the key
and removing trust everywhere:

1. If you ever ran `mkcert -install` on this PC, run `mkcert -uninstall`.
2. Delete the CA folder that `mkcert -CAROOT` prints, including
   `rootCA-key.pem`. After that, nobody can sign new certificates with it.
3. Delete `certs\host.pem` and `certs\host-key.pem`.
4. Remove the CA from every phone, as described above.

### Remove the firewall rule

In an Administrator PowerShell:

```powershell
Remove-NetFirewallRule -DisplayName "Old Phone Agent (LAN)"
```

### Remove the app and its data

Delete the `old-phone-agent` folder. The venv, `data\` and `certs\` are all
inside it.
