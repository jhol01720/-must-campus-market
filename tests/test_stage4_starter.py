#!/usr/bin/env python3
"""B's fixture/helper checks. Sequential transactions are NOT A's concurrency gate."""
from pathlib import Path
import sys
import tempfile
import unittest

from stage4_support import BUYERS, SELLER, Server, RESERVED, COMPLETED, run_together

TEST_SERVER, PRODUCTION = (Path(sys.argv.pop(1)).resolve() for _ in range(2))


class Starter(unittest.TestCase):
    def test_21_authenticated_sessions_and_duplicate_login(self):
        with Server(TEST_SERVER) as server:
            peers = [server.peer(name) for name in (SELLER, *BUYERS)]
            self.assertEqual([p.user_id for p in peers], list(range(1, 22)))
            self.assertEqual(len({p.session_id for p in peers}), 21)
            server.peer().login(BUYERS[-1], status=1003)
            old_session = peers[-1].session_id
            peers[-1].close()
            replacement = server.relogin(BUYERS[-1])
            self.assertEqual(replacement.user_id, 21)
            self.assertNotEqual(replacement.session_id, old_session)
            self.assertEqual(peers[0].records("items"), [])
            print("FIXTURE: 21 authenticated sessions; duplicate login rejected", flush=True)

    def test_extra_accounts_absent_in_production(self):
        with Server(PRODUCTION) as server:
            self.assertEqual(server.peer(SELLER).user_id, 1)
            self.assertEqual(server.peer(BUYERS[1]).user_id, 3)
            for name in BUYERS[2:]:
                server.peer().login(name, status=1004)

    def test_serial_fixture_paging_and_highest_id_restart(self):
        with tempfile.TemporaryDirectory(prefix="mcm-s4-fixture-") as directory:
            with Server(TEST_SERVER, directory) as server:
                seller = server.peer(SELLER)
                buyers = [server.peer(name) for name in BUYERS]
                item = seller.post()
                # Deliberately sequential: validates fixtures/pagination, not N-05.
                offers = [p.offer(item.item_id, 7000+i) for i, p in enumerate(buyers)]
                self.assertEqual(seller.records("offers", limit=3), offers)
                self.assertEqual([o.buyer_id for o in offers], list(range(2, 22)))
            with Server(TEST_SERVER, directory) as server:
                seller, buyer = server.peer(SELLER), server.peer(BUYERS[-1])
                self.assertEqual(seller.records("offers", limit=7), offers)
                trade = seller.accept(offers[-1].offer_id)
                self.assertEqual((trade.buyer_id, trade.state), (21, RESERVED))
                seller.confirm(trade.trade_id)
                done = buyer.confirm(trade.trade_id)
                self.assertEqual(done.state, COMPLETED)
            with Server(TEST_SERVER, directory) as server:
                self.assertEqual(server.peer(BUYERS[-1]).records("trades"), [done])

    def test_worker_barrier_results_and_exception_propagation(self):
        self.assertEqual(run_together([lambda i=i: i for i in range(21)]), list(range(21)))

        def fail():
            raise ValueError("worker failure must reach caller")

        with self.assertRaisesRegex(ValueError, "worker failure"):
            run_together([lambda: 1, fail])


if __name__ == "__main__":
    unittest.main(verbosity=2)
