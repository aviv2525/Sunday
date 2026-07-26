def test_list_all_empty(import_batch_repo):
    assert import_batch_repo.list_all() == []


def test_list_all_returns_created_batches(import_batch_repo):
    import_batch_repo.create({"batch_id": "batch-a", "rows_processed": 5})
    import_batch_repo.create({"batch_id": "batch-b", "rows_processed": 3})

    batches = import_batch_repo.list_all()
    assert len(batches) == 2
    assert {b["batch_id"] for b in batches} == {"batch-a", "batch-b"}


def test_list_all_sorted_newest_first(import_batch_repo):
    import_batch_repo.create({"batch_id": "older", "processed_at": "2026-01-01T00:00:00+00:00"})
    import_batch_repo.create({"batch_id": "newer", "processed_at": "2026-06-01T00:00:00+00:00"})

    batches = import_batch_repo.list_all()
    assert [b["batch_id"] for b in batches] == ["newer", "older"]
