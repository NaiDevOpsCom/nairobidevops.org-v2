"""Shared file cache: keys, the version bump, what may be cached, and the directory."""

import stat
from pathlib import Path
from typing import Any

import pytest
from django.conf import settings as django_settings
from django.core.cache import cache, caches
from django.core.cache.backends.filebased import FileBasedCache
from django.db import transaction
from django.http import HttpResponse, JsonResponse, QueryDict, StreamingHttpResponse
from django.test import RequestFactory
from django.utils import timezone

from apps.catalog.models import Company, Job
from apps.common import cachekeys
from apps.common.checks import check_cache_dir_is_private


def make_job(title: str = "Senior SRE") -> Job:
    company = Company.objects.get_or_create(name="Acme", normalized_name="acme")[0]
    return Job.objects.create(
        company=company,
        company_name=company.name,
        title=title,
        dedup_key="k" * 64,
        posted_at=timezone.now(),
    )


# --- configuration ------------------------------------------------------------------


def test_cache_is_the_file_backend_in_a_private_directory(isolated_cache: Path) -> None:
    assert isinstance(caches["default"], FileBasedCache)
    cache.set("probe", 1)
    assert stat.S_IMODE(isolated_cache.stat().st_mode) == 0o700
    files = list(isolated_cache.glob("*.djcache"))
    assert files
    assert all(stat.S_IMODE(f.stat().st_mode) == 0o600 for f in files)


def test_default_directory_is_outside_the_release_on_the_server() -> None:
    """Read the real settings module: the fixture replaces CACHE_DIR for each test."""
    from config.bootstrap import BASE_DIR
    from config.settings import base

    assert base.CACHE_DIR == BASE_DIR / ".cache" / "local"  # tests run as local
    assert base.CACHES["default"]["LOCATION"] == str(base.CACHE_DIR)
    assert base.CACHES["default"]["OPTIONS"] == {"MAX_ENTRIES": 5000, "CULL_FREQUENCY": 3}
    assert base.CACHE_TTL == {"job_page": 600, "listing": 60, "stats": 300}


def test_check_reports_a_cache_directory_that_others_can_read(isolated_cache: Path) -> None:
    assert check_cache_dir_is_private() == []  # not created yet
    isolated_cache.mkdir(mode=0o700)
    assert check_cache_dir_is_private() == []
    for mode in (0o755, 0o750, 0o500):
        isolated_cache.chmod(mode)
        (error,) = check_cache_dir_is_private()
        assert error.id == "common.E001"
        assert f"{mode:o}" in error.msg
    isolated_cache.chmod(0o700)


def test_check_reports_a_cache_path_that_is_not_a_usable_directory(isolated_cache: Path) -> None:
    isolated_cache.write_text("a file where the directory should be")
    (not_a_directory,) = check_cache_dir_is_private()
    assert not_a_directory.id == "common.E003"

    isolated_cache.unlink()
    isolated_cache.mkdir(mode=0o700)
    (isolated_cache / "inner").mkdir()
    isolated_cache.chmod(0o000)  # the path below it can no longer be inspected
    try:
        with pytest.MonkeyPatch.context() as patch:
            patch.setattr(django_settings, "CACHE_DIR", isolated_cache / "inner")
            (unreadable,) = check_cache_dir_is_private()
        assert unreadable.id == "common.E002"
    finally:
        isolated_cache.chmod(0o700)


# --- hit, miss and invalidation -----------------------------------------------------


def test_hit_miss_and_invalidation_after_a_bump() -> None:
    key = cachekeys.job_page_key("senior-sre-1a2b3c4d")
    assert cache.get(key) is None  # miss
    cache.set(key, "<html>page</html>", django_settings.CACHE_TTL["job_page"])
    assert cache.get(cachekeys.job_page_key("senior-sre-1a2b3c4d")) == "<html>page</html>"  # hit

    cachekeys.bump_version()
    after = cachekeys.job_page_key("senior-sre-1a2b3c4d")
    assert after != key
    assert cache.get(after) is None  # invalidated: the old entry is no longer found


def test_one_bump_invalidates_every_namespace() -> None:
    keys = [
        cachekeys.job_page_key("a-1"),
        cachekeys.listing_key({"track": "core"}),
        cachekeys.stats_key(),
    ]
    for key in keys:
        cache.set(key, "value")
    cachekeys.bump_version()
    fresh = [
        cachekeys.job_page_key("a-1"),
        cachekeys.listing_key({"track": "core"}),
        cachekeys.stats_key(),
    ]
    assert all(cache.get(key) is None for key in fresh)
    assert set(fresh).isdisjoint(keys)


def test_version_is_stable_between_bumps_and_shared_through_the_cache() -> None:
    first = cachekeys.current_version()
    assert cachekeys.current_version() == first
    assert cache.get(cachekeys.VERSION_KEY) == first  # stored where every worker reads it
    second = cachekeys.bump_version()
    assert second != first
    assert cachekeys.current_version() == second


def test_losing_the_version_invalidates_and_never_revives_old_entries() -> None:
    """The backend culls at random when full, so the version entry can disappear."""
    key = cachekeys.job_page_key("a-1")
    cache.set(key, "old page")
    cache.delete(cachekeys.VERSION_KEY)
    assert cachekeys.job_page_key("a-1") != key
    assert cache.get(cachekeys.job_page_key("a-1")) is None


def test_keys_are_namespaced_fixed_length_and_hide_their_parts() -> None:
    version = cachekeys.current_version()
    key = cachekeys.job_page_key("senior-sre-1a2b3c4d")
    assert key.startswith(f"ndc:{version}:job-page:")
    assert "senior-sre" not in key
    long_key = cachekeys.listing_key({"q": "x" * 5000})
    assert len(long_key) == len(cachekeys.listing_key({}))
    assert cachekeys.job_page_key("a") != cachekeys.stats_key("a")  # namespaces do not collide
    assert cachekeys.make_key("n", "a", "b") != cachekeys.make_key("n", "ab")
    assert cachekeys.make_key("n", "a\x1f", "b") != cachekeys.make_key("n", "a", "\x1fb")
    assert cachekeys.make_key("n", "1:a", "") != cachekeys.make_key("n", "", "1:a")


def test_an_unusable_cache_directory_never_raises(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def broken(*args: Any, **kwargs: Any) -> None:
        raise PermissionError("cache directory is not writable")

    backend = caches["default"]
    monkeypatch.setattr(backend, "get", broken)
    monkeypatch.setattr(backend, "set", broken)
    first, second = cachekeys.current_version(), cachekeys.current_version()
    assert first != second  # a version that matches nothing: every lookup misses
    assert cachekeys.bump_version()
    assert "could not be" in caplog.text


def test_a_bump_that_cannot_be_written_still_invalidates(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """A full disk: reads and deletes work, writes fail."""
    key = cachekeys.job_page_key("a-1")
    cache.set(key, "old page")

    def disk_full(*args: Any, **kwargs: Any) -> None:
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(caches["default"], "set", disk_full)
    cachekeys.bump_version()
    assert "deleting it instead" in caplog.text
    monkeypatch.undo()

    assert cachekeys.job_page_key("a-1") != key
    assert cache.get(cachekeys.job_page_key("a-1")) is None  # the old page is not served


def test_listing_defaults_cannot_be_mutated() -> None:
    with pytest.raises(TypeError):
        cachekeys.LISTING_DEFAULTS["sort"] = "relevance"  # type: ignore[index]


# --- listing keys -------------------------------------------------------------------


def test_parameter_order_does_not_change_the_listing_key() -> None:
    first = QueryDict("track=core&eligibility=africa_based&page=2")
    second = QueryDict("page=2&eligibility=africa_based&track=core")
    assert cachekeys.listing_key(first) == cachekeys.listing_key(second)
    cache.set(cachekeys.listing_key(first), {"jobs": []})
    assert cache.get(cachekeys.listing_key(second)) == {"jobs": []}  # one shared entry


@pytest.mark.parametrize(
    ("left", "right"),
    [
        ("track=core,qa,security", "track=security,core,qa"),  # value order
        ("track=core,core, qa ,", "track=qa,core"),  # duplicates, spaces, empty items
        ("q=%20Kubernetes%20", "q=kubernetes"),  # trimmed, case-insensitive
        ("page=1&sort=newest&per_page=20", ""),  # API defaults
        ("page=02", "page=2"),
        ("track=core&utm_source=telegram&_=1699999999", "track=core"),  # unknown parameters
        ("track=&q=", ""),  # empty values
        ("sort=newest&sort=salary_desc", "sort=salary_desc"),  # last value wins
    ],
)
def test_equivalent_queries_share_one_key(left: str, right: str) -> None:
    assert cachekeys.normalise_query(QueryDict(left)) == cachekeys.normalise_query(QueryDict(right))
    assert cachekeys.listing_key(QueryDict(left)) == cachekeys.listing_key(QueryDict(right))


@pytest.mark.parametrize(
    ("left", "right"),
    [
        ("track=core", "track=qa"),
        ("track=core", "track=core,qa"),
        ("track=core", "role_type=core"),
        ("page=2", "page=3"),
        ("q=sre", "q=sre%20lead"),
        ("sort=salary_desc", ""),
        ("eligibility=restricted", ""),
        ("experience=senior", "experience=lead"),
        ("posted_within=24h", "posted_within=7d"),
    ],
)
def test_different_queries_get_different_keys(left: str, right: str) -> None:
    assert cachekeys.listing_key(QueryDict(left)) != cachekeys.listing_key(QueryDict(right))


def test_q_is_cut_the_way_the_api_cuts_it() -> None:
    # The API trims, cuts to 100 characters, then lower-cases. A query whose 100th
    # character is a space keeps it, so it must not share a key with the 99-character one.
    ninety_nine = "a" * 99
    assert cachekeys.normalise_query({"q": ninety_nine + " tail"}) != cachekeys.normalise_query(
        {"q": ninety_nine}
    )
    assert cachekeys.normalise_query({"q": "A" * 150}) == cachekeys.normalise_query(
        {"q": "a" * 100}
    )


def test_normalised_query_is_sorted_and_readable() -> None:
    query = QueryDict("track=qa,core&q=SRE&page=3&junk=1")
    assert cachekeys.normalise_query(query) == "page=3&q=sre&track=core%2Cqa"
    assert cachekeys.normalise_query({"page": "abc"}) == "page=abc"  # left for the API's 400


def test_random_parameters_cannot_create_new_cache_entries() -> None:
    keys = {cachekeys.listing_key(QueryDict(f"track=core&cb={n}")) for n in range(50)}
    assert len(keys) == 1


# --- invalidation when a job changes -------------------------------------------------


@pytest.mark.django_db(transaction=True)
def test_saving_or_deleting_a_job_bumps_the_version() -> None:
    start = cachekeys.current_version()
    job = make_job()
    created = cachekeys.current_version()
    assert created != start

    job.title = "Staff SRE"  # what an admin edit, a sync or an expiry does
    job.save()
    edited = cachekeys.current_version()
    assert edited != created

    job.delete()
    assert cachekeys.current_version() != edited


@pytest.mark.django_db(transaction=True)
def test_other_models_do_not_bump_the_version() -> None:
    start = cachekeys.current_version()
    Company.objects.create(name="Other", normalized_name="other")
    assert cachekeys.current_version() == start


@pytest.mark.django_db
def test_the_bump_waits_for_the_commit(django_capture_on_commit_callbacks: Any) -> None:
    start = cachekeys.current_version()
    with django_capture_on_commit_callbacks(execute=True) as callbacks:
        make_job()
        # Still inside the transaction: other workers cannot see the row yet, so a
        # bump now would let them re-cache the old data under the new version.
        assert cachekeys.current_version() == start
    assert len(callbacks) == 1
    assert cachekeys.current_version() != start


@pytest.mark.django_db(transaction=True)
def test_many_saves_in_one_transaction_bump_once(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bumps: list[str] = []
    real_bump = cachekeys.bump_version

    def counting_bump() -> str:
        bumps.append("bump")
        return real_bump()

    # Patch the name the helper schedules and compares against.
    monkeypatch.setattr(cachekeys, "bump_version", counting_bump)
    with transaction.atomic():
        job = make_job()
        for n in range(5):
            job.title = f"Title {n}"
            job.save()
        with transaction.atomic():  # a savepoint inside the same transaction
            job.delete()
    assert bumps == ["bump"]


@pytest.mark.django_db(transaction=True)
def test_a_rolled_back_transaction_does_not_block_later_bumps() -> None:
    start = cachekeys.current_version()

    def save_then_fail() -> None:
        with transaction.atomic():
            make_job()
            raise RuntimeError("roll back")

    with pytest.raises(RuntimeError):
        save_then_fail()
    assert cachekeys.current_version() == start  # nothing changed, nothing bumped
    make_job()
    assert cachekeys.current_version() != start


# --- what may be cached ------------------------------------------------------------


def test_plain_successful_get_is_cacheable() -> None:
    request = RequestFactory().get("/api/jobs")
    assert cachekeys.is_cacheable(request, JsonResponse({"jobs": []}))


def test_head_is_not_cacheable() -> None:
    """A bodyless HEAD answer must never be stored under the key a GET reads."""
    assert not cachekeys.is_cacheable(RequestFactory().head("/api/jobs"), HttpResponse("ok"))


def test_a_response_that_sets_a_cookie_is_never_cacheable() -> None:
    request = RequestFactory().get("/senior-sre-1a2b3c4d")
    with_cookie = HttpResponse("page")
    with_cookie.set_cookie("sessionid", "abc")
    assert not cachekeys.is_cacheable(request, with_cookie)

    raw_header = HttpResponse("page")
    raw_header["Set-Cookie"] = "csrftoken=abc; Path=/"
    assert not cachekeys.is_cacheable(request, raw_header)

    deleting = HttpResponse("page")
    deleting.delete_cookie("sessionid")  # still a Set-Cookie header
    assert not cachekeys.is_cacheable(request, deleting)


@pytest.mark.parametrize(
    "vary", ["Cookie", "Accept-Encoding, Cookie", "Authorization", "*", "Accept-Language"]
)
def test_a_response_that_varies_on_a_request_header_is_not_cacheable(vary: str) -> None:
    response = HttpResponse("page")
    response["Vary"] = vary
    assert not cachekeys.is_cacheable(RequestFactory().get("/a-1"), response)


def test_varying_on_compression_alone_is_cacheable() -> None:
    response = HttpResponse("page")
    response["Vary"] = "Accept-Encoding"
    assert cachekeys.is_cacheable(RequestFactory().get("/a-1"), response)


@pytest.mark.parametrize("status", [201, 301, 302, 400, 404, 410, 429, 500, 503])
def test_only_status_200_is_cacheable(status: int) -> None:
    request = RequestFactory().get("/api/jobs")
    assert not cachekeys.is_cacheable(request, HttpResponse("x", status=status))


@pytest.mark.parametrize("method", ["post", "put", "patch", "delete"])
def test_only_get_is_cacheable(method: str) -> None:
    request = getattr(RequestFactory(), method)("/api/submit")
    assert not cachekeys.is_cacheable(request, HttpResponse("ok"))


@pytest.mark.parametrize("cache_control", ["no-store", "private, max-age=60", "no-cache"])
def test_private_and_no_store_responses_are_not_cacheable(cache_control: str) -> None:
    response = HttpResponse("ok")
    response["Cache-Control"] = cache_control
    assert not cachekeys.is_cacheable(RequestFactory().get("/health"), response)


def test_streaming_responses_are_not_cacheable() -> None:
    response = StreamingHttpResponse(iter([b"a", b"b"]))
    assert not cachekeys.is_cacheable(RequestFactory().get("/export"), response)


# --- disk and inode use -------------------------------------------------------------


def test_cache_usage_counts_entries_and_bytes(isolated_cache: Path) -> None:
    empty = cachekeys.cache_usage()
    assert (empty.entries, empty.bytes, empty.max_entries) == (0, 0, 5000)
    for n in range(4):
        cache.set(cachekeys.job_page_key(f"job-{n}"), "x" * 1000)
    usage = cachekeys.cache_usage()
    assert usage.entries == 5  # four pages and the version entry: one file each
    files = list(isolated_cache.glob("*.djcache"))
    assert usage.bytes == sum(f.stat().st_size for f in files) > 0
    assert usage.entries == len(files)
