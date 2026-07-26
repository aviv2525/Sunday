import concurrent.futures

import pytest

from repositories.exceptions import ItemAlreadyExistsError, ItemNotFoundError


def test_initialize_and_get_current(sequence_repo):
    sequence_repo.initialize("test_employee_id", 100)

    assert sequence_repo.get_current("test_employee_id") == 100


def test_initialize_twice_raises(sequence_repo):
    sequence_repo.initialize("test_employee_id", 100)

    with pytest.raises(ItemAlreadyExistsError):
        sequence_repo.initialize("test_employee_id", 200)


def test_get_current_without_initialize_raises(sequence_repo):
    with pytest.raises(ItemNotFoundError):
        sequence_repo.get_current("never_initialized")


def test_get_next_without_initialize_raises(sequence_repo):
    with pytest.raises(ItemNotFoundError):
        sequence_repo.get_next("never_initialized")


def test_get_next_allocates_sequential_ids(sequence_repo):
    sequence_repo.initialize("test_employee_id", 100)

    first = sequence_repo.get_next("test_employee_id")
    second = sequence_repo.get_next("test_employee_id")

    assert first == 101
    assert second == 102


def test_concurrent_allocation_produces_unique_sequential_ids(sequence_repo):
    sequence_repo.initialize("concurrent_seq", 0)

    def allocate(_):
        return sequence_repo.get_next("concurrent_seq")

    with concurrent.futures.ThreadPoolExecutor(max_workers=10) as executor:
        results = list(executor.map(allocate, range(30)))

    assert len(results) == len(set(results))
    assert sorted(results) == list(range(1, 31))
