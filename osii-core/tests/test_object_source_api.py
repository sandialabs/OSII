def test_source_read_denied_before_first_byte_can_be_retried(client, monkeypatch, tmp_path):
    import os
    from osii.api import objects_routes

    source = tmp_path / "private.pdf"
    source.write_bytes(b"%PDF-1.4 example")
    monkeypatch.setattr(objects_routes, "_source_path", lambda request, file_id: source)
    url = "/api/objects/example/source"
    byte_range = {"Range": "bytes=0-7"}
    # Starlette opens the original as a file descriptor before wrapping it in AnyIO.
    original_open = os.open

    def deny_read(path, *args, **kwargs):
        if path == source:
            raise PermissionError(str(path))
        return original_open(path, *args, **kwargs)

    with monkeypatch.context() as denied:
        denied.setattr(os, "open", deny_read)
        for headers in ({}, byte_range):
            response = client.get(url, headers=headers)
            assert response.status_code == 403
            assert response.json() == {"error": "permission denied reading original file"}
            assert response.headers["cache-control"] == "no-store"
            assert "content-range" not in response.headers

    retried = client.get(url, headers=byte_range)
    assert retried.status_code == 206
    assert retried.content == b"%PDF-1.4"
    assert retried.headers["content-range"] == f"bytes 0-7/{source.stat().st_size}"


def test_get_object_source_route(client, temp_data_root, temp_osii_root):
    from osii.extraction.common import init_doc_context
    from osii.domain.storage.objects import write_meta_toml

    source_file = temp_data_root / "example_data" / "purcell.pdf"
    source_file.parent.mkdir(parents=True, exist_ok=True)
    source_file.write_bytes(b"%PDF-1.4 fake pdf bytes")

    doc_ctx = init_doc_context(source_file, temp_data_root)
    file_id = doc_ctx["file_id"]

    write_meta_toml(
        temp_osii_root,
        file_id=file_id,
        source_relpath="example_data/purcell.pdf",
        filename="purcell.pdf",
        mime="application/pdf",
        size_bytes=source_file.stat().st_size,
        mtime_utc=doc_ctx["mtime_utc"],
        sha256_hex=doc_ctx["sha256_hex"],
        extra_meta=None,
    )

    response = client.get(f"/api/objects/{file_id}/source")
    assert response.status_code == 200
    assert response.headers["content-type"] == "application/pdf"
    assert response.content.startswith(b"%PDF-1.4")

    source_file.unlink()
    unavailable = client.get(f"/api/objects/{file_id}/source", headers={"Range": "bytes=0-7"})
    assert unavailable.status_code == 404
    assert unavailable.json() == {"error": "source file not found"}
    assert unavailable.headers["cache-control"] == "no-store"


def test_get_object_source_route_with_data_volume_relative_path(
    client,
    test_app,
    temp_osii_root,
):
    from osii.extraction.common import init_doc_context
    from osii.domain.storage.objects import write_meta_toml

    shared_root = test_app.state.shared_volume_root.parent / "source"
    shared_root.mkdir(parents=True, exist_ok=True)
    test_app.state.shared_volume_root = shared_root

    source_file = shared_root / "reports" / "example.pdf"
    source_file.parent.mkdir(parents=True, exist_ok=True)
    source_file.write_bytes(b"%PDF-1.4 data-volume-relative")

    doc_ctx = init_doc_context(source_file, shared_root.parent)
    file_id = doc_ctx["file_id"]
    write_meta_toml(
        temp_osii_root,
        file_id=file_id,
        source_relpath="source/reports/example.pdf",
        filename="example.pdf",
        mime="application/pdf",
        size_bytes=source_file.stat().st_size,
        mtime_utc=doc_ctx["mtime_utc"],
        sha256_hex=doc_ctx["sha256_hex"],
        extra_meta=None,
    )

    response = client.get(f"/api/objects/{file_id}/source")
    assert response.status_code == 200
    assert response.content == b"%PDF-1.4 data-volume-relative"


def test_external_original_reopens_from_verified_hint_without_basename_collision(
    client, tmp_path, temp_data_root, temp_osii_root,
):
    from osii.extraction.common import init_doc_context, initialize_bundle

    first = tmp_path / "first" / "report.pdf"
    second = tmp_path / "second" / "report.pdf"
    first.parent.mkdir()
    second.parent.mkdir()
    first.write_bytes(b"%PDF-1.4 first original")
    second.write_bytes(b"%PDF-1.4 second original")
    first_context = init_doc_context(first, temp_data_root.parent)
    second_context = init_doc_context(second, temp_data_root.parent)
    assert first_context["source_relpath"] != second_context["source_relpath"]
    for context in (first_context, second_context):
        initialize_bundle(osii_store=temp_osii_root, doc_ctx=context)
        response = client.get(f"/api/objects/{context['file_id']}/source")
        assert response.status_code == 200
        assert response.content == context["src"].read_bytes()
    first.write_bytes(b"%PDF-1.4 changed original")
    unavailable = client.get(f"/api/objects/{first_context['file_id']}/source")
    assert unavailable.status_code == 404
    assert unavailable.json() == {"error": "source file not found"}
