from __future__ import annotations

import os
import shutil
import tempfile
import zipfile
from pathlib import PurePosixPath

from pipelines.landing.fetchers.base import (
    FetchContext,
    FetchError,
    LandedFile,
    build_request,
    download_with_retry,
    land_csv,
    require_ok,
)


def fetch(ctx: FetchContext) -> list[LandedFile]:
    url, safe_url, safe_params, headers = build_request(ctx, ctx.endpoint.get("params", {}))
    label = f"{ctx.source_name}.{ctx.endpoint_name}"
    landed: list[LandedFile] = []
    with tempfile.TemporaryDirectory(prefix="landing-bulk-") as workdir:
        archive_path = os.path.join(workdir, "bulk.zip")
        result = download_with_retry(ctx, url, archive_path, headers)
        require_ok(ctx, result, safe_url)
        try:
            archive = zipfile.ZipFile(archive_path)
        except zipfile.BadZipFile as exc:
            raise FetchError(f"{label}: response is not a zip archive ({result.size_bytes} bytes)") from exc
        with archive:
            members = sorted(
                name for name in archive.namelist() if name.lower().endswith(".csv") and not name.endswith("/")
            )
            if not members:
                raise FetchError(f"{label}: zip has no .csv member (found: {archive.namelist()})")
            parts = [PurePosixPath(name).stem for name in members]
            if len(set(parts)) != len(parts):
                raise FetchError(f"{label}: zip members would collide on the same part name: {members}")
            for index, (member, part) in enumerate(zip(members, parts)):
                extracted = os.path.join(workdir, f"member-{index}.csv")
                with archive.open(member) as source, open(extracted, "wb") as destination:
                    shutil.copyfileobj(source, destination, 1 << 20)
                landed.append(land_csv(ctx, extracted, part, safe_url, safe_params, result.status))
                os.remove(extracted)
    return landed
