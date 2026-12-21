"""Automated Chromium checks for the standalone benchmark artifact.

Install optional test dependencies: pip install playwright; playwright install chromium.
This script opens an isolated headless browser, never a user's browser session.
"""
import json
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]


def main():
    output = ROOT / "artifacts/browser-checks"
    output.mkdir(parents=True, exist_ok=True)
    errors = []
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        page = browser.new_page(viewport={"width": 1440, "height": 1000})
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.goto((ROOT / "docs/index.html").as_uri())
        expect(page.locator("#cases button")).to_have_count(6)
        expect(page.locator("#allocated")).to_have_text("2 / 2")
        for day, expected in [(30, "1 / 2"), (45, "1 / 2"), (50, "2 / 2")]:
            page.get_by_role("button", name=f"Day {day}", exact=True).click()
            expect(page.locator("#allocated")).to_have_text(expected)
            expect(page.locator("#actions .badge")).to_have_text("PROPOSED")
        page.get_by_role("button", name="Day 45", exact=True).click()
        expect(page.locator("#assessments")).to_contain_text("RESOURCE_UNAVAILABLE")
        page.screenshot(path=str(output / "desktop.png"), full_page=True)
        page.get_by_role("button", name="Unknown is not available").click()
        expect(page.locator("#unknown")).to_have_text("1")
        expect(page.locator("#blocked")).to_have_text("0")
        page.locator("#candidate").select_option("program_alpha")
        expect(page.locator("#assessments")).to_contain_text("ALLOCATED")
        page.get_by_role("button", name="Two slots. One bioreactor.").click()
        page.locator("#candidate").select_option("program_beta")
        expect(page.locator("#assessments")).to_contain_text("SHARED_EQUIPMENT_COLLISION")
        page.reload()
        expect(page.locator("#title")).to_have_text("Two slots. One bioreactor.")
        with page.expect_download() as event:
            page.get_by_role("button", name="Download results").click()
        downloaded = event.value
        downloaded.save_as(output / "download.json")
        data = json.loads((output / "download.json").read_text())
        assert len(data["cases"]) == 6 and data["synthetic_only"] is True
        page.set_viewport_size({"width": 390, "height": 844})
        page.get_by_role("button", name="Recovery requires the whole chain").click()
        page.get_by_role("button", name="Day 45", exact=True).click()
        assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth"), "Mobile page overflows horizontally"
        assert page.locator(".bar").evaluate_all("bars => bars.every(b => { const r=b.getBoundingClientRect(); return r.left>=0 && r.right<=innerWidth; })"), "Mobile reservation bars must be visible without horizontal scrolling"
        page.screenshot(path=str(output / "mobile.png"), full_page=True)
        page.locator("#timeline button").last.focus()
        page.keyboard.press("Enter")
        expect(page.locator("#allocated")).to_have_text("2 / 2")
        # The browser author exports a data-only proposal; Python validates and solves it.
        page.get_by_role("button", name="Day 45", exact=True).click()
        page.locator("#edit-record").select_option("cold_backup")
        page.locator("#edit-status").select_option("AVAILABLE")
        page.locator("#proposal-title").fill("Restore backup cold storage")
        page.locator("#proposal-explanation").fill("Making the storage available should restore the second allocation.")
        page.locator("#proposal-expected").fill("2")
        with page.expect_download() as proposal_event:
            page.get_by_role("button", name="Export scenario proposal", exact=True).click()
        proposal_path = output / "scenario-proposal.json"
        proposal_event.value.save_as(proposal_path)
        expect(page.locator("#author-result")).to_contain_text("full Python validation and allocation are still required")
        import subprocess
        import sys
        subprocess.run([sys.executable, "simulation/readiness_benchmark/contribution.py", str(proposal_path)], cwd=ROOT, check=True)
        page.locator("#edit-field").select_option("capacity_liters")
        page.locator("#edit-value").fill("-1")
        page.get_by_role("button", name="Export scenario proposal", exact=True).click()
        expect(page.locator("#author-result")).to_contain_text("capacity must be positive")
        page.screenshot(path=str(output / "author-mobile.png"), full_page=True)

        # The "how many days?" query page.
        query = browser.new_page(viewport={"width": 1440, "height": 1000})
        query.on("pageerror", lambda error: errors.append(str(error)))
        query.goto((ROOT / "docs/query.html").as_uri())
        expect(query.locator("#scenario option")).to_have_count(3)
        expect(query.locator("#p50")).not_to_have_text("-")
        first_label = query.locator("#scenario-label").inner_text()
        assert query.locator("#queue tr").count() > 0
        states = query.locator("#queue tr td:last-child").all_inner_texts()
        assert states and set(states) == {"PROPOSED"}, states
        expect(query.locator("#groups tr")).to_have_count(9)
        query.screenshot(path=str(output / "query-desktop.png"), full_page=True)
        query.locator("#scenario").select_option("2")
        expect(query.locator("#scenario-label")).not_to_have_text(first_label)
        query.set_viewport_size({"width": 390, "height": 844})
        assert query.evaluate("document.documentElement.scrollWidth <= window.innerWidth"), "Query page overflows on mobile"
        query.screenshot(path=str(output / "query-mobile.png"), full_page=True)

        # The local control dashboard: approve one proposal through the real server.
        import re
        server =subprocess.Popen([sys.executable, "-u", "apps/control-dashboard/server.py", "--port", "0", "--seeds", "7"],
                                  cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
        try:
            url = None
            for line in server.stdout:
                found = re.search(r"http://127\.0\.0\.1:\d+/", line)
                if found:
                    url = found.group(0)
                    break
            assert url, "dashboard did not start"
            board = browser.new_page(viewport={"width": 1440, "height": 1000})
            board.on("pageerror", lambda error: errors.append(str(error)))
            board.goto(url)
            expect(board.locator("#queue tr").first).to_be_visible()
            pending = int(board.locator("#pending").inner_text())
            first = board.locator("#queue tr").first
            first.locator("button.approve").click()
            expect(board.locator("#status")).to_contain_text("Give a reason")
            first.locator("input").fill("exercise check")
            first.locator("button.approve").click()  # default identity: the exercise director
            expect(board.locator("#status")).to_contain_text("APPROVED")
            expect(board.locator("#queue tr").first.locator(".state")).to_have_text("APPROVED")
            expect(board.locator("#pending")).to_have_text(str(pending - 1))
            expect(board.locator("#decisions")).to_contain_text("exercise:synthetic_exercise_director")
            board.locator("#who").select_option("synthetic_observer")
            expect(board.locator("#queue")).to_contain_text("needs approver:")
            assert board.locator("#queue button.approve").count() == 0, "an observer must not see decision buttons"
            board.get_by_role("button", name="Show the full evidence record (auditor role)").click()
            expect(board.locator("#status")).to_contain_text("Not allowed")
            board.locator("#who").select_option("synthetic_auditor")
            board.get_by_role("button", name="Show the full evidence record (auditor role)").click()
            expect(board.locator("#audit-table")).to_be_visible()
            expect(board.locator("#graph g.node")).to_have_count(11)
            expect(board.locator("#graph-rows tr")).to_have_count(11)
            expect(board.locator("#graph-summary")).to_contain_text("First GMP lot")
            board.locator("#graph g.node").first.hover()
            expect(board.locator("#tip")).to_be_visible()
            expect(board.locator("#tip")).to_contain_text("seq available")
            board.locator("#graph g.node").first.screenshot(path=str(output / "dashboard-graph-node.png"))
            board.locator(".graph-wrap").first.screenshot(path=str(output / "dashboard-graph.png"))
            # Supply-chain view (seed 7): 5 drug-substance and 6 fill-finish site cards, 3 release steps, 6 sites.
            expect(board.locator("#sc g.site")).to_have_count(11)
            expect(board.locator("#sc g.step")).to_have_count(3)
            expect(board.locator("#sc-rows tr")).to_have_count(6)
            expect(board.locator("#sc-summary")).to_contain_text("site slots of the reference activity graph")
            expect(board.locator("#sc g.site").first).to_contain_text(re.compile(r"✓ AVAILABLE|\? UNKNOWN|✕ UNAVAILABLE"))
            # Scroll first and park the pointer: scrolling under a hovered graph node fires its mouseleave.
            board.locator("#sc g.site").first.scroll_into_view_if_needed()
            board.mouse.move(1, 1)
            board.locator("#sc g.site").first.focus()  # keyboard focus shows the tooltip
            expect(board.locator("#tip")).to_be_visible()
            expect(board.locator("#tip")).to_contain_text("Day 0 status")
            board.locator("#sc g.site").first.screenshot(path=str(output / "dashboard-supply-chain-node.png"))
            board.locator("#sc g.site").first.blur()
            board.locator(".graph-wrap").nth(1).screenshot(path=str(output / "dashboard-supply-chain.png"))
            board.screenshot(path=str(output / "dashboard-desktop.png"), full_page=True)
            board.set_viewport_size({"width": 390, "height": 844})
            assert board.evaluate("document.documentElement.scrollWidth <= window.innerWidth"), "Dashboard overflows on mobile"
            board.screenshot(path=str(output / "dashboard-mobile.png"), full_page=True)
        finally:
            server.terminate()
            server.wait(timeout=10)
        assert not errors, errors
        browser.close()
    print("PASS: six-case navigation, checkpoint results, unknown state, candidate selection, deep links, JSON download, mobile layout, keyboard activation, query page scenarios and decision queue, dashboard approval round trip, role gating, graph view and supply-chain view, and no JavaScript errors")


if __name__ == "__main__":
    main()
