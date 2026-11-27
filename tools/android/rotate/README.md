# FullDex Rotate Test, based on FullDex 1.8.0

The early fullscreen fix from PR #267 is already in 1.8.0. This recipe retains
that fix and the separately installed `io.github.mamesj.pokemonds.launchertest`
package. It also carries over `DirectRomLinks`, which uses existing SD-card 3DS
ROMs without making a second copy. The data folder and all existing contents
remain where Android and FullDex expect them. The official app is not updated.

Use the official 1.8.0 Android release from `mamesj/fulldex`. The recipe checks its
SHA-256, recompiles the local helper, adapts the manifest and hooks, and verifies
that the upstream native libraries and assets are byte-identical. The helpers
are pinned to this release's structure; review them again for future upgrades.

Run `python tools/android/rotate/repackage.py --help` for inputs. It needs JDK 17,
Android platform 34, Build Tools 34.0.0 and Apktool 2.11.1. Supply the current
Rotate APK as `--previous` and the existing local signing key as `--keystore`.
Supply the key password privately through `ROTATE_KEYSTORE_PASSWORD`. The recipe
fails if the new APK doesn't match the previous signer's certificate.

Use an Android in-place update with the same package and signer. Don't clear
app data or uninstall. Keep the old signed APK and a private data backup for
rollback. Don't commit APKs, ROMs, saves, keys, or the device's `direct-3ds.tsv`.