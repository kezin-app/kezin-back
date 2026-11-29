import asyncio
from uuid import uuid4

import pytest
from sqlalchemy.exc import OperationalError

from app.common.exceptions.base import DependencyUnavailableError
from app.modules.media.domain.enums import ImagePurpose, MediaStatus, MediaVisibility
from app.modules.media.public.image_reader import MediaImageReader
from tests.media.fakes import CDN, T0, RepositoryFake, SignerFake, record


def _reader(*records, signer=None, failing=None):  # type: ignore[no-untyped-def]
    return MediaImageReader(RepositoryFake(*records, failing=failing), signer or SignerFake(), CDN)


def test_a_ready_visible_public_image_resolves_to_its_cdn_url() -> None:
    item = record()
    images = asyncio.run(_reader(item).get_images([item.id]))

    assert images[item.id].url == f"{CDN}/public/avatar/token.jpg"
    assert images[item.id].media_id == item.id


@pytest.mark.parametrize(
    "overrides",
    [
        {"visibility": MediaVisibility.HIDDEN},
        {"visibility": MediaVisibility.REMOVED},
        {"status": MediaStatus.UPLOADING},
        {"status": MediaStatus.REJECTED},
        {"file_deleted_at": T0},
        {"object_key": None},
        {"purpose": ImagePurpose.REPORT_EVIDENCE, "object_key": "restricted/x"},
    ],
)
def test_an_image_that_must_not_be_shown_is_absent(overrides: dict[str, object]) -> None:
    item = record(**overrides)
    assert asyncio.run(_reader(item).get_images([item.id])) == {}


def test_unknown_ids_and_an_empty_request_give_nothing() -> None:
    assert asyncio.run(_reader().get_images([uuid4()])) == {}
    assert asyncio.run(_reader().get_images([])) == {}


def test_restricted_images_include_hidden_and_evidence_as_signed_urls() -> None:
    hidden = record(visibility=MediaVisibility.HIDDEN, object_key="restricted/h")
    evidence = record(purpose=ImagePurpose.REPORT_EVIDENCE, object_key="restricted/e")
    unfinished = record(status=MediaStatus.UPLOADING, object_key=None, width=None, height=None)
    signer = SignerFake()

    images = asyncio.run(
        _reader(hidden, evidence, unfinished, signer=signer).get_restricted_images(
            [hidden.id, evidence.id, unfinished.id], ttl_seconds=120
        )
    )

    assert set(images) == {hidden.id, evidence.id}
    assert images[hidden.id].url == "https://signed.example.test/restricted/h?ttl=120"
    assert sorted(signer.signed) == [("restricted/e", 120), ("restricted/h", 120)]


def test_restricted_images_skip_a_purged_file() -> None:
    item = record(file_deleted_at=T0)
    assert asyncio.run(_reader(item).get_restricted_images([item.id])) == {}


def test_a_ttl_below_one_second_is_refused() -> None:
    with pytest.raises(ValueError):
        asyncio.run(_reader().get_restricted_images([uuid4()], ttl_seconds=0))


def test_a_database_failure_fails_closed() -> None:
    failure = OperationalError("select", {}, Exception("down"))
    with pytest.raises(DependencyUnavailableError):
        asyncio.run(_reader(failing=failure).get_images([uuid4()]))


def test_the_reader_implements_the_media_reader_port_signatures() -> None:
    import inspect

    from app.common.contracts.media import MediaReader

    for name, member in vars(MediaReader).items():
        if inspect.iscoroutinefunction(member):
            expected = inspect.signature(member)
            actual = inspect.signature(getattr(MediaImageReader, name))
            assert list(actual.parameters) == list(expected.parameters), name
