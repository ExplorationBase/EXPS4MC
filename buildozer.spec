[app]
title = EXPS Converter
package.name = EXPS4MC
package.domain = ir.explorationbase
source.dir = .
source.include_exts = py,txt
source.include_patterns = tools/*.py,app/*.py,blocks.txt
source.exclude_dirs = tests,docs,.github,tools/terraingen,android,android_res,assets_src
version = 0.1
requirements = python3,kivy==2.3.0
p4a.branch = v2024.01.21
orientation = portrait
fullscreen = 0

# The system file picker (Storage Access Framework) needs none of these. They only enable
# "Scan storage for saves", which reads files by path.
android.permissions = (name=android.permission.READ_EXTERNAL_STORAGE;maxSdkVersion=32),(name=android.permission.WRITE_EXTERNAL_STORAGE;maxSdkVersion=28),android.permission.MANAGE_EXTERNAL_STORAGE
android.archs = arm64-v8a
android.api = 33
android.minapi = 24
android.ndk = 25b
android.ndk_api = 24
android.accept_sdk_license = True
android.release_artifact = apk
android.apptheme = @android:style/Theme.DeviceDefault.NoActionBar

# Launcher icon: android_res/ holds @mipmap/ic_launcher (legacy, round and adaptive + monochrome)
icon.filename = %(source.dir)s/android_res/mipmap-xxxhdpi/ic_launcher.png
android.add_resources = android_res
presplash.filename = %(source.dir)s/assets_src/presplash.png
android.presplash_color = #7D00B2

[buildozer]
log_level = 2
warn_on_root = 1
