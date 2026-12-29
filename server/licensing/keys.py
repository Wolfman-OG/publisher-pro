"""Public keys shipped with the app. Only public halves live here: the secret
keys that sign licences and releases are kept off this repository (see
tools/make_license.py and scripts/sign_release.py).

Before selling, make your own keys on your own computer and replace the
'pilot' entries (the build guide explains how): the pilot keys were made while
the app was being built, so treat them as for pilots only.
"""

# Licence keys: key id -> public key (hex).
LICENCE_KEYS = {
    "pp2026": "68fae2d0579dd2c5b3d28e13122270b94775738482f589e2ea221d8e7bd1837d",
}

# Release (update) signing keys: key id -> public key (hex).
RELEASE_KEYS = {
    "pp2026": "57efd1b23ce77bdbd14c37c15cb6c3353a4d635feeea1c9c9a306bd176539134",
}
