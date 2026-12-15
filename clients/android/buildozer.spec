# Buildozer spec for the FCP Android client (Kivy + KivyMD).
#
#   pip install buildozer
#   buildozer android debug deploy run     # builds and installs the APK
#
# Requirements: a JDK and the Android SDK/NDK (buildozer can install the NDK
# itself; see https://buildozer.readthedocs.io).

[app]
title = FCP - File Copy Protocol
package.name = teko_fcp
package.domain = io.github.manuelrw
source.dir = .
source.include_exts = py,png,jpg,kv,atlas,json
version = 1.0.0
requirements = python3,kivy,kivymd
orientation = portrait
fullscreen = 0

# FCP is UDP based: the app needs network access on Android.
android.permissions = INTERNET
android.api = 34
android.minapi = 24
android.sdk = 34
android.ndk = 25b
android.arch = arm64-v8a

# The core fcp package is copied into this directory by build_apk.sh so the
# APK is self-contained (source.dir = .).

[buildozer]
log_level = 2
warn_on_root = 1
