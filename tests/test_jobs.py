from core.jobs import JobQueue, needs_confirmation, needs_progress_window


class Clock:
    def __init__(self):
        self.now = 100.0

    def __call__(self):
        return self.now


def test_manual_run_is_ready_immediately_and_runs_in_order():
    q = JobQueue(clock=Clock())
    run = q.submit(["a", "b"])
    assert q.ready_runs() == [run]
    q.start(run)
    assert q.next_item() == "a"
    assert q.next_item() is None  # one at a time
    assert q.finish("a") == []
    assert q.next_item() == "b"
    assert q.finish("b") == [run]
    assert q.runs == []


def test_duplicates_are_not_queued_twice():
    q = JobQueue(clock=Clock())
    q.submit(["a", "b"])
    run2 = q.submit(["b", "c", "c"])
    assert run2.items == ["c"]
    assert q.submit(["a", "c"]) is None


def test_automatic_matches_group_into_one_run():
    clock = Clock()
    q = JobQueue(clock=clock, group_window=2.0)
    r1 = q.submit(["t1"], automatic=True)
    clock.now += 1.5
    r2 = q.submit(["t2"], automatic=True)
    assert r1 is r2 and r1.items == ["t1", "t2"]
    assert q.ready_runs() == []  # still inside the window
    clock.now += 2.1
    assert q.ready_runs() == [r1]
    # After the window, a new match starts a new run.
    r3 = q.submit(["t3"], automatic=True)
    assert r3 is not r1


def test_seconds_until_ready_tracks_automatic_grouping_window():
    clock = Clock()
    q = JobQueue(clock=clock, group_window=2.0)
    run = q.submit(["track"], automatic=True)

    assert q.seconds_until_ready() == 2.0
    clock.now += 0.75
    assert q.seconds_until_ready() == 1.25
    clock.now += 1.25
    assert q.seconds_until_ready() == 0.0
    assert q.ready_runs() == [run]
    q.start(run)
    assert q.seconds_until_ready() is None


def test_manual_submissions_are_separate_runs():
    q = JobQueue(clock=Clock())
    assert q.submit(["a"]) is not q.submit(["b"])


def test_unstarted_runs_do_not_hand_out_work():
    q = JobQueue(clock=Clock())
    q.submit(["a"])
    assert q.next_item() is None


def test_held_tracks_are_skipped_until_released():
    q = JobQueue(clock=Clock())
    run = q.submit(["a", "b"])
    q.start(run)
    q.hold(["a"])
    assert q.next_item() == "b"
    q.finish("b")
    assert q.next_item() is None
    q.release(["a"])
    assert q.next_item() == "a"


def test_cancel_drops_the_run_but_active_track_can_finish():
    q = JobQueue(clock=Clock())
    run = q.submit(["a", "b", "c"])
    q.start(run)
    assert q.next_item() == "a"
    q.cancel(run)
    assert q.finish("a") == []
    assert q.next_item() is None
    assert q.runs == []
    # Cancelled tracks can be queued again.
    assert q.submit(["b"]) is not None


def test_run_of_returns_the_run_while_item_is_pending_or_active():
    q = JobQueue(clock=Clock())
    run = q.submit(["a", "b"])
    assert q.run_of("a") is run
    q.start(run)
    assert q.next_item() == "a"
    assert q.run_of("a") is run
    q.finish("a")
    assert q.run_of("a") is None
    assert q.run_of("b") is run


def test_cancelled_active_item_is_not_queued_again_before_it_finishes():
    q = JobQueue(clock=Clock())
    cancelled = q.submit(["a", "b"])
    q.start(cancelled)
    assert q.next_item() == "a"
    q.cancel(cancelled)

    resumed = q.submit(["a", "b"])
    assert resumed.items == ["b"]
    assert q.finish("a") == []
    q.start(resumed)
    assert q.next_item() == "b"


def test_thresholds():
    q = JobQueue(clock=Clock())
    one = q.submit(["one"])
    two = q.submit(["two-a", "two-b"])
    assert not needs_progress_window(one)
    assert needs_progress_window(two)
    assert not needs_confirmation(22)
    assert needs_confirmation(23)
