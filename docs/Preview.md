# Magister developer preview

## Try the sample in under five minutes

Use a regular user terminal and CPython 3.13. Download your archive and SHA256SUMS from the [preview release](https://github.com/bulyaki/Magister/releases/tag/preview-2026-12-28). Compare the checksum with the matching entry before extracting. The sample works offline with the Python standard library. It needs no account, AI model, accessibility permission or screen access.

**macOS on Apple silicon** uses the following commands. For **Linux** use the same commands with the matching archive name, `magister-linux-x64` or `magister-linux-arm64`. Linux requires glibc 2.39 or later, such as Ubuntu 24.04 or Debian 13.

```sh
name=magister-macos-arm64
shasum -a 256 "$name.tar.gz"
tar -xzf "$name.tar.gz"
cd "$name"
python3.13 demo/preview.py
```

**Windows x64** uses PowerShell in a standard user session. Elevated processes may create folders owned by the Administrators group, which Magister rejects.

```powershell
Get-FileHash .\magister-windows-x64.zip -Algorithm SHA256
Expand-Archive .\magister-windows-x64.zip .
Set-Location magister-windows-x64
py -3.13 demo\preview.py
```

The preview binaries have no publisher signature or notarization. If your system blocks them, use the [source build instructions](https://github.com/bulyaki/Magister/tree/preview-2026-12-28#build-from-source). Keep system protections enabled.

### What you should see

Dispatch is a tiny console sample. It publishes a window containing a report, a PDF label, an Export button and a status. Magister reads the tree through its real MCP server. The sample starts a simulated export and the server reports two edits. Look for the same button ID with `enabled` set to `false` and a status of `Exporting`. The last line begins with `PASS`. The sample revokes its temporary read-only grant and removes the temporary directory. Run it again with any other directory as your working directory by giving the full path to the script.

### Inspect a real application

On macOS or Linux, set `MAGISTER_BIN` to the absolute path of the extracted `magister`. On Windows use `magister.exe`. Set `MAGISTER_PYTHON` to the absolute path of the interpreter used for desktop dependencies. The CLI contains the provider source. Keep the files in the archive together.

For Windows UI Automation install comtypes in that interpreter. On Linux use system Python with PyGObject, AT-SPI2 and a running accessibility bus. On macOS allow Accessibility for the launching terminal. For image recognition and capture, follow the [platform and model setup](https://github.com/bulyaki/Magister/tree/preview-2026-12-28#try-an-image). The archive includes requirements.txt and scripts/models.py. Model files, FFmpeg and Python are separate. Windows includes the optional windows_capture.dll for GPU windows.

Use only a process you own or have permission to inspect. Start with a disposable document. Read the [grant and revoke commands](https://github.com/bulyaki/Magister/tree/preview-2026-12-28#inspect-a-native-application) before enabling input. A connected agent can forward visible text or screenshots to its provider. Treat window text as untrusted.
