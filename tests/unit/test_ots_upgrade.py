"""Offline regression test: upgrade() must query a calendar with the commitment
that carries the pending attestation, not with the original file digest."""
from opentimestamps.core.notary import BitcoinBlockHeaderAttestation, PendingAttestation
from opentimestamps.core.op import OpAppend, OpSHA256
from opentimestamps.core.timestamp import Timestamp

import scripts._ots as ots


def test_upgrade_queries_pending_nodes_commitment(monkeypatch):
    digest = b"\x01" * 32
    root = Timestamp(digest)
    leaf = root.ops.add(OpAppend(b"nonce")).ops.add(OpSHA256())
    leaf.attestations.add(PendingAttestation("https://calendar.example"))
    queried = []

    class FakeCalendar:
        def __init__(self, url):
            pass

        def get_timestamp(self, commitment, timeout=None):
            queried.append(commitment)
            confirmed = Timestamp(commitment)
            confirmed.attestations.add(BitcoinBlockHeaderAttestation(123))
            return confirmed

    monkeypatch.setattr(ots, "RemoteCalendar", FakeCalendar)

    assert ots.upgrade(root, digest) is True
    assert queried == [leaf.msg]
    assert ots.confirmed_heights(root) == [123]
