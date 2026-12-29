"""Where releases come from. Change UPDATE_REPO to the GitHub repository that
publishes Publisher Pro releases (owner/name), or set PUBLISHER_PRO_UPDATE_REPO."""

import os

UPDATE_REPO = os.environ.get("PUBLISHER_PRO_UPDATE_REPO", "Wolfman-OG/publisher-pro")
CHECKSUMS = "SHA256SUMS"
SIGNATURE = "SHA256SUMS.sig"
