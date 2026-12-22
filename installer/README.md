# Windows packaging

In GitHub Actions, choose **Build Windows installer → Run workflow** and enter the numeric release version. Download the **LiminalStudio-Windows-x64** artifact after the upgrade check passes. The workflow has read-only repository permissions and does not publish a release.

On a Windows x64 build machine, install 64-bit Python 3.11 and Node.js 24 with npm. From the project root run the following command.

```powershell
py -3.11 -B installer\build.py --version 0.0.1 --test-upgrade
```

The output is `dist\LiminalStudio-Setup.exe`. The builder downloads and checks the embedded Python runtime, Node executable, FFplay archive and portable Inno Setup compiler. Python packages use the root lockfile and two additional hashed runtime dependencies from `installer/runtime.txt`. Node dependencies come from the SDK lockfile via `npm ci`. The builder uses an isolated staging folder and retains downloads and the compiler under `build\installer`.

The optional upgrade test uses a separate Inno application ID, a temporary install folder, no shortcuts and no uninstall registration. It installs a small previous-version fixture, seeds a simulated legacy profile, upgrades to the full payload, exercises the setup wizard, tests a simulated update handoff, imports the runtime components and uninstalls. It checks saved files after each operation. Also run `Test.cmd` for the simulated Studio suite.

## Shipping an update

1. Choose a higher numeric version, such as `1.0.1`. Use that version in the build command. The release marker is created inside the installed payload only.
2. Review third-party distribution terms and include the required source and licenses for redistributed components. The local build is unsigned. Sign the finished executable with your Windows code signing certificate before public distribution. Run `Get-FileHash .\dist\LiminalStudio-Setup.exe -Algorithm SHA256` after signing.
3. Create a release in `dartik24/Liminal-Studio` with the matching tag, such as `v1.0.1`. Upload the finished file with the exact name `LiminalStudio-Setup.exe`. Verify its [release asset digest](https://docs.github.com/en/rest/releases/releases#get-the-latest-release) and mark it as the latest stable release when ready. A Git push alone does not publish an update.
4. Launch a previous installed version with checks enabled. Confirm the offered version and size. Check that declining opens the previous version, then accept and finish the installer. Verify retained chats and working copies.
5. The README points to the v0.0.1 prerelease. For the first stable release, switch the README installer links to [GitHub's latest release download URL](https://docs.github.com/en/repositories/releasing-projects-on-github/linking-to-releases) ending in `/releases/latest/download/LiminalStudio-Setup.exe` and update the release notes links. Verify the public download before announcing it.

The updater calls the public GitHub API without authentication. It ignores draft, preview, same-version and older releases, and files without a SHA-256 digest. It constructs the download URL from the configured repository, validated tag and fixed filename. The digest checks file integrity and depends on the security of the GitHub release account. It does not authenticate the publisher independently. If the repository moves, update `Studio/updates.py` before migration. Manual recovery is possible by running a known-good installer with the app closed.
