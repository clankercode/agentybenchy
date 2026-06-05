# tests/test_parallel_coordinator.py
"""Unit tests for the exactly-once coordinator (no tmux). These pin the termination / in-flight /
re-queue invariants that the integration death-tests exercise end-to-end, but fast and deterministic —
including the two races a reviewer flagged: early `_done` on the last claim, and a commit recorded as a
list (never silently collapsed)."""
import threading

from agentybenchy.parallel import _Coordinator


class _Item:
    def __init__(self, id):
        self.id = id


def _items(*ids):
    return [_Item(i) for i in ids]


def test_claim_commit_drains_queue_and_terminates():
    coord = _Coordinator(_items("01", "02", "03"), item_retries=5)
    seen = []
    while True:
        c = coord.claim(0)
        if c is None:
            break
        seen.append(c.item.id)
        coord.commit(0, c)
    assert sorted(seen) == ["01", "02", "03"]
    assert sorted(coord.committed) == ["01", "02", "03"]
    assert all(len(v) == 1 for v in coord.committed.values())   # exactly one committed attempt per id


def test_requeue_keeps_item_until_committed():
    coord = _Coordinator(_items("01"), item_retries=5)
    c1 = coord.claim(0)
    assert c1.attempt == 1
    assert coord.requeue_or_fail(c1) is True       # died -> re-queued (budget remains)
    c2 = coord.claim(0)                              # same item comes back
    assert c2.item.id == "01" and c2.attempt == 2
    coord.commit(0, c2)
    assert coord.committed["01"] == [(0, 2)]
    assert coord.claim(0) is None                   # nothing left -> terminate


def test_retry_budget_exhaustion_records_failure_and_terminates():
    coord = _Coordinator(_items("01"), item_retries=2)
    c1 = coord.claim(0); assert coord.requeue_or_fail(c1) is True   # attempt 1 dies -> requeue
    c2 = coord.claim(0); assert c2.attempt == 2
    assert coord.requeue_or_fail(c2) is False       # attempt 2 == budget -> FAIL, not re-queued
    assert coord.failures == ["01"]
    assert coord.claim(0) is None                   # terminated, no infinite churn


def test_no_early_done_when_last_claim_dies_and_requeues():
    # The flagged race: a worker claims the LAST item; a peer must NOT terminate while that item is
    # in-flight, so a later re-queue is still serviced. We drive it deterministically: worker A holds the
    # only claim in-flight; worker B's claim must BLOCK (not return None) until A re-queues, then B gets
    # the item. With a buggy early-_done, B would return None and the item would be lost.
    coord = _Coordinator(_items("01"), item_retries=5)
    a = coord.claim(0)                               # last (only) item now in-flight on A
    b_result = {}
    b_started = threading.Event()

    def worker_b():
        b_started.set()
        b_result["claim"] = coord.claim(1)           # must block until A re-queues (not return None)

    tb = threading.Thread(target=worker_b)
    tb.start()
    b_started.wait()
    # give B a chance to (wrongly) terminate if the race existed
    import time
    time.sleep(0.2)
    assert "claim" not in b_result                   # B is still blocked (item in flight) — no early done
    coord.requeue_or_fail(a)                          # A dies -> re-queue the in-flight item
    tb.join(timeout=2.0)
    assert b_result["claim"] is not None             # B picked up the re-queued item (not lost)
    assert b_result["claim"].item.id == "01"
    coord.commit(1, b_result["claim"])
    assert coord.committed["01"] == [(1, b_result["claim"].attempt)]
    assert coord.claim(0) is None                    # now genuinely done


def test_concurrent_workers_commit_each_item_exactly_once():
    n_items = 40
    coord = _Coordinator(_items(*[f"{i:02d}" for i in range(n_items)]), item_retries=5)
    lock = threading.Lock()
    committed_ids = []

    def worker(k):
        while True:
            c = coord.claim(k)
            if c is None:
                return
            coord.commit(k, c)
            with lock:
                committed_ids.append(c.item.id)

    threads = [threading.Thread(target=worker, args=(k,)) for k in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=5.0)
    # every item committed exactly once across all workers — no double-count, no lost item
    assert sorted(committed_ids) == sorted(f"{i:02d}" for i in range(n_items))
    assert len(committed_ids) == n_items
    assert all(len(v) == 1 for v in coord.committed.values())
