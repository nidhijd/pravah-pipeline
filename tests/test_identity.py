import hashlib
import unittest

import support

from pravah import identity
from pravah.contracts import ImageRef, ProgramImage

API = "sha256:" + "a" * 64
WEB = "sha256:" + "b" * 64


def image(name: str, digest: str) -> ProgramImage:
    return ProgramImage(name, ImageRef(f"ghcr.io/company/billing/{name}", digest), "0" * 40)


class ReleaseIdTest(unittest.TestCase):
    def test_v1_hashes_the_versioned_payload_in_program_name_order(self):
        payload = f"pravah-release-id 1\napi {API}\nweb {WEB}\n".encode("utf-8")
        expected = "1:" + hashlib.sha256(payload).hexdigest()

        self.assertEqual(identity.release_id((image("api", API), image("web", WEB))), expected)
        self.assertEqual(identity.release_id((image("web", WEB), image("api", API))), expected)

    def test_digest_without_sha256_prefix_is_rejected(self):
        with self.assertRaises(ValueError):
            identity.release_id((image("web", "b" * 64),))

    def test_unknown_version_is_rejected(self):
        with self.assertRaises(ValueError):
            identity.release_id((image("web", WEB),), version=2)


if __name__ == "__main__":
    unittest.main()
