"""A file choice has a visible next action, even after a failed preview."""

from playwright.sync_api import expect

from test_local_browser import baseline_processors, dashboard_page, isolated_library


def test_builder_choose_processing_from_files(isolated_library):
    _, source, _ = isolated_library
    files = [source / name for name in ("first.txt", "second.txt")]
    for path in files:
        path.write_text("A weather station recorded rainfall.")
    with baseline_processors(isolated_library), dashboard_page(isolated_library, "run-builder-files") as page:
        page.goto("/queue")
        page.get_by_role("button", name="Build runs").click()
        builder = page.get_by_role("dialog", name="Build runs")
        builder.get_by_role("button", name="Add files").click()
        picker = page.get_by_role("dialog", name="Select files")
        picker.get_by_role("button", name="Select shown files").click()
        page.route("**/api/resolve", lambda route: route.fulfill(status=503, json={"detail": "Temporary outage"}), times=1)
        picker.get_by_role("button", name="Use 2 files").click()
        expect(builder.get_by_role("alert")).to_contain_text("Temporary outage")
        builder.get_by_role("button", name="Retry selection").click()
        expect(builder.get_by_role("status")).to_contain_text("2 selected")
        expect(builder.get_by_text("Outside all runs (2)")).to_have_count(0)
        requests = []
        page.on("request", lambda req: requests.append(req.post_data_json)
                if req.url.endswith("/api/runs") and req.method == "POST" else None)
        builder.get_by_role("button", name="Choose processing", exact=True).click()
        page.get_by_role("option", name="Basic", exact=True).click()
        expect(builder).to_contain_text("2 of 2 files assigned")
        assert not requests
        builder.get_by_role("button", name="Queue 1 run").click()
        expect(builder).to_contain_text("All runs queued.")
        assert len(requests) == 1
        assert set(requests[0]["queue_paths"]) == set(map(str, files))
        assert requests[0]["processing_flow_id"] == "bundled"
