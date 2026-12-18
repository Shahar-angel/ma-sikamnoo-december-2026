"""Makes a VAPID key pair for Web Push. Prints the public key and the instructions only.
The private key is printed ONLY with --show-private (to stdout, nowhere else): set it straight into the host's variables and do not paste it anywhere.

    python tools/gen_vapid.py                 # public key + instructions
    python tools/gen_vapid.py --show-private  # also the private key (one time; keep it out of chat, logs and git)
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from cryptography.hazmat.primitives import serialization  # noqa: E402
from cryptography.hazmat.primitives.asymmetric import ec  # noqa: E402

from app.services.push import b64e  # noqa: E402

key = ec.generate_private_key(ec.SECP256R1())
pub = b64e(key.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint))
print("VAPID_PUBLIC_KEY=" + pub)
if "--show-private" in sys.argv:
    print("VAPID_PRIVATE_KEY=" + b64e(key.private_numbers().private_value.to_bytes(32, "big")))
else:
    print("(the private key was NOT shown and is gone: run again with --show-private, and set it at once)")
print("""
Set three variables on the service (Railway: Variables), then redeploy:
  VAPID_PUBLIC_KEY   the public key above
  VAPID_PRIVATE_KEY  the private key (a secret: never in git, chat or logs)
  VAPID_SUBJECT      mailto:you@example.com  (or an https address of the site)
Without all three, notifications to the phone stay off and everything else works.
A new pair makes every browser subscribed with the old one stop receiving: each must switch the notifications off and on again.""")
