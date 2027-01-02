import hashlib
import json
import os
from pathlib import Path

import pytest

from src.service import asset_resolver
from src.service.asset_resolver import AssetResolver, ResourceError, ResourceState


@pytest.fixture
def aged_files(monkeypatch):
    now = asset_resolver.time_ns
    monkeypatch.setattr(asset_resolver, "time_ns", lambda: now() + 5_000_000_000)


@pytest.fixture
def reads(monkeypatch):
    opened = []
    original = Path.open

    def track(path, mode="r", *args, **kwargs):
        if mode == "rb":
            opened.append(path)
        return original(path, mode, *args, **kwargs)

    monkeypatch.setattr(Path, "open", track)
    return opened


def sha(data):
    return hashlib.sha256(data).hexdigest()


@pytest.mark.usefixtures("aged_files")
def test_metadata_miss_then_publish_reuses_original_input_digest(tmp_path, monkeypatch, reads):
    monkeypatch.setattr(asset_resolver, "task_dir", lambda _: tmp_path)
    source = tmp_path / "video"
    producer = tmp_path / "download.plugin-meta.json"
    output = tmp_path / "audio"
    data = b"video" * 300_000
    source.write_bytes(data)
    producer.write_bytes(b"{}")
    output.write_bytes(b"old")
    entries = {
        "source": {"sha256": sha(data), "producer_sha256": sha(b"{}")},
        "language": {"value_sha256": sha('"中文"'.encode())},
    }
    expected = sha(json.dumps(entries, sort_keys=True, separators=(",", ":")).encode())
    args = dict(task_id="task", stage="audio_extract", operation="extract",
                purpose="audio_extract", plugin_id="fixture", implementation_version="1",
                config={}, inputs={"source": source, "language": "中文"},
                upstream_purposes={"source": "download"}, output_names=("audio",))
    assert not AssetResolver.plugin_cache_matches(**args)
    output.write_bytes(b"new")
    metadata = AssetResolver.plugin_metadata(**args)
    assert metadata["input_sha256"] == expected
    AssetResolver.write_plugin_cache_metadata("task", metadata)
    assert AssetResolver.plugin_cache_matches(**args)
    assert AssetResolver._sha256_file(source) == sha(data)
    assert reads == [source, producer]

    producer.write_bytes(b'{"version":2}')
    assert not AssetResolver.plugin_cache_matches(**args)
    assert reads == [source, producer, producer]


@pytest.mark.usefixtures("aged_files")
def test_identity_changes_and_aliases(tmp_path, reads):
    path = tmp_path / "source"
    alias = tmp_path / "alias"
    alias.symlink_to(path)
    path.write_bytes(b"one")
    assert AssetResolver._sha256_file(path) == AssetResolver._sha256_file(alias) == sha(b"one")
    previous = path.stat().st_mtime_ns
    path.write_bytes(b"two")
    os.utime(path, ns=(previous, previous + 2_000_000_000))
    assert AssetResolver._sha256_file(path) == sha(b"two")
    replacement = tmp_path / "replacement"
    replacement.write_bytes(b"six")
    os.utime(replacement, ns=(previous, path.stat().st_mtime_ns))
    replacement.replace(path)
    assert AssetResolver._sha256_file(path) == sha(b"six")
    path.write_bytes(b"longer")
    assert AssetResolver._sha256_file(path) == sha(b"longer")
    assert reads == [path] * 4


@pytest.mark.usefixtures("aged_files")
def test_change_during_hash_is_not_cached(tmp_path, monkeypatch):
    path = tmp_path / "source"
    path.write_bytes(b"before")
    original = os.fstat
    before = asset_resolver._cached_sha256.cache_info().currsize

    def change(fd):
        path.write_bytes(b"changed")
        return original(fd)

    with monkeypatch.context() as patch:
        patch.setattr(os, "fstat", change)
        with pytest.raises(ResourceError):
            AssetResolver._sha256_file(path)
    assert asset_resolver._cached_sha256.cache_info().currsize == before
    assert AssetResolver._sha256_file(path) == sha(b"changed")


@pytest.mark.usefixtures("aged_files")
def test_missing_or_empty_even_after_cache_hit(tmp_path):
    path = tmp_path / "input"
    path.write_bytes(b"valid")
    AssetResolver.plugin_input_sha256({"source": path})
    path.unlink()
    for _ in range(2):
        with pytest.raises(ResourceError, match="插件输入文件缺失或为空") as error:
            AssetResolver.plugin_input_sha256({"source": path})
        assert error.value.state == ResourceState.DELETED
        path.touch()


@pytest.mark.usefixtures("aged_files")
def test_lru_evicts_oldest(tmp_path, reads):
    cache = asset_resolver._cached_sha256
    limit = cache.cache_info().maxsize
    for index in range(limit + 1):
        path = tmp_path / str(index)
        path.write_bytes(b"input")
        AssetResolver._sha256_file(path)
    assert cache.cache_info().currsize == limit
    AssetResolver._sha256_file(tmp_path / "0")
    assert reads.count(tmp_path / "0") == 2


def test_immediate_same_size_rewrite(tmp_path, monkeypatch, reads):
    path = tmp_path / "source"
    path.write_bytes(b"one")
    stat = path.stat()
    tick = max(stat.st_ctime_ns, stat.st_mtime_ns)
    # Force both writes into the same tick even on high-resolution filesystems.
    identity = asset_resolver._file_identity(stat)
    monkeypatch.setattr(asset_resolver, "_file_identity", lambda _: identity)
    monkeypatch.setattr(asset_resolver, "time_ns", lambda: tick)
    assert AssetResolver._sha256_file(path) == sha(b"one")
    path.write_bytes(b"two")
    assert AssetResolver._sha256_file(path) == sha(b"two")
    assert reads == [path, path]

    # Once safe, the first lookup must read the rewritten bytes before reuse.
    monkeypatch.setattr(asset_resolver, "time_ns", lambda: tick + 5_000_000_000)
    assert AssetResolver._sha256_file(path) == sha(b"two")
    assert AssetResolver._sha256_file(path) == sha(b"two")
    assert reads == [path] * 3


def test_clock_rollback_bypasses_existing_entry(tmp_path, monkeypatch, reads):
    path = tmp_path / "source"
    path.write_bytes(b"input")
    stat = path.stat()
    tick = max(stat.st_mtime_ns, stat.st_ctime_ns)
    now = tick + 1_000_000_000
    monkeypatch.setattr(asset_resolver, "time_ns", lambda: now)
    assert AssetResolver._sha256_file(path) == sha(b"input")
    assert AssetResolver._sha256_file(path) == sha(b"input")
    assert reads == [path]
    now -= 1
    assert AssetResolver._sha256_file(path) == sha(b"input")
    assert reads == [path, path]
