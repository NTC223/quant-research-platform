import pytest
from botocore.exceptions import ClientError

from app.main import app
from app.services import community_uploads as svc

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32
JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 32
GIF = b"GIF89a" + b"\x00" * 32
WEBP = b"RIFF\x00\x00\x00\x00WEBP" + b"\x00" * 32
UPLOADS = "/api/v1/community/uploads"


class MemoryStore:
    def __init__(self):
        self.objects: dict[str, tuple[bytes, str]] = {}

    def put(self, name, data, content_type):
        self.objects[name] = (data, content_type)

    def get(self, name):
        item = self.objects.get(name)
        return item[0] if item else None


@pytest.fixture
def store():
    s = MemoryStore()
    app.dependency_overrides[svc.get_upload_store] = lambda: s
    yield s
    app.dependency_overrides.pop(svc.get_upload_store, None)


@pytest.mark.parametrize(
    ("data", "ext"),
    [(PNG, "png"), (JPEG, "jpg"), (GIF, "gif"), (WEBP, "webp")],
)
def test_detect_image_ext_known_formats(data, ext):
    assert svc.detect_image_ext(data) == ext


@pytest.mark.parametrize(
    "data",
    [b"", b"hello world", b"<svg xmlns='http://www.w3.org/2000/svg'></svg>", b"RIFF\x00\x00\x00\x00WAVE"],
)
def test_detect_image_ext_rejects_non_images(data):
    assert svc.detect_image_ext(data) is None


def test_s3_store_put_passes_bucket_key_body_and_content_type():
    calls = []

    class Client:
        def put_object(self, **kwargs):
            calls.append(kwargs)

    svc.S3UploadStore(Client(), "test-bucket").put("abc.png", b"data", "image/png")
    assert calls == [{"Bucket": "test-bucket", "Key": "abc.png", "Body": b"data", "ContentType": "image/png"}]


def test_s3_store_get_returns_none_for_missing_key():
    class Client:
        def get_object(self, **_):
            raise ClientError({"Error": {"Code": "NoSuchKey", "Message": "x"}}, "GetObject")

    assert svc.S3UploadStore(Client(), "b").get("missing.png") is None


def test_s3_store_get_reraises_other_errors():
    class Client:
        def get_object(self, **_):
            raise ClientError({"Error": {"Code": "AccessDenied", "Message": "x"}}, "GetObject")

    with pytest.raises(ClientError):
        svc.S3UploadStore(Client(), "b").get("a.png")


async def test_upload_png_returns_url_and_stores_bytes(authed_client, store):
    r = await authed_client.post(UPLOADS, files={"file": ("a.png", PNG, "image/png")})
    assert r.status_code == 201
    url = r.json()["url"]
    assert url.startswith(UPLOADS + "/") and url.endswith(".png")
    name = url.rsplit("/", 1)[1]
    assert svc.UPLOAD_NAME_RE.fullmatch(name)
    assert store.objects[name] == (PNG, "image/png")


async def test_upload_trusts_bytes_not_declared_content_type(authed_client, store):
    r = await authed_client.post(UPLOADS, files={"file": ("a.png", PNG, "text/plain")})
    assert r.status_code == 201
    assert r.json()["url"].endswith(".png")


async def test_upload_rejects_text_declared_as_png(authed_client, store):
    r = await authed_client.post(UPLOADS, files={"file": ("a.png", b"not an image", "image/png")})
    assert r.status_code == 415
    assert store.objects == {}


async def test_upload_rejects_empty_file(authed_client, store):
    r = await authed_client.post(UPLOADS, files={"file": ("a.png", b"", "image/png")})
    assert r.status_code == 415


async def test_upload_rejects_svg_renamed_png(authed_client, store):
    svg = b"<svg xmlns='http://www.w3.org/2000/svg'><script>alert(1)</script></svg>"
    r = await authed_client.post(UPLOADS, files={"file": ("a.png", svg, "image/png")})
    assert r.status_code == 415
    assert store.objects == {}


async def test_upload_rejects_over_5mb(authed_client, store):
    big = PNG + b"\x00" * (svc.MAX_UPLOAD_BYTES - len(PNG) + 1)
    assert len(big) == svc.MAX_UPLOAD_BYTES + 1
    r = await authed_client.post(UPLOADS, files={"file": ("a.png", big, "image/png")})
    assert r.status_code == 413
    assert store.objects == {}


async def test_upload_accepts_exactly_5mb(authed_client, store):
    exact = PNG + b"\x00" * (svc.MAX_UPLOAD_BYTES - len(PNG))
    r = await authed_client.post(UPLOADS, files={"file": ("a.png", exact, "image/png")})
    assert r.status_code == 201


async def test_upload_without_file_field_is_422(authed_client, store):
    r = await authed_client.post(UPLOADS, data={"other": "x"})
    assert r.status_code == 422


async def test_upload_requires_login(client, store):
    r = await client.post(UPLOADS, files={"file": ("a.png", PNG, "image/png")})
    assert r.status_code in (401, 403)
    assert store.objects == {}


async def test_get_upload_roundtrip_with_headers(authed_client, store):
    up = await authed_client.post(UPLOADS, files={"file": ("a.webp", WEBP, "image/webp")})
    r = await authed_client.get(up.json()["url"])
    assert r.status_code == 200
    assert r.content == WEBP
    assert r.headers["content-type"] == "image/webp"
    assert r.headers["x-content-type-options"] == "nosniff"
    assert "immutable" in r.headers["cache-control"]
    assert r.headers["content-security-policy"] == "default-src 'none'; sandbox"
    assert r.headers["content-disposition"] == "inline"


async def test_get_upload_missing_is_404(authed_client, store):
    r = await authed_client.get(f"{UPLOADS}/{'0' * 8}-0000-0000-0000-{'0' * 12}.png")
    assert r.status_code == 404


async def test_get_upload_rejects_malformed_name(authed_client, store):
    for name in ("not-a-uuid.png", "abc.svg", f"{'0' * 8}-0000-0000-0000-{'0' * 12}.html"):
        r = await authed_client.get(f"{UPLOADS}/{name}")
        assert r.status_code == 404, name


async def test_get_upload_requires_login(client, store):
    r = await client.get(f"{UPLOADS}/{'0' * 8}-0000-0000-0000-{'0' * 12}.png")
    assert r.status_code in (401, 403)
