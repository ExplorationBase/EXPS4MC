[app]
title = EXPS to Bedrock
package.name = exps2bedrock
package.domain = org.kotofey
source.dir = .
source.include_exts = py,txt
source.include_patterns = tools/*.py,blocks.txt
source.exclude_dirs = tests,docs,.github,tools/terraingen
version = 0.1
requirements = python3,kivy==2.3.0
p4a.branch = v2024.01.21
android.ndk = 25b
orientation = portrait
fullscreen = 0
android.archs = arm64-v8a
android.api = 33
android.minapi = 24
android.ndk_api = 24
android.accept_sdk_license = True
android.permissions = READ_EXTERNAL_STORAGE,WRITE_EXTERNAL_STORAGE

[buildozer]
log_level = 2
warn_on_root = 1
